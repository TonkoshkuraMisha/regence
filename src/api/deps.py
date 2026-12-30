"""
Login checks - route dependencies.

* get_current_user - for HTTP: the player by the token from the "Authorization: Bearer" header. The token is accepted only
  while its version matches users.token_version (user_from_token): a password change and "log out everywhere" revoke all
  earlier tokens. On the way the player is marked as active for the day - for metrics (src/core/observability.py,
  src/services/product_metrics.py); the day's first mark ends the request's reads before its own short write session.
* get_current_user_ws - for WebSocket: login by a one-time ticket. The ticket is issued by POST /auth/ws-ticket and put into
  Redis (key ws_ticket:<ticket>, TTL WS_TICKET_TTL_S); here it is taken by the GETDEL command and therefore works
  exactly once. A token in the WebSocket address is not used: addresses end up in server and proxy logs.
* optional_user - the player by a valid token, or None: for pages open to guests too (a revoked or expired token is a
  guest, not a refusal).
* get_user_or_guest_id - the player by the token, otherwise the guest id from the X-Guest-Id header (a UUID the browser
  keeps): for puzzles a guest may solve (task 23.7); neither - 401 not_authenticated.
* refuse_kid_mode - a router dependency that closes a whole section to players in kid mode (src/services/kid_mode.py).
"""

import uuid
from collections.abc import Awaitable, Callable
from urllib.parse import urlsplit

from fastapi import Depends, Query, Request, WebSocket, WebSocketException, status
from fastapi.security import OAuth2PasswordBearer
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from src.core.config import settings
from src.core.errors import ApiError
from src.core.logging_setup import bind_log_context
from src.core.observability import note_active_player
from src.core.security import InvalidTokenError, decode_user_token
from src.db import redis as redis_module
from src.db.session import end_reads, get_db, get_session_factory
from src.models.user import User
from src.services import kid_mode, product_metrics

# The scheme for extracting the token from the Authorization: Bearer header. auto_error=False: without the header the
# scheme's own refusal is a bare English "Not authenticated" with no code, which the client showed as is to a signed-out
# visitor; get_current_user answers that case with the coded not_authenticated like a bad token.
oauth2_scheme = OAuth2PasswordBearer(tokenUrl=f"{settings.API_V1_STR}/auth/login", auto_error=False)

WS_TICKET_PREFIX = "ws_ticket:"
# Header with the random id of a guest's browser (frontend/src/services/guestId.ts).
GUEST_ID_HEADER = "X-Guest-Id"


async def user_from_token(db: AsyncSession, token: str) -> User | None:
    """
    The user by JWT or None. The token is valid only while its version matches
    users.token_version: a password change and "log out on all devices" increase it.
    """
    try:
        user_id, version = decode_user_token(token)
    except InvalidTokenError:
        return None
    user = await db.get(User, user_id)
    if user is None or user.token_version != version:
        return None
    return user


async def get_current_user(
        token: str | None = Depends(oauth2_scheme),
        db: AsyncSession = Depends(get_db),
        session_factory: async_sessionmaker[AsyncSession] = Depends(get_session_factory),
) -> User:
    """
    The dependency of "logged-in only" HTTP endpoints: the player by the token from the Authorization: Bearer header, otherwise
    401 not_authenticated. It also marks the player as active for the day: a counter in Redis for the metric
    regence_active_players_today and an event in product_events (at most once a day).
    """
    user = await user_from_token(db, token) if token else None
    if user is None:
        raise _not_authenticated()
    await _mark_active(user, db, session_factory)
    return user


def _not_authenticated() -> ApiError:
    return ApiError(status.HTTP_401_UNAUTHORIZED, "not_authenticated", headers={"WWW-Authenticate": "Bearer"})


async def _mark_active(user: User, db: AsyncSession, session_factory: async_sessionmaker[AsyncSession]) -> None:
    """
    A signed-in request: the player goes into the log context and the daily activity metrics. The day's first request
    writes the ACTIVE event in a short session of its own; the request's read transaction (db) ends first, so one
    request never holds two pool connections at once (task 51.8: under load every request waiting for a second
    connection while holding its first could drain the pool). Later requests of the day only touch Redis.
    """
    bind_log_context(user_id=user.id)  # every log line of this request carries the player (src/core/logging_setup.py)
    await note_active_player(user.id)  # for the "CPU per active player" metric (task 23.3)
    if await product_metrics.first_mark_today(user.id):  # D1/D7/D30 retention (task 23.5)
        await end_reads(db)
        await product_metrics.record_active(session_factory, user.id)


async def optional_user(request: Request, db: AsyncSession = Depends(get_db)) -> User | None:
    """The player by a valid "Authorization: Bearer" token, otherwise None (a guest)."""
    scheme, _, token = request.headers.get("authorization", "").partition(" ")
    if scheme.lower() != "bearer" or not token:
        return None
    return await user_from_token(db, token)


async def get_user_or_guest_id(
        request: Request,
        db: AsyncSession = Depends(get_db),
        session_factory: async_sessionmaker[AsyncSession] = Depends(get_session_factory),
) -> User | str:
    """
    The player by the token (marked active like get_current_user), otherwise the guest id from GUEST_ID_HEADER in the
    canonical hex form of a UUID; without either - 401 not_authenticated.
    """
    user = await optional_user(request, db)
    if user is not None:
        await _mark_active(user, db, session_factory)
        return user
    try:
        return uuid.UUID(request.headers.get(GUEST_ID_HEADER, "")).hex
    except ValueError:
        raise _not_authenticated() from None


def ws_origin_allowed(origin: str | None, allowed: set[str], host: str | None = None, scheme: str | None = None) -> bool:
    """
    Whether a WebSocket handshake may proceed by its Origin header (task 35.8). A browser always sends Origin, so a page
    of another site trying to open our socket is refused. Allowed: the same site (the Origin's host name is the host the
    socket was opened on - the site behind nginx under any domain or port), the configured origins (the development
    client on another port) and a client without the header (a native app, a test, the load test: not a browser, no
    cross-site risk).

    scheme - how the socket reached the server ("https" or "http"; None - unknown). On the same-site rule a plain-text
    page (http) may not open a socket that came over TLS (task 42.18): that page is what a network attacker can
    rewrite. The other way round stays allowed - a page on https behind a proxy that ends TLS before nginx.
    """
    if origin is None:
        return True
    if origin.rstrip("/") in allowed:
        return True
    # The same site: the Origin's host and port are the host the socket was opened on (review 03.12.2026 - comparing
    # the host name alone let another port of the same host through).
    parts = urlsplit(origin)
    if scheme == "https" and parts.scheme.lower() != "https":
        return False
    origin_netloc = parts.netloc.lower()
    return bool(origin_netloc) and host is not None and origin_netloc == host.lower()


# The page scheme that matches a socket's own scheme, when no proxy reports it.
_PAGE_SCHEME = {"wss": "https", "ws": "http"}


async def check_ws_origin(websocket: WebSocket) -> None:
    """The WebSocket dependency that runs before the ticket is spent: a foreign Origin closes with 1008."""
    # nginx sets X-Forwarded-Host itself (api_proxy.inc), so a client cannot choose it; the development proxy sets it too.
    host = websocket.headers.get("x-forwarded-host") or websocket.headers.get("host")
    # nginx sets X-Forwarded-Proto to its own $scheme (api_proxy.inc); without a proxy the socket's scheme tells it.
    scheme = websocket.headers.get("x-forwarded-proto") or _PAGE_SCHEME.get(websocket.url.scheme)
    if not ws_origin_allowed(websocket.headers.get("origin"), settings.ws_allowed_origins, host, scheme):
        raise WebSocketException(code=status.WS_1008_POLICY_VIOLATION, reason="Origin not allowed")


async def get_current_user_ws(
        ticket: str = Query(..., max_length=128, description="One-time ticket from POST /auth/ws-ticket"),
        session_factory: async_sessionmaker[AsyncSession] = Depends(get_session_factory),
) -> User:
    """
    The WebSocket dependency: login by a one-time ticket from the address parameter ?ticket=. A wrong, expired or already
    used ticket - closing with code 1008; Redis unavailable - 1011.

    A JWT in the WebSocket address would end up in the uvicorn and proxy access logs and would stay valid there until the end
    of its
    lifetime. Instead the client gets over HTTP (token in the header) a one-time ticket for WS_TICKET_TTL_S seconds;
    GETDEL guarantees that the ticket works exactly once. In Redis under the key ws_ticket:<ticket> lies
    "player id:token version".

    The user is read in a short session that is closed immediately: a dependency with get_db
    would hold a pool connection for as long as the WebSocket is open. The returned object
    is detached from the session, its fields are already loaded.
    """
    rejected = WebSocketException(code=status.WS_1008_POLICY_VIOLATION, reason="Invalid or expired ticket")
    try:
        raw = await redis_module.redis_client.getdel(f"{WS_TICKET_PREFIX}{ticket}")
    except Exception as exc:
        raise WebSocketException(code=status.WS_1011_INTERNAL_ERROR, reason="Ticket store unavailable") from exc
    if not raw:
        raise rejected

    user_id_str, _, version_str = str(raw).partition(":")
    if not (user_id_str.isascii() and user_id_str.isdigit()):  # a damaged ticket value is a refused ticket, not a 500
        raise rejected
    async with session_factory() as db:
        user = await db.get(User, int(user_id_str))

    # The tokens were revoked between the ticket being issued and the connection - the ticket is invalid too.
    if user is None or str(user.token_version) != version_str:
        raise rejected
    return user


def refuse_kid_mode(code: str) -> Callable[..., Awaitable[None]]:
    """
    A router dependency: 403 with the given code for a player in kid mode (the messages and feed sections). A guest or an
    invalid token passes - the routes themselves decide whether a login is needed.
    """
    async def guard(request: Request, db: AsyncSession = Depends(get_db)) -> None:
        scheme, _, token = request.headers.get("authorization", "").partition(" ")
        if scheme.lower() != "bearer" or not token:
            return
        if kid_mode.is_kid(await user_from_token(db, token)):
            raise ApiError(status.HTTP_403_FORBIDDEN, code)

    return guard
