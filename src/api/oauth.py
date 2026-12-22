"""
Sign-in with Google (task 23.4): the start (a redirect to Google), the callback (a redirect back
to the site), the sign-up form's data and its completion, the player's identities and unlinking. The flow and its rules -
src/services/google_oauth.py; a new account follows the password registration rules (src/services/registration.py).
Whether it is set up the client learns from GET /beta/config (google_sign_in).

The callback ends with a redirect to the site (PUBLIC_BASE_URL): after a sign-in - to the page the player started from,
with the long-login refresh cookie set (the page gets its access token by /auth/refresh, as on every load); for a new
player - to /?oauth_signup=<token>, where the client asks for the name and the consent; on a refusal - to
/?oauth_error=<code>.
"""


from fastapi import APIRouter, Depends, Query, Request, Response, status
from fastapi.responses import RedirectResponse
from pydantic import Field
from sqlalchemy.ext.asyncio import AsyncSession

from src.api.deps import get_current_user
from src.api.rate_limit import client_ip, enforce_rate_limit, rate_limit
from src.api.signup import review_new_account
from src.core import constant_time
from src.core.config import settings
from src.core.errors import ApiError, DomainError
from src.core.security import create_user_token, hash_password
from src.core.types import JsonObject
from src.db.session import get_db
from src.models.user import User
from src.schemas.user import AccountFields
from src.services import auth_sessions, google_oauth, registration, two_factor

router = APIRouter(prefix="/auth/oauth", tags=["Authentication"],
                   dependencies=[Depends(rate_limit("oauth", "RATE_LIMIT_PUZZLES", code="rate_limited"))])

_CODES = {"oauth_off": status.HTTP_404_NOT_FOUND, "oauth_expired": status.HTTP_410_GONE,
          "oauth_last_method": status.HTTP_409_CONFLICT, "oauth_already_registered": status.HTTP_409_CONFLICT}


class SignupIn(AccountFields):
    """The Google sign-up completion: the account fields and the one-time token of the callback."""
    token: str = Field(..., min_length=16, max_length=128)


def _flow_cookie(response: Response, name: str, value: str, max_age: int) -> None:
    # Lax, not Strict: the state cookie must come back with Google's top-level redirect to the callback.
    response.set_cookie(name, value, max_age=max_age, httponly=True, secure=auth_sessions.cookie_secure(), samesite="lax",
                        path=google_oauth.COOKIE_PATH)


async def _signed_in(response: Response, user: User, request: Request) -> None:
    token = await auth_sessions.issue(user.id, user.token_version or 0, request.headers.get("user-agent"))
    auth_sessions.set_refresh_cookie(response, token)


@router.get("/google/start", response_model=None)
async def google_start(next: str | None = Query(None, max_length=300)) -> RedirectResponse:
    try:
        url, state = await google_oauth.start(next)
    except DomainError as exc:
        return RedirectResponse(google_oauth.site_url("/", oauth_error=exc.code), status_code=status.HTTP_303_SEE_OTHER)
    response = RedirectResponse(url, status_code=status.HTTP_303_SEE_OTHER)
    _flow_cookie(response, google_oauth.STATE_COOKIE, state, google_oauth.PENDING_TTL_S)
    return response


@router.get("/google/callback", response_model=None)
async def google_callback(request: Request, code: str | None = Query(None, max_length=2000),
                          state: str = Query("", max_length=200), error: str | None = Query(None, max_length=100),
                          db: AsyncSession = Depends(get_db)) -> RedirectResponse:
    """Google's redirect back: sign in, or send the new player to the sign-up form, or report the refusal."""
    cookie_state = request.cookies.get(google_oauth.STATE_COOKIE)
    try:
        if error or not code:
            # The player pressed "Cancel" on Google's page, or Google refused.
            raise DomainError("oauth_cancelled")
        outcome = await google_oauth.callback(db, code=code, state=state, cookie_state=cookie_state)
        if outcome.user is not None and two_factor.is_on(outcome.user):
            # Google would skip the second step (task 35.13): such an account signs in by password and code.
            raise DomainError("two_factor_use_password")
    except DomainError as exc:
        response = RedirectResponse(google_oauth.site_url("/", oauth_error=exc.code),
                                    status_code=status.HTTP_303_SEE_OTHER)
    else:
        if outcome.user is not None:
            response = RedirectResponse(google_oauth.site_url(outcome.next_path), status_code=status.HTTP_303_SEE_OTHER)
            await _signed_in(response, outcome.user, request)
        else:
            response = RedirectResponse(google_oauth.site_url("/", oauth_signup=outcome.signup_token or ""),
                                        status_code=status.HTTP_303_SEE_OTHER)
            _flow_cookie(response, google_oauth.SIGNUP_COOKIE, outcome.signup_token or "", google_oauth.SIGNUP_TTL_S)
    response.delete_cookie(google_oauth.STATE_COOKIE, path=google_oauth.COOKIE_PATH)
    return response


@router.get("/google/signup/{token}", response_model=None)
async def google_signup_info(token: str) -> JsonObject:
    try:
        return await google_oauth.signup_info(token)
    except DomainError as exc:
        raise exc.to_http(_CODES.get(exc.code, status.HTTP_400_BAD_REQUEST)) from exc


@router.post("/google/signup", response_model=None)
async def google_signup(payload: SignupIn, request: Request, response: Response,
                        db: AsyncSession = Depends(get_db)) -> JsonObject:
    """
    Complete a Google sign-up: the same checks as a password registration (the registration limit per address, consent,
    age, invite code, name), no usable password, Google's verified e-mail kept (not for a player under 16, task 39.2).
    Signs in like /auth/login.
    """
    await enforce_rate_limit(
        "register", f"ip:{client_ip(request)}",
        settings.RATE_LIMIT_REGISTER_PER_IP, settings.RATE_LIMIT_REGISTER_WINDOW_S,
        "too_many_registrations",
    )
    cookie = request.cookies.get(google_oauth.SIGNUP_COOKIE) or ""
    if not constant_time.same(cookie, payload.token):
        raise DomainError("oauth_failed").to_http(status.HTTP_403_FORBIDDEN)
    try:
        info = await google_oauth.signup_info(payload.token)
    except DomainError as exc:
        raise exc.to_http(_CODES.get(exc.code, status.HTTP_400_BAD_REQUEST)) from exc
    # The account is built before the token is used up: a taken name or a missing consent lets the player try again.
    unusable = await hash_password(google_oauth.unusable_password())  # before any DB work
    # A child's Google address is the child's, not the guardian's: it is not recorded (task 39.2) - the guardian binds
    # their own address with the guardian code, and the club consent letters go there.
    email = None if payload.under_16 else await google_oauth.free_email(db, info["email"] or "")
    try:
        user = await registration.create_account(db, payload, unusable, email)
    except ApiError as exc:
        # The address met at the write is this Google account's own player, signed up from another tab (task 39.121).
        if exc.code == "email_taken" and await google_oauth.already_registered(db, payload.token):
            raise DomainError("oauth_already_registered").to_http(_CODES["oauth_already_registered"]) from exc
        raise
    try:
        signup = await google_oauth.take_signup(payload.token)
    except DomainError as exc:
        await db.rollback()
        raise exc.to_http(_CODES.get(exc.code, status.HTTP_400_BAD_REQUEST)) from exc
    try:
        await google_oauth.link(db, user, signup)
    except DomainError as exc:
        raise exc.to_http(_CODES.get(exc.code, status.HTTP_400_BAD_REQUEST)) from exc
    user = await registration.finish(db, user)
    # Ban evasion to a moderator, like a password registration (task 39.119: this channel used to skip it).
    await review_new_account(db, user, request)
    await _signed_in(response, user, request)
    response.delete_cookie(google_oauth.SIGNUP_COOKIE, path=google_oauth.COOKIE_PATH)
    return {"access_token": create_user_token(user), "token_type": "bearer", "next": signup["next"]}


@router.get("/identities", response_model=None)
async def identities(user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)) -> JsonObject:
    return {"identities": await google_oauth.identities(db, user), "google": google_oauth.enabled()}


@router.delete("/identities/google", status_code=status.HTTP_204_NO_CONTENT)
async def unlink_google(user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)) -> None:
    try:
        await google_oauth.unlink(db, user)
    except DomainError as exc:
        raise exc.to_http(_CODES.get(exc.code, status.HTTP_400_BAD_REQUEST)) from exc
