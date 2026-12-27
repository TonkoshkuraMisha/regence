"""
Sign-in with Lichess (task 55.2; the mini-spec - docs/RESEARCH.md, "Sign-in with Lichess: mini-spec (task 55.1)").
OAuth2 authorization code flow with PKCE at lichess.org, with no scope: Lichess tells who the person is and nothing
else.

Flow.
1. start: a random state and PKCE verifier wait in Redis (oauth_flow.PENDING_TTL_S) under the state, also put in a short
   HttpOnly cookie of this browser; the browser goes to Lichess's consent page. A link of an existing account (from the
   settings, signed in) also keeps the player's id and token_version in the entry.
2. callback: the code is exchanged for an access token (POST /api/token with the verifier; Lichess needs no client
   secret), the account is read with it (GET /api/account: its `id` - the user name in lower case, never changing -
   is the identity's subject), and the token is revoked at once (DELETE /api/token): it is a year-long credential
   and is never written anywhere.
3. Who the player is:
   * a link: the Lichess account is attached to the player of the entry, under the player's row, only while the
     player's token_version is the one of step 1 - a password change, a reset or "sign out everywhere" in between voids
     it (oauth_expired); a Lichess account linked to someone else is refused (oauth_identity_taken);
   * a known identity: that player signs in;
   * else a new account: the subject and a suggested name (the Lichess user name, if the name rules allow it) wait under
     a one-time sign-up token, and the player completes the same sign-up form as a password or Google registration
     (name, consent, age; a player under 16 needs the guardian's consent and code). The account has no e-mail and no
     usable password: Lichess is its way in until the player adds an address.
   A new account also turns on the daily import of the player's Lichess games (task 55.3, start_import): they come for
   the mentor's review and the personal puzzles, and the player turns it off on the import page. A link does not: an
   existing account has made its own import choices, and a link comes again after every password change (which
   unlinks every provider) - it would turn back on an import the player switched off (review of 55.3).
   There is no link by e-mail: Lichess gives no address without a scope we do not ask for.

Lichess's API terms: a User-Agent that says who calls (USER_AGENT_TEMPLATE with PUBLIC_BASE_URL); a flow's requests go
one after another; a 429 pauses the sign-in for PAUSE_S (a Redis key), and start answers oauth_busy meanwhile.

Settings: LICHESS_OAUTH_ENABLED (off - the routes answer oauth_off and the button is hidden), LICHESS_OAUTH_CLIENT_ID,
LICHESS_OAUTH_URL (tests and development point it at a fake). The redirect address is PUBLIC_BASE_URL + CALLBACK_PATH.
The shared parts of the flow - src/services/oauth_flow.py; routes - src/api/oauth.py.
"""

from __future__ import annotations

import logging
import re
import secrets
from urllib.parse import urlencode

import httpx
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from src.core import constant_time
from src.core.config import settings
from src.core.errors import DomainError
from src.core.types import JsonObject
from src.db import redis as redis_module
from src.models.oauth import OAuthIdentity
from src.models.user import User
from src.schemas.user import USERNAME_MAX_LENGTH, USERNAME_MIN_LENGTH
from src.services import account_state, game_import_schedule, oauth_flow
from src.services.oauth_flow import Outcome, safe_next

logger = logging.getLogger(__name__)

PROVIDER = "lichess"
CALLBACK_PATH = "/api/v1/auth/oauth/lichess/callback"
AUTHORIZE_PATH = "/oauth"
TOKEN_PATH = "/api/token"
ACCOUNT_PATH = "/api/account"
# The flow's cookies (Google has its own: a sign-in started with each provider in two tabs does not clash).
STATE_COOKIE = "regence_lichess_state"
SIGNUP_COOKIE = "regence_lichess_signup"
# How long a Lichess endpoint may answer.
HTTP_TIMEOUT_S = 10.0
# Lichess's terms: after a 429, wait a full minute before the next request.
TOO_MANY_REQUESTS = 429
PAUSE_S = 60
PAUSE_KEY = "oauth:lichess:pause"
USER_AGENT_TEMPLATE = "Regence (+{site})"
# Lichess user names: letters, digits, "_" and "-" (the same characters our names allow).
_NAME = re.compile(r"[^A-Za-z0-9_-]")


def enabled() -> bool:
    """Whether the Lichess sign-in is switched on on this installation."""
    return settings.LICHESS_OAUTH_ENABLED


def _base() -> str:
    return settings.LICHESS_OAUTH_URL.rstrip("/")


def redirect_uri() -> str:
    return settings.PUBLIC_BASE_URL.rstrip("/") + CALLBACK_PATH


def _headers(token: str | None = None) -> dict[str, str]:
    headers = {"User-Agent": USER_AGENT_TEMPLATE.format(site=settings.PUBLIC_BASE_URL.rstrip("/")),
               "Accept": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    return headers


def _client() -> httpx.AsyncClient:
    """The HTTP client of one flow (tests replace it with one over a fake transport)."""
    return httpx.AsyncClient(timeout=HTTP_TIMEOUT_S)


def _refusal(code: str) -> DomainError:
    return oauth_flow.refusal(code, PROVIDER)


async def _paused() -> bool:
    return bool(await redis_module.redis_client.exists(PAUSE_KEY))


async def start(next_path: str | None, *, linking: User | None = None) -> tuple[str, str]:
    """Step 1: (Lichess's consent address, the state for the cookie). `linking` - the signed-in player linking Lichess."""
    if not enabled():
        raise _refusal("oauth_off")
    if await _paused():
        raise _refusal("oauth_busy")
    state, verifier = secrets.token_urlsafe(32), oauth_flow.new_verifier()
    pending: JsonObject = {"verifier": verifier, "next": safe_next(next_path)}
    if linking is not None:
        pending |= {"link": linking.id, "version": linking.token_version or 0}
    await oauth_flow.save_pending(PROVIDER, state, pending)
    query = {"response_type": "code", "client_id": settings.LICHESS_OAUTH_CLIENT_ID, "redirect_uri": redirect_uri(),
             "scope": "", "code_challenge_method": "S256", "code_challenge": oauth_flow.challenge(verifier),
             "state": state}
    return f"{_base()}{AUTHORIZE_PATH}?{urlencode(query)}", state


async def _answer(response: httpx.Response, what: str) -> JsonObject:
    """The JSON object of a Lichess answer; a refusal, a 429 (which pauses the sign-in) or no object is oauth_failed."""
    if response.status_code == TOO_MANY_REQUESTS:
        await redis_module.redis_client.set(PAUSE_KEY, "1", ex=PAUSE_S)
        logger.warning("Lichess %s answered 429: the sign-in pauses for %s s", what, PAUSE_S)
        raise _refusal("oauth_failed")
    if response.status_code != 200:
        logger.warning("Lichess %s answered %s", what, response.status_code)
        raise _refusal("oauth_failed")
    try:
        body = response.json()
    except ValueError:
        body = None
    if not isinstance(body, dict):
        logger.warning("Lichess %s answered no JSON object", what)
        raise _refusal("oauth_failed")
    return body


async def _identity(code: str, verifier: str) -> JsonObject:
    """
    Steps 2 of the module docstring: the Lichess account of the code. Lichess unreachable or slow is oauth_failed like a
    refusal. The token never leaves this function: it is revoked before the account is returned.
    """
    try:
        async with _client() as client:
            tokens = await _answer(await client.post(f"{_base()}{TOKEN_PATH}", headers=_headers(), data={
                "grant_type": "authorization_code", "code": code, "code_verifier": verifier,
                "redirect_uri": redirect_uri(), "client_id": settings.LICHESS_OAUTH_CLIENT_ID}), "token endpoint")
            token = str(tokens.get("access_token") or "")
            if not token:
                logger.warning("Lichess token endpoint answered no access token")
                raise _refusal("oauth_failed")
            try:
                account = await _answer(await client.get(f"{_base()}{ACCOUNT_PATH}", headers=_headers(token)),
                                        "account endpoint")
            finally:
                await _revoke(client, token)
    except httpx.HTTPError as exc:
        logger.warning("Lichess sign-in request failed: %s", type(exc).__name__)
        raise _refusal("oauth_failed") from exc
    if not isinstance(account.get("id"), str) or not account["id"]:
        logger.warning("Lichess account answer has no id")
        raise _refusal("oauth_failed")
    return account


async def _revoke(client: httpx.AsyncClient, token: str) -> None:
    """Revoke the access token: the sign-in is done with it. A failure is logged, not the player's problem."""
    try:
        response = await client.delete(f"{_base()}{TOKEN_PATH}", headers=_headers(token))
        if response.status_code == TOO_MANY_REQUESTS:
            await redis_module.redis_client.set(PAUSE_KEY, "1", ex=PAUSE_S)
        if response.status_code not in (200, 204):
            logger.warning("Lichess token revocation answered %s", response.status_code)
    except httpx.HTTPError as exc:
        logger.warning("Lichess token revocation failed: %s", type(exc).__name__)


def suggest_username(lichess_name: str) -> str:
    """The Lichess user name as a suggestion (the player changes it), if our name rules allow it; else empty."""
    name = _NAME.sub("", lichess_name)[:USERNAME_MAX_LENGTH]
    return name if len(name) >= USERNAME_MIN_LENGTH and any(c.isalpha() for c in name) else ""


async def callback(db: AsyncSession, *, code: str, state: str, cookie_state: str | None) -> Outcome:
    """Steps 2 and 3 of the module docstring."""
    if not enabled():
        raise _refusal("oauth_off")
    if not cookie_state or not constant_time.same(cookie_state, state):
        raise _refusal("oauth_failed")
    pending = await oauth_flow.take_pending(PROVIDER, state)
    if pending is None:
        raise DomainError("oauth_expired")
    account = await _identity(code, str(pending["verifier"]))
    subject = str(account["id"]).lower()
    name = str(account.get("username") or subject)
    if "link" in pending:
        await link_existing(db, int(pending["link"]), int(pending["version"]), subject)
        return Outcome(next_path=str(pending["next"]), linked=True)
    user = await oauth_flow.find_player(db, PROVIDER, subject)
    if user is not None:
        if account_state.is_closed(user):
            raise DomainError("oauth_account_closed")
        return Outcome(next_path=str(pending["next"]), user=user)
    token = await oauth_flow.save_signup(PROVIDER, {
        "sub": subject, "email": "", "username": suggest_username(name), "lichess_name": name,
        "next": pending["next"]})
    return Outcome(next_path=str(pending["next"]), signup_token=token)


async def start_import(db: AsyncSession, user: User, lichess_name: str) -> None:
    """
    Task 55.3: a new account's recent Lichess games come for the mentor's review and the personal puzzles - the daily
    import is turned on with the user name Lichess confirmed (game_import_schedule.subscribe_verified, in a savepoint:
    it never costs the sign-up; the caller commits).
    """
    await game_import_schedule.subscribe_verified(db, user, PROVIDER, lichess_name)


async def link_existing(db: AsyncSession, user_id: int, version: int, subject: str) -> None:
    """
    Attach the Lichess account to the signed-in player who started the link, under the player's row (FOR NO KEY UPDATE):
    a password change, a reset or "sign out everywhere" racing it either commits first - the token_version moved, the
    link is void (oauth_expired) - or waits and then removes it (oauth_flow.forget_identities). Linking the same Lichess
    account again is a no-op; one linked to another player, or a second Lichess account of this player, meets a unique
    key and is refused oauth_identity_taken.
    """
    user = await db.scalar(select(User).where(User.id == user_id).with_for_update(key_share=True)
                           .execution_options(populate_existing=True))
    if user is None or account_state.is_closed(user) or (user.token_version or 0) != version:
        await db.rollback()
        raise DomainError("oauth_expired")
    owner = await db.scalar(select(OAuthIdentity.user_id).where(OAuthIdentity.provider == PROVIDER,
                                                                OAuthIdentity.subject == subject))
    if owner == user.id:
        await db.commit()
        return
    if owner is not None:
        await db.rollback()
        raise _refusal("oauth_identity_taken")
    db.add(OAuthIdentity(provider=PROVIDER, subject=subject, user_id=user.id))
    try:
        await db.commit()
    except IntegrityError:
        await db.rollback()
        raise _refusal("oauth_identity_taken") from None
