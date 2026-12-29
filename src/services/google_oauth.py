"""
Sign-in with Google (task 23.4, owner decision 28.11.2026; the plan - part A.6 of
docs/owner-decisions/README.md (section 1.13, Google sign-in)). OpenID Connect authorization code flow with PKCE.

Flow.
1. start: a random state, nonce and PKCE verifier are kept in Redis for PENDING_TTL_S under the state; the state is
   also put in a short HttpOnly cookie (SameSite=Lax, so it comes back with Google's redirect) - a callback whose state
   is not this browser's is refused. The browser goes to Google's consent page (scopes openid, email, profile).
2. callback: the code is exchanged for tokens at Google's token endpoint (with the client secret and the verifier) and
   the ID token is verified: the signature by Google's published keys (JWKS), the audience (our client id), the issuer,
   the expiry and the nonce of step 1.
3. Who the player is (resolve):
   * a known identity (oauth_identities: provider + sub) - that player signs in;
   * else, when Google says the e-mail is verified and a player has the same confirmed e-mail (users.email is written
     only after confirmation, src/services/email_links.py) - the identity is linked to that player, who signs in; a
     player already linked to another Google account is refused oauth_other_account, never re-pointed (task 39.226);
   * else a new account: the sub, the e-mail and a suggested name wait in Redis under a one-time sign-up token
     (SIGNUP_TTL_S), also put in a cookie of the browser; the client asks the player for the name, the consent to the
     terms and the age (the same rules as a password registration - src/services/registration.py) and completes the
     sign-up (POST /auth/oauth/google/signup, only from the same browser). The new account
     has no usable password and keeps Google's verified e-mail, so a password can be set later by the reset link -
     except a player under 16: a child's Google address is not the guardian's and is not kept (task 39.2).
   A closed account (waiting for deletion or deleted) does not sign in this way.

Unlinking (unlink) is allowed only when the player can still sign in: they have a confirmed e-mail (for a password reset)
or another provider (Lichess). A change of the sign-in secrets - the password (a change, a reset) or the confirmed
address (replaced, unlinked) - unlinks Google and every other provider (forget_identities; task 39.117, owner decision
22.12.2026), and a link by the address is made under the
player's row, so it cannot outlive such a change racing it. While the account's address is Google's, signing in with
Google links again - the owner's way back, and an intruder's while their address is on the account: taking the address
back is what closes it for good (the replaced address unlinks, and Google's address matches nobody then).

Settings: GOOGLE_OAUTH_CLIENT_ID, GOOGLE_OAUTH_CLIENT_SECRET (both empty - the sign-in is off and the button is hidden),
GOOGLE_OAUTH_REDIRECT_URI (empty - PUBLIC_BASE_URL + CALLBACK_PATH), PUBLIC_BASE_URL (where the player returns). Table
oauth_identities (src/models/oauth.py); routes src/api/oauth.py; the parts shared with the Lichess sign-in (state and
sign-up entries, linking, listing, unlinking) - src/services/oauth_flow.py.
"""

from __future__ import annotations

import logging
import re
import secrets
from functools import lru_cache
from typing import Any
from urllib.parse import urlencode

import httpx
import jwt
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from src.core import constant_time
from src.core.config import settings
from src.core.errors import DomainError
from src.core.executors import run_network
from src.core.types import JsonObject
from src.models.oauth import OAuthIdentity
from src.models.user import User
from src.schemas.user import USERNAME_MAX_LENGTH, USERNAME_MIN_LENGTH
from src.services import account_state, oauth_flow
from src.services.oauth_flow import (
    COOKIE_PATH,
    NEXT_PATH,
    PENDING_TTL_S,
    SIGNUP_TTL_S,
    Outcome,
    safe_next,
    site_url,
    unusable_password,
)

logger = logging.getLogger(__name__)

PROVIDER = "google"
AUTHORIZE_URL = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"
JWKS_URL = "https://www.googleapis.com/oauth2/v3/certs"
ISSUERS = ("https://accounts.google.com", "accounts.google.com")
SCOPES = "openid email profile"
CALLBACK_PATH = "/api/v1/auth/oauth/google/callback"
# The state cookie of step 1 (the shared parts of the flow - src/services/oauth_flow.py).
STATE_COOKIE = "regence_oauth_state"
# The sign-up token is bound to the browser the same way: a link with someone else's token (whose Google account would
# own the new player) cannot be completed in another browser.
SIGNUP_COOKIE = "regence_oauth_signup"
# How long the token endpoint may answer.
HTTP_TIMEOUT_S = 10.0
_SIGNUP = "oauth:google:signup:"
__all__ = ["COOKIE_PATH", "NEXT_PATH", "PENDING_TTL_S", "SIGNUP_TTL_S", "Outcome", "safe_next", "site_url",
           "unusable_password"]


def _refusal(code: str) -> DomainError:
    return oauth_flow.refusal(code, PROVIDER)


def enabled() -> bool:
    """Whether the Google sign-in is set up on this installation."""
    return bool(settings.GOOGLE_OAUTH_CLIENT_ID and settings.GOOGLE_OAUTH_CLIENT_SECRET)


def redirect_uri() -> str:
    return settings.GOOGLE_OAUTH_REDIRECT_URI or settings.PUBLIC_BASE_URL.rstrip("/") + CALLBACK_PATH


async def start(next_path: str | None) -> tuple[str, str]:
    """Step 1: (Google's consent address, the state for the cookie)."""
    if not enabled():
        raise _refusal("oauth_off")
    state, nonce, verifier = secrets.token_urlsafe(32), secrets.token_urlsafe(32), oauth_flow.new_verifier()
    await oauth_flow.save_pending(PROVIDER, state, {"nonce": nonce, "verifier": verifier, "next": safe_next(next_path)})
    query = {"client_id": settings.GOOGLE_OAUTH_CLIENT_ID, "redirect_uri": redirect_uri(), "response_type": "code",
             "scope": SCOPES, "state": state, "nonce": nonce, "code_challenge": oauth_flow.challenge(verifier),
             "code_challenge_method": "S256", "prompt": "select_account"}
    return f"{AUTHORIZE_URL}?{urlencode(query)}", state


async def _exchange(code: str, verifier: str) -> JsonObject:
    """
    The token endpoint's answer for the authorization code. Google unreachable, slow or answering with no JSON object is
    oauth_failed like a refusal (task 39.88): the callback turns DomainError into the player's return to the site, and
    anything else was a bare 500.
    """
    try:
        async with httpx.AsyncClient(timeout=HTTP_TIMEOUT_S) as client:
            response = await client.post(TOKEN_URL, data={
                "code": code, "client_id": settings.GOOGLE_OAUTH_CLIENT_ID,
                "client_secret": settings.GOOGLE_OAUTH_CLIENT_SECRET, "redirect_uri": redirect_uri(),
                "grant_type": "authorization_code", "code_verifier": verifier})
        if response.status_code != 200:
            # invalid_grant, a wrong client secret, Google down: visible in the logs, not only to the player.
            logger.warning("Google token endpoint answered %s", response.status_code)
            raise _refusal("oauth_failed")
        tokens = response.json()
    except (httpx.HTTPError, ValueError) as exc:
        logger.warning("Google token endpoint failed: %s", type(exc).__name__)
        raise _refusal("oauth_failed") from exc
    if not isinstance(tokens, dict):
        logger.warning("Google token endpoint answered no JSON object")
        raise _refusal("oauth_failed")
    return tokens


@lru_cache(maxsize=1)
def _jwks() -> jwt.PyJWKClient:
    # PyJWKClient keeps the fetched keys and refetches when a token names an unknown key id. Its fetch is a blocking
    # urllib call (task 39.87): verify_id_token therefore runs on the network pool, never on the event loop, and the
    # fetch waits at most HTTP_TIMEOUT_S instead of the library's 30 s.
    return jwt.PyJWKClient(JWKS_URL, cache_keys=True, timeout=HTTP_TIMEOUT_S)


def _signing_key(token: str) -> Any:
    return _jwks().get_signing_key_from_jwt(token).key


def verify_id_token(token: str, nonce: str) -> JsonObject:
    """
    The verified claims of Google's ID token; oauth_failed for a bad signature, audience, issuer, expiry or nonce.
    Blocking (it may fetch Google's keys): async code calls it through run_network (tests/test_no_blocking_hash.py).
    """
    try:
        claims = jwt.decode(token, _signing_key(token), algorithms=["RS256"], audience=settings.GOOGLE_OAUTH_CLIENT_ID,
                            options={"require": ["exp", "iat", "iss", "sub", "aud"]})
    except (jwt.PyJWTError, httpx.HTTPError) as exc:
        raise _refusal("oauth_failed") from exc
    if claims.get("iss") not in ISSUERS or not constant_time.same(str(claims.get("nonce", "")), nonce):
        raise _refusal("oauth_failed")
    return claims


def suggest_username(claims: JsonObject) -> str:
    """A name suggestion from the Google profile (the player changes it): allowed characters only, within the length."""
    raw = str(claims.get("given_name") or claims.get("name") or str(claims.get("email", "")).split("@")[0])
    name = re.sub(r"[^A-Za-z0-9_-]", "", raw.replace(" ", "_"))[:USERNAME_MAX_LENGTH]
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
    id_token = str((await _exchange(code, pending["verifier"])).get("id_token", ""))
    # Off the event loop (task 39.87): the first sign-in, every key refresh and an unknown key id fetch Google's keys
    # synchronously, and on the loop that stalled every live game of the worker for Google's answer time.
    claims = await run_network(verify_id_token, id_token, pending["nonce"])
    return await resolve(db, claims, pending["next"])


async def resolve(db: AsyncSession, claims: JsonObject, next_path: str) -> Outcome:
    """Who the verified Google account is (the rules of the module docstring)."""
    subject = str(claims["sub"])
    identity = await db.scalar(select(OAuthIdentity).where(OAuthIdentity.provider == PROVIDER,
                                                           OAuthIdentity.subject == subject))
    email = str(claims.get("email") or "").strip().lower()
    verified = bool(claims.get("email_verified")) and bool(email)
    user = await db.get(User, identity.user_id) if identity else None
    if user is None and verified:
        user = await db.scalar(select(User).where(User.email == email))
        if user is not None and not account_state.is_closed(user):
            user = await _link_by_address(db, user.id, subject, email)
    if user is not None:
        if account_state.is_closed(user):
            raise DomainError("oauth_account_closed")
        return Outcome(next_path=next_path, user=user)
    token = await oauth_flow.save_signup(PROVIDER, {
        "sub": subject, "email": email if verified else "", "username": suggest_username(claims), "next": next_path,
    })
    return Outcome(next_path=next_path, signup_token=token)


async def _link_by_address(db: AsyncSession, user_id: int, subject: str, email: str) -> User | None:
    """
    Link the Google account to the player whose confirmed address it carries, under the player's row (FOR NO KEY UPDATE,
    task 39.117): a password or address change holding the row either finishes first - and the address, read again
    here, decides - or waits for this link and removes it (forget_identities). None - the address left the player
    meanwhile, so this Google account matches nobody now; a player closed meanwhile is returned unlinked (the caller
    refuses it).
    The player's Google link is read again under the row (task 39.226): a parallel callback for the same Google account
    that linked it first is simply found, and this one signs in too; a player already linked to another Google account
    (a recreated Workspace account with the same address) is refused oauth_other_account - neither signed in nor
    re-pointed. A sign-up that took this Google account for a new player meanwhile meets the subject key: refused
    oauth_identity_taken.
    """
    user = await db.scalar(select(User).where(User.id == user_id, User.email == email)
                           .with_for_update(key_share=True).execution_options(populate_existing=True))
    if user is None:
        await db.rollback()
        return None
    if account_state.is_closed(user):
        await db.commit()
        return user
    linked = await db.scalar(select(OAuthIdentity.subject).where(OAuthIdentity.provider == PROVIDER,
                                                                OAuthIdentity.user_id == user.id))
    if linked == subject:
        await db.commit()
        return user
    if linked is not None:
        await db.rollback()
        raise _refusal("oauth_other_account")
    db.add(OAuthIdentity(provider=PROVIDER, subject=subject, user_id=user.id))
    try:
        await db.commit()
    except IntegrityError:
        await db.rollback()
        raise _refusal("oauth_identity_taken") from None
    return user


async def forget_identities(db: AsyncSession, user_id: int) -> None:
    """Every provider is unlinked when the sign-in secrets change (oauth_flow.forget_identities, task 39.117)."""
    await oauth_flow.forget_identities(db, user_id)


async def signup_info(token: str) -> JsonObject:
    """What the sign-up form shows: the suggested name and Google's e-mail (the token stays valid)."""
    return await oauth_flow.signup_info(PROVIDER, token)


async def already_registered(db: AsyncSession, token: str) -> bool:
    """Whether the Google account of a pending sign-up already has its player (oauth_flow.already_registered)."""
    return await oauth_flow.already_registered(db, PROVIDER, token)


async def take_signup(token: str) -> JsonObject:
    """The sign-up of the token, used once (the caller creates the account with it)."""
    return await oauth_flow.take_signup(PROVIDER, token)


async def link(db: AsyncSession, user: User, signup: JsonObject) -> None:
    """Attach the Google identity of a completed sign-up to the new player (oauth_flow.link; the caller commits)."""
    await oauth_flow.link(db, user, PROVIDER, str(signup["sub"]))


async def free_email(db: AsyncSession, email: str) -> str | None:
    """Google's verified e-mail for the new account, unless another player already has it."""
    if not email:
        return None
    return None if await db.scalar(select(User.id).where(User.email == email)) else email


async def identities(db: AsyncSession, user: User) -> list[JsonObject]:
    """The player's sign-in identities of every provider (settings and the account export)."""
    return await oauth_flow.identities(db, user)


async def unlink(db: AsyncSession, user: User) -> None:
    """Remove the Google identity while another way in remains (oauth_flow.unlink)."""
    await oauth_flow.unlink(db, user, PROVIDER)
