"""
Sign-in with other providers - Google (task 23.4) and Lichess (task 55.2): the start (a redirect to the provider), the
callback (a redirect back to the site), the sign-up form's data and its completion, linking Lichess to a signed-in
account, the player's identities and unlinking. The flows and their rules - src/services/google_oauth.py,
src/services/lichess_oauth.py and their shared part src/services/oauth_flow.py; a new account follows the password
registration rules (src/services/registration.py). Whether each is set up the client learns from GET /beta/config
(google_sign_in, lichess_sign_in).

The callback ends with a redirect to the site (PUBLIC_BASE_URL): after a sign-in - to the page the player started from,
with the long-login refresh cookie set (the page gets its access token by /auth/refresh, as on every load); for a new
player - to /?oauth_signup=<token>&oauth_provider=<provider>, where the client asks for the name and the consent; after a
link - to the page it started from with oauth_linked=<provider>; on a refusal - to
/?oauth_error=<code>&oauth_provider=<provider>.
"""

import logging
from types import ModuleType
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, status
from fastapi.responses import RedirectResponse
from pydantic import Field
from sqlalchemy.ext.asyncio import AsyncSession

from src.api.account import EmailRemoveRequest, check_account_owner
from src.api.deps import get_current_user
from src.api.rate_limit import enforce_rate_limit, limit_address, rate_limit
from src.api.signup import review_new_account
from src.core import constant_time
from src.core.config import settings
from src.core.errors import ApiError, DomainError
from src.core.security import create_user_token, hash_password
from src.core.types import JsonObject
from src.db.session import get_db
from src.models.user import User
from src.schemas.user import AccountFields
from src.services import auth_sessions, google_oauth, lichess_oauth, oauth_flow, registration, two_factor

router = APIRouter(prefix="/auth/oauth", tags=["Authentication"],
                   dependencies=[Depends(rate_limit("oauth", "RATE_LIMIT_PUZZLES", code="rate_limited"))])

logger = logging.getLogger(__name__)

Provider = Literal["google", "lichess"]
# The flow of each provider: enabled(), start(), callback(), its STATE_COOKIE and SIGNUP_COOKIE.
FLOWS: dict[str, ModuleType] = {"google": google_oauth, "lichess": lichess_oauth}

_CODES = {"oauth_off": status.HTTP_404_NOT_FOUND, "oauth_expired": status.HTTP_410_GONE,
          "oauth_last_method": status.HTTP_409_CONFLICT, "oauth_already_registered": status.HTTP_409_CONFLICT,
          "oauth_identity_taken": status.HTTP_409_CONFLICT,
          "oauth_other_account": status.HTTP_409_CONFLICT, "oauth_busy": status.HTTP_503_SERVICE_UNAVAILABLE}


class LinkIn(EmailRemoveRequest):
    """Linking Lichess proves the owner like binding an address: the password, or the guardian code on a child's account."""


class SignupIn(AccountFields):
    """A provider sign-up's completion: the account fields and the one-time token of the callback."""
    token: str = Field(..., min_length=16, max_length=128)


def _http(exc: DomainError) -> HTTPException:
    return exc.to_http(_CODES.get(exc.code, status.HTTP_400_BAD_REQUEST))


def _flow_cookie(response: Response, name: str, value: str, max_age: int) -> None:
    # Lax, not Strict: the state cookie must come back with the provider's top-level redirect to the callback.
    response.set_cookie(name, value, max_age=max_age, httponly=True, secure=auth_sessions.cookie_secure(), samesite="lax",
                        path=oauth_flow.COOKIE_PATH)


def _refused(provider: str, exc: DomainError) -> RedirectResponse:
    return RedirectResponse(oauth_flow.site_url("/", oauth_error=exc.code, oauth_provider=provider),
                            status_code=status.HTTP_303_SEE_OTHER)


async def _signed_in(response: Response, user: User, request: Request) -> None:
    token = await auth_sessions.issue(user.id, user.token_version or 0, request.headers.get("user-agent"))
    auth_sessions.set_refresh_cookie(response, token)


@router.get("/{provider}/start", response_model=None)
async def provider_start(provider: Provider, next: str | None = Query(None, max_length=300)) -> RedirectResponse:
    flow = FLOWS[provider]
    try:
        url, state = await flow.start(next)
    except DomainError as exc:
        return _refused(provider, exc)
    response = RedirectResponse(url, status_code=status.HTTP_303_SEE_OTHER)
    _flow_cookie(response, flow.STATE_COOKIE, state, oauth_flow.PENDING_TTL_S)
    return response


@router.post("/lichess/link", response_model=None)
async def lichess_link(payload: LinkIn, response: Response, next: str | None = Query(None, max_length=300),
                       user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)) -> JsonObject:
    """
    Link Lichess to the signed-in player: the address of Lichess's consent page (the client goes there) and this
    browser's state cookie. A session alone does not add a way in (review of task 55.2): a stolen access token would
    link the thief's Lichess, which "sign out everywhere" does not remove - so the owner proves it as for binding an
    address (check_account_owner: the password, or the guardian code). The callback links only while the player's
    token_version is unchanged.
    """
    await check_account_owner(db, user, payload.password, payload.guardian_code)
    try:
        url, state = await lichess_oauth.start(next or "/settings", linking=user)
    except DomainError as exc:
        raise _http(exc) from exc
    _flow_cookie(response, lichess_oauth.STATE_COOKIE, state, oauth_flow.PENDING_TTL_S)
    return {"url": url}


@router.get("/{provider}/callback", response_model=None)
async def provider_callback(provider: Provider, request: Request, code: str | None = Query(None, max_length=2000),
                            state: str = Query("", max_length=200), error: str | None = Query(None, max_length=100),
                            db: AsyncSession = Depends(get_db)) -> RedirectResponse:
    """The provider's redirect back: sign in, send the new player to the sign-up form, link, or report the refusal."""
    flow = FLOWS[provider]
    cookie_state = request.cookies.get(flow.STATE_COOKIE)
    try:
        if error or not code:
            # The player pressed "Cancel" on the provider's page, or the provider refused.
            raise oauth_flow.refusal("oauth_cancelled", provider)
        outcome = await flow.callback(db, code=code, state=state, cookie_state=cookie_state)
        if outcome.user is not None and two_factor.is_on(outcome.user):
            # The provider would skip the second step (task 35.13): such an account signs in by password and code.
            raise DomainError("two_factor_use_password")
    except DomainError as exc:
        logger.info("oauth_sign_in provider=%s outcome=failed:%s", provider, exc.code)
        response = _refused(provider, exc)
    else:
        # The owner's funnel and the logs (mini-spec 55.1): the outcome only, no name and no token.
        logger.info("oauth_sign_in provider=%s outcome=%s", provider,
                    "linked" if outcome.linked else "signed_in" if outcome.user is not None else "signup")
        if outcome.linked:
            response = RedirectResponse(oauth_flow.site_url(outcome.next_path, oauth_linked=provider),
                                        status_code=status.HTTP_303_SEE_OTHER)
        elif outcome.user is not None:
            response = RedirectResponse(oauth_flow.site_url(outcome.next_path), status_code=status.HTTP_303_SEE_OTHER)
            await _signed_in(response, outcome.user, request)
        else:
            response = RedirectResponse(
                oauth_flow.site_url("/", oauth_signup=outcome.signup_token or "", oauth_provider=provider),
                status_code=status.HTTP_303_SEE_OTHER)
            _flow_cookie(response, flow.SIGNUP_COOKIE, outcome.signup_token or "", oauth_flow.SIGNUP_TTL_S)
    response.delete_cookie(flow.STATE_COOKIE, path=oauth_flow.COOKIE_PATH)
    return response


@router.get("/{provider}/signup/{token}", response_model=None)
async def provider_signup_info(provider: Provider, token: str) -> JsonObject:
    try:
        return await oauth_flow.signup_info(provider, token)
    except DomainError as exc:
        raise _http(exc) from exc


@router.post("/{provider}/signup", response_model=None)
async def provider_signup(provider: Provider, payload: SignupIn, request: Request, response: Response,
                          db: AsyncSession = Depends(get_db)) -> JsonObject:
    """
    Complete a provider sign-up: the same checks as a password registration (the registration limit per address, consent,
    age, invite code, name), no usable password; Google's verified e-mail kept (not for a player under 16, task 39.2),
    Lichess gives none. Signs in like /auth/login.
    """
    await enforce_rate_limit(
        "register", f"ip:{limit_address(request)}",
        settings.RATE_LIMIT_REGISTER_PER_IP, settings.RATE_LIMIT_REGISTER_WINDOW_S,
        "too_many_registrations",
    )
    flow = FLOWS[provider]
    cookie = request.cookies.get(flow.SIGNUP_COOKIE) or ""
    if not constant_time.same(cookie, payload.token):
        raise oauth_flow.refusal("oauth_failed", provider).to_http(status.HTTP_403_FORBIDDEN)
    try:
        info = await oauth_flow.signup_info(provider, payload.token)
    except DomainError as exc:
        raise _http(exc) from exc
    # The account is built before the token is used up: a taken name or a missing consent lets the player try again.
    unusable = await hash_password(oauth_flow.unusable_password())  # before any DB work
    # A child's Google address is the child's, not the guardian's: it is not recorded (task 39.2) - the guardian binds
    # their own address with the guardian code, and the club consent letters go there.
    email = None if payload.under_16 else await google_oauth.free_email(db, info["email"] or "")
    try:
        user = await registration.create_account(db, payload, unusable, email)
    except ApiError as exc:
        # The address met at the write is this provider account's own player, signed up from another tab (39.121).
        if exc.code == "email_taken" and await oauth_flow.already_registered(db, provider, payload.token):
            raise _http(oauth_flow.refusal("oauth_already_registered", provider)) from exc
        raise
    try:
        signup = await oauth_flow.take_signup(provider, payload.token)
    except DomainError as exc:
        await db.rollback()
        raise _http(exc) from exc
    try:
        await oauth_flow.link(db, user, provider, str(signup["sub"]))
    except DomainError as exc:
        raise _http(exc) from exc
    if provider == "lichess":
        await lichess_oauth.start_import(db, user, str(signup.get("lichess_name") or signup["sub"]))
    user = await registration.finish(db, user)
    # Ban evasion to a moderator, like a password registration (task 39.119: this channel used to skip it).
    await review_new_account(db, user, request)
    await _signed_in(response, user, request)
    response.delete_cookie(flow.SIGNUP_COOKIE, path=oauth_flow.COOKIE_PATH)
    return {"access_token": create_user_token(user), "token_type": "bearer", "next": signup["next"]}


@router.get("/identities", response_model=None)
async def identities(user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)) -> JsonObject:
    return {"identities": await oauth_flow.identities(db, user), "google": google_oauth.enabled(),
            "lichess": lichess_oauth.enabled()}


@router.delete("/identities/{provider}", status_code=status.HTTP_204_NO_CONTENT)
async def unlink_provider(provider: Provider, user: User = Depends(get_current_user),
                          db: AsyncSession = Depends(get_db)) -> None:
    try:
        await oauth_flow.unlink(db, user, provider)
    except DomainError as exc:
        raise _http(exc) from exc
