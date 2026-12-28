"""
Registration and login (/auth).

* Registration: username rules - src/schemas/user.py; the account rules (reserved names, the invite code of a closed
  registration, the starting rating, kid mode under 16) - src/services/registration.py, shared with the Google sign-up
  (src/api/oauth.py).
* Login: the password is checked against the hash (src/core/security.py). Brute force is limited twice - all attempts from one
address and
  failed attempts per account (settings RATE_LIMIT_LOGIN_*). For a non-existent name a dummy
  password is checked, so that the response time does not reveal whether such an account exists.
* Session: a short access token in the response and a refresh token in an HttpOnly cookie (src/services/auth_sessions.py);
  /refresh issues a new access token, /logout ends the session on this device, /logout-all and a password change
  revoke all tokens and close the player's open WebSockets.
* /ws-ticket - a one-time ticket for connecting a WebSocket (see src/api/deps.py).
* An account waiting for deletion (src/services/account.py) does not log in: /login answers 403 account_deletion_pending
  with the date, and /restore with the same name and password cancels the deletion and logs in.
"""

import logging
import secrets

from fastapi import APIRouter, Depends, Form, Request, Response, status
from fastapi.responses import JSONResponse
from fastapi.security import OAuth2PasswordRequestForm
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from src.api.deps import WS_TICKET_PREFIX, get_current_user
from src.api.rate_limit import (
    FailedAttemptGuard,
    account_attempt_guard,
    client_ip,
    enforce_rate_limit,
    limit_address,
    section_limit,
)
from src.api.signup import review_new_account
from src.core.config import settings
from src.core.errors import ApiError, error_payload
from src.core.security import (
    PasswordHasherBusyError,
    check_password,
    create_user_token,
    hash_password,
    password_needs_rehash,
)
from src.core.types import JsonObject
from src.db import redis as redis_module
from src.db.session import end_reads, get_db
from src.models.user import USERNAME_COLUMN_LENGTH, User
from src.schemas.user import (
    PASSWORD_MAX_LENGTH,
    PASSWORD_MIN_LENGTH,
    UserCreate,
    UserResponse,
    username_key,
)
from src.services import account as account_service
from src.services import (
    auth_sessions,
    email_links,
    google_oauth,
    known_device,
    password_policy,
    registration,
    turnstile,
    two_factor,
)

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/auth", tags=["Authentication"], dependencies=[Depends(section_limit("auth"))])

# A hash for comparison when the user does not exist: the response takes as long as with
# a wrong password, and by timing one cannot tell whether the account exists.


@router.post("/register", response_model=UserResponse, status_code=status.HTTP_201_CREATED)
async def register_user(user_in: UserCreate, request: Request, db: AsyncSession = Depends(get_db)) -> User:
    """
    Registration (without login): creates a row in users and returns the data of the new player; the token is issued by a
    separate
    request /auth/login. Order of checks: registration limit per address -> the Turnstile token when the bot protection
    is on (captcha_failed, 400; task 41.2) -> consent to the terms (terms_not_accepted,
    400; task 23.1) -> invite code (when registration is
    closed) -> reserved name -> name availability case-insensitively. Refusals - codes
    too_many_registrations (429), registration_invite_* (403), username_reserved and username_taken (400),
    password_too_common (400: a common password or the name itself, task 41.30 - checked before the hash).
    """
    await enforce_rate_limit(
        "register", f"ip:{limit_address(request)}",
        settings.RATE_LIMIT_REGISTER_PER_IP, settings.RATE_LIMIT_REGISTER_WINDOW_S,
        "too_many_registrations",
    )
    # Bot protection (task 41.2): with Turnstile on, only a token Cloudflare confirms passes - before the costly hash.
    if turnstile.enabled() and not await turnstile.verify(user_in.captcha_token or "", client_ip(request)):
        raise ApiError(status.HTTP_400_BAD_REQUEST, "captcha_failed")

    # A common password or the player's own name is refused before the costly hash (task 41.30).
    password_policy.ensure_acceptable(user_in.password, user_in.username)
    hashed = await hash_password(user_in.password)  # before any DB work: no connection is held while it waits
    new_user = await registration.create_account(db, user_in, hashed)
    created = await registration.finish(db, new_user)
    await review_new_account(db, created, request)  # ban evasion to a moderator (task 49.8), as the Google path
    return created


async def _find_login_user(db: AsyncSession, username: str) -> User | None:
    """A record for login: first the exact name, then case-insensitively (username_key)."""
    result = await db.execute(select(User).where(User.username == username))
    user = result.scalars().first()
    if user is None:
        # Login in any case: "misha" will find the account "Misha".
        result = await db.execute(select(User).where(User.username_key == username_key(username)))
        user = result.scalars().first()
    return user


async def _known_device(db: AsyncSession, request: Request, username: str, key: str) -> str | None:
    """
    The device id of the browser's known-device cookie for this account, checked against the account's current
    token_version (TD-32: a password change or "sign out everywhere" ends it); None without a valid cookie. The account
    is read only when a cookie came, and the read ends before the rate limiter's Redis calls.
    """
    token = known_device.read_cookie(request.cookies)
    if not token:
        return None
    user = await _find_login_user(db, username)
    await end_reads(db)
    if user is None:
        return None
    return known_device.device_of(token, key, token_version=user.token_version or 0)


# The longest name that can sign in: the width of users.username, not the registration cap (USERNAME_MAX_LENGTH) - names
# registered before the cap was lowered, or grown by NFKC normalisation, are longer and must still sign in (task 39.86).
LOGIN_NAME_MAX_LENGTH = USERNAME_COLUMN_LENGTH


async def _authenticate(request: Request, form_data: OAuth2PasswordRequestForm, db: AsyncSession,
                        otp: str | None = None, refuse_pending_deletion: bool = False) -> User:
    """
    The player by name and password, or 401 login_failed for a wrong name or password (the same answer for both).
    With two-step sign-in on (task 35.13) the form must also carry the code: none - 401 two_factor_required (the client
    asks for it and sends the form again), a wrong or reused one - 401 two_factor_invalid, counted as a failed attempt.
    refuse_pending_deletion (the login): an account waiting for deletion is refused right after the password - before the
    second step, so its code is not spent and the "restore" that follows can use it (cold audit, task 39.18).

    Password guessing is limited twice: all attempts from one IP (brute force across many accounts)
    and failed attempts per account (brute force of one password from many addresses). A browser known to the account
    (src/services/known_device.py, task 43.15 P2-22) counts its failed attempts apart from the account's shared counter,
    so a stranger's wrong passwords for the name do not lock the owner out on their own device.
    """
    await enforce_rate_limit(
        "login", f"ip:{limit_address(request)}",
        settings.RATE_LIMIT_LOGIN_PER_IP, settings.RATE_LIMIT_LOGIN_WINDOW_S,
        "too_many_login_attempts",
    )
    if len(form_data.username.strip()) > LOGIN_NAME_MAX_LENGTH:
        # No account has such a name: the answer of a wrong name, before the name reaches the limiter's keys, the device
        # check or a query (task 39.86: a 1 MB name made a 1 MB Redis key per request).
        raise ApiError(status.HTTP_401_UNAUTHORIZED, "login_failed", headers={"WWW-Authenticate": "Bearer"})
    key = username_key(form_data.username)
    account_key = f"account:{key}"
    # Only the sign-in splits its counter by device: the other checks of the account's secret (password change, account
    # settings, the second step's setup) need a signed-in session, so a stranger cannot spend their shared counter.
    device = await _known_device(db, request, form_data.username, key)
    if device is not None:
        account_key = f"{account_key}:device:{device}"
    # The attempt is counted before the slow checks and given back unless they fail (task 39.6): parallel guesses
    # from many addresses can no longer all pass "the limit is not reached yet".
    async with account_attempt_guard(account_key, "account_login_locked") as attempt:
        return await _check_login(db, form_data, otp, attempt, refuse_pending_deletion)


async def _check_login(db: AsyncSession, form_data: OAuth2PasswordRequestForm, otp: str | None,
                       attempt: FailedAttemptGuard, refuse_pending_deletion: bool) -> User:
    """The password and the second step of _authenticate; a wrong one marks the reserved attempt failed."""
    user = await _find_login_user(db, form_data.username)
    await end_reads(db)  # the hash may wait for a slot: not with a pool connection held
    password_ok = await check_password(form_data.password, user.hashed_password if user else None)

    if user is None or not password_ok:
        attempt.failed()
        raise ApiError(status.HTTP_401_UNAUTHORIZED, "login_failed", headers={"WWW-Authenticate": "Bearer"})
    if password_needs_rehash(user.hashed_password):
        # A bcrypt hash from before task 35.13 (or older Argon2id parameters): the password is proven, store Argon2id.
        # Best effort: a busy hasher skips the upgrade (the next login does it) instead of refusing a correct password.
        try:
            # Only over the hash just checked (task 39.122): a reset committed meanwhile is not undone.
            await auth_sessions.write_password(db, user, user.hashed_password, await hash_password(form_data.password))
            await db.commit()  # the new hash, or only the end of the lock (a rollback would expire `user`)
        except PasswordHasherBusyError:
            logger.info("Password rehash for user %s postponed: the hasher is busy", user.id)
    when = account_service.deletion_date(user)
    if refuse_pending_deletion and when is not None and user.deleted_at is None:
        raise ApiError(status.HTTP_403_FORBIDDEN, "account_deletion_pending", delete_after=when.date().isoformat())
    if two_factor.is_on(user):
        if not otp:
            raise ApiError(status.HTTP_401_UNAUTHORIZED, "two_factor_required")
        # Spent atomically in the database (task 39.5): of two parallel sign-ins with one code only one passes.
        if not await two_factor.consume_code(db, user, otp):
            attempt.failed()
            raise ApiError(status.HTTP_401_UNAUTHORIZED, "two_factor_invalid")
    return user


async def _open_session(response: Response, user: User, request: Request) -> JsonObject:
    """
    A short access token in the body, the long-login refresh cookie (src/services/auth_sessions.py) and the known-device
    cookie of the account (src/services/known_device.py). Called only after _authenticate proved the password.
    """
    token = await auth_sessions.issue(user.id, user.token_version or 0, request.headers.get("user-agent"))
    auth_sessions.set_refresh_cookie(response, token)
    # The password was just proven here (P2-22); the stored key is what the sign-in form's name is looked up by.
    known_device.set_cookie(response, user.username_key or username_key(user.username), user.token_version or 0)
    return {"access_token": create_user_token(user), "token_type": "bearer"}


@router.post("/login", response_model=None)
async def login(
        request: Request,
        response: Response,
        form_data: OAuth2PasswordRequestForm = Depends(),
        otp: str | None = Form(None, max_length=32, description="The two-step sign-in code, when it is on"),
        db: AsyncSession = Depends(get_db)
) -> JsonObject:
    """
    Login by name and password (OAuth2 form: fields username and password). Returns a short access token and sets
    the long-login refresh cookie. A wrong name or password - 401 login_failed; an account waiting for deletion -
    403 account_deletion_pending with the deletion date (the client offers /auth/restore).
    """
    user = await _authenticate(request, form_data, db, otp, refuse_pending_deletion=True)
    return await _open_session(response, user, request)


@router.post("/restore", response_model=None)
async def restore_account(
        request: Request,
        response: Response,
        form_data: OAuth2PasswordRequestForm = Depends(),
        otp: str | None = Form(None, max_length=32, description="The two-step sign-in code, when it is on"),
        db: AsyncSession = Depends(get_db)
) -> JsonObject:
    """
    Cancels a requested account deletion during the grace period and logs in (the same form and limits as /login). For an
    account that is not waiting for deletion it is a plain login.
    """
    user = await _authenticate(request, form_data, db, otp)
    await account_service.restore(db, user)
    return await _open_session(response, user, request)


@router.post("/refresh", response_model=None)
async def refresh_session(request: Request, response: Response,
                          db: AsyncSession = Depends(get_db)) -> JsonObject | JSONResponse:
    """
    A new short access token from the refresh cookie (task 17.5): the client calls it on page load and shortly before
    the token expires. 401 - there is no session or it was revoked (logout, "log out everywhere", password change, account
    deletion).
    The version is checked before anything is written (task 51.8): the token's owner is read, compared with the
    database, and only a token of the player's current version is rotated - a revoked (older) one is erased and refused,
    it no longer gets a fresh 30-day key and its device back in the list first; a newer one (the read lagged) is
    refused but kept.
    """
    token = auth_sessions.read_refresh_cookie(request.cookies)
    try:
        owner = await auth_sessions.owner_of(token)
        user = await db.get(User, owner[0]) if owner else None
        await end_reads(db)                       # the read is done: no pool connection held across the Redis swap
        version = (user.token_version or 0) if user is not None else None
        if owner is not None and (user is None or user.deleted_at is not None
                                  or (version is not None and owner[1] < version)):
            # A revoked sign-in: its key and its device go, nothing new is written. The refusal is known already, so a
            # failed erase still answers 401 (the version check refuses the token anyway; forget_all and the TTL
            # clean up) - a 503 would only have the client retry a token proved dead.
            try:
                await auth_sessions.revoke(token)
            except auth_sessions.SessionStoreUnavailable:
                logger.warning("A revoked refresh token could not be erased; refused anyway")
            return _refresh_refused()
        # A record NEWER than the version just read means the database read lagged a commit: it is not erased (as in
        # the device list, only an older version is), rotate refuses it without writing and the answer is 401.
        found = await auth_sessions.rotate(token, request.headers.get("user-agent"),
                                           version=version) if version is not None else None
    except auth_sessions.SessionStoreUnavailable:
        # Nothing is known about the session: 503 and the cookie stays, so the client retries (task 42.3); a 401 here
        # erased the cookie and signed the player out for good over a Redis blip.
        raise ApiError(status.HTTP_503_SERVICE_UNAVAILABLE, "session_store_unavailable") from None
    if user is None or found is None or found[0] != user.id:
        return _refresh_refused()
    # The rotated token goes to the cookie (task 36.12); within the grace of a replaced token the cookie already has it,
    # and a device past its rotations of the hour keeps its cookie (task 39.202).
    if found[2] is not None:
        auth_sessions.set_refresh_cookie(response, found[2])
    return {"access_token": create_user_token(user), "token_type": "bearer"}


def _refresh_refused() -> JSONResponse:
    """401 not_authenticated that also clears the refresh cookie (built here, not raised: the cleared cookie would be
    lost with an exception)."""
    rejected = JSONResponse({"detail": error_payload("not_authenticated")}, status_code=401,
                            headers={"WWW-Authenticate": "Bearer"})
    auth_sessions.clear_refresh_cookie(rejected)
    return rejected


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
async def logout(request: Request) -> Response:
    """Logout on this device: the refresh session is deleted, the cookie is cleared. The client forgets the access token
    itself. 503 session_store_unavailable - the session could not be deleted (Redis down, or another tab kept rotating
    it): the cookie stays, so the client retries the logout instead of leaving a live session behind (task 39.212)."""
    try:
        await auth_sessions.revoke(auth_sessions.read_refresh_cookie(request.cookies))
    except auth_sessions.SessionStoreUnavailable:
        raise ApiError(status.HTTP_503_SERVICE_UNAVAILABLE, "session_store_unavailable") from None
    response = Response(status_code=status.HTTP_204_NO_CONTENT)
    auth_sessions.clear_refresh_cookie(response)
    return response


@router.post("/ws-ticket", response_model=None)
async def issue_ws_ticket(current_user: User = Depends(get_current_user)) -> JsonObject:
    """
    A one-time ticket for connecting a WebSocket (?ticket=...), valid for WS_TICKET_TTL_S seconds.
    A JWT in the WebSocket address would end up in server and proxy logs. Only for logged-in users; at most
    RATE_LIMIT_WS_TICKETS tickets per minute per player. The ticket is stored in Redis (ws_ticket:<ticket>) and is taken
    on connection (src/api/deps.get_current_user_ws).
    """
    await enforce_rate_limit(
        "ws_ticket", f"user:{current_user.id}", settings.RATE_LIMIT_WS_TICKETS, 60,
        "too_many_reconnects",
    )
    ticket = secrets.token_urlsafe(32)
    await redis_module.redis_client.set(
        f"{WS_TICKET_PREFIX}{ticket}",
        f"{current_user.id}:{current_user.token_version}",
        ex=settings.WS_TICKET_TTL_S,
    )
    return {"ticket": ticket, "expires_in": settings.WS_TICKET_TTL_S}


@router.get("/sessions", response_model=None)
async def my_devices(request: Request, current_user: User = Depends(get_current_user)) -> JsonObject:
    """The signed-in devices of the player (task 36.12): browser and system codes, dates, which one is this."""
    current = auth_sessions.read_refresh_cookie(request.cookies)
    return {"sessions": await auth_sessions.devices(current_user.id, current,
                                                    token_version=current_user.token_version or 0)}


@router.delete("/sessions/{session_id}", status_code=status.HTTP_204_NO_CONTENT)
async def sign_device_out(session_id: str, current_user: User = Depends(get_current_user)) -> Response:
    """Signs one device out (its refresh token stops working); 404 session_not_found for an unknown id."""
    if not await auth_sessions.revoke_session(current_user.id, session_id):
        raise ApiError(status.HTTP_404_NOT_FOUND, "session_not_found")
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/logout-all", status_code=status.HTTP_204_NO_CONTENT)
async def logout_everywhere(current_user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)) -> None:
    """Logout on all devices: all issued tokens (including the current one) stop being valid."""
    await auth_sessions.revoke_everywhere(db, current_user)


class PasswordChange(BaseModel):
    """Password change: the current password for confirmation and the new one (at least 8 characters)."""
    current_password: str = Field(..., max_length=128)
    new_password: str = Field(..., min_length=PASSWORD_MIN_LENGTH, max_length=PASSWORD_MAX_LENGTH)


@router.post("/change-password", response_model=None)
async def change_password(
        payload: PasswordChange,
        request: Request,
        response: Response,
        current_user: User = Depends(get_current_user),
        db: AsyncSession = Depends(get_db),
) -> JsonObject:
    """
    Password change. All previously issued tokens are revoked (in case the password is changed because of
    a leak), and the current client gets a new token so that it stays logged in.
    A wrong current password - 400 wrong_current_password; such attempts are counted by the same counter as
    failed logins to the account.
    """
    account = f"account:{current_user.username_key or username_key(current_user.username)}"
    checked_hash, checked_version = current_user.hashed_password, current_user.token_version
    await end_reads(db)  # the read of get_current_user: no pool connection held across Redis and the hash
    async with account_attempt_guard(account, "too_many_password_attempts") as attempt:
        if not await check_password(payload.current_password, checked_hash):
            attempt.failed()
            raise ApiError(status.HTTP_400_BAD_REQUEST, "wrong_current_password")

    password_policy.ensure_acceptable(payload.new_password, current_user.username)  # task 41.30
    new_hash = await hash_password(payload.new_password)
    # Written only over the hash just checked (task 39.122): a reset by e-mail committed while the hashes ran wins, and
    # the old password - maybe the leaked one - no longer counts, so the change is refused like a wrong one.
    if not await auth_sessions.write_password(db, current_user, checked_hash, new_hash, checked_version):
        # Revoked meanwhile ("log out everywhere"): this session is gone, as get_current_user would answer next time.
        if await db.scalar(select(User.token_version).where(User.id == current_user.id)) != checked_version:
            raise ApiError(status.HTTP_401_UNAUTHORIZED, "not_authenticated", headers={"WWW-Authenticate": "Bearer"})
        raise ApiError(status.HTTP_400_BAD_REQUEST, "wrong_current_password")
    # A reset letter sent before the change must not undo it (task 39.88); committed with the revocation below, which
    # also spends the unconfirmed address letters (task 39.116).
    await email_links.spend_unused(db, current_user.id, email_links.RESET)
    # A Google account linked by an intruder's address no longer signs in (task 39.117, owner decision 22.12.2026).
    await google_oauth.forget_identities(db, current_user.id)
    await auth_sessions.revoke_everywhere(db, current_user)
    # The previous refresh sessions were revoked together with the token version; this client gets a new one.
    auth_sessions.set_refresh_cookie(response, await auth_sessions.issue(current_user.id, current_user.token_version,
                                                                        request.headers.get("user-agent")))
    # The known devices ended with the version too (TD-32); this browser just proved the password, so it stays known.
    known_device.set_cookie(response, current_user.username_key or username_key(current_user.username),
                            current_user.token_version)
    return {"access_token": create_user_token(current_user), "token_type": "bearer"}
