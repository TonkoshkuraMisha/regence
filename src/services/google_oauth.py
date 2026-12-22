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
     only after confirmation, src/services/email_links.py) - the identity is linked to that player, who signs in;
   * else a new account: the sub, the e-mail and a suggested name wait in Redis under a one-time sign-up token
     (SIGNUP_TTL_S), also put in a cookie of the browser; the client asks the player for the name, the consent to the
     terms and the age (the same rules as a password registration - src/services/registration.py) and completes the
     sign-up (POST /auth/oauth/google/signup, only from the same browser). The new account
     has no usable password and keeps Google's verified e-mail, so a password can be set later by the reset link -
     except a player under 16: a child's Google address is not the guardian's and is not kept (task 39.2).
   A closed account (waiting for deletion or deleted) does not sign in this way.

Unlinking (unlink) is allowed only when the player can still sign in: they have a confirmed e-mail (for a password reset).
A change of the sign-in secrets - the password (a change, a reset) or the confirmed address (replaced, unlinked) -
unlinks Google (forget_identities; task 39.117, owner decision 22.12.2026), and a link by the address is made under the
player's row, so it cannot outlive such a change racing it. While the account's address is Google's, signing in with
Google links again - the owner's way back, and an intruder's while their address is on the account: taking the address
back is what closes it for good (the replaced address unlinks, and Google's address matches nobody then).

Settings: GOOGLE_OAUTH_CLIENT_ID, GOOGLE_OAUTH_CLIENT_SECRET (both empty - the sign-in is off and the button is hidden),
GOOGLE_OAUTH_REDIRECT_URI (empty - PUBLIC_BASE_URL + CALLBACK_PATH), PUBLIC_BASE_URL (where the player returns). Table
oauth_identities (src/models/oauth.py); routes src/api/oauth.py.
"""

from __future__ import annotations

import base64
import hashlib
import json
import logging
import re
import secrets
from dataclasses import dataclass
from functools import lru_cache
from typing import Any
from urllib.parse import urlencode

import httpx
import jwt
from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from src.core import constant_time
from src.core.config import settings
from src.core.errors import DomainError
from src.core.executors import run_network
from src.core.types import JsonObject
from src.db import redis as redis_module
from src.models.oauth import OAuthIdentity
from src.models.user import User
from src.schemas.user import USERNAME_MAX_LENGTH, USERNAME_MIN_LENGTH
from src.services import account_state

logger = logging.getLogger(__name__)

PROVIDER = "google"
AUTHORIZE_URL = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"
JWKS_URL = "https://www.googleapis.com/oauth2/v3/certs"
ISSUERS = ("https://accounts.google.com", "accounts.google.com")
SCOPES = "openid email profile"
CALLBACK_PATH = "/api/v1/auth/oauth/google/callback"
# The state cookie of step 1 and how long a started sign-in and an unfinished sign-up wait.
STATE_COOKIE = "regence_oauth_state"
# The sign-up token is bound to the browser the same way: a link with someone else's token (whose Google account would
# own the new player) cannot be completed in another browser.
SIGNUP_COOKIE = "regence_oauth_signup"
COOKIE_PATH = "/api/v1/auth/oauth"
PENDING_TTL_S = 10 * 60
SIGNUP_TTL_S = 15 * 60
# How long the token endpoint may answer.
HTTP_TIMEOUT_S = 10.0
_PENDING = "oauth:google:pending:"
_SIGNUP = "oauth:google:signup:"
# Where the player may be sent back to after the sign-in: a path of this site only (no "//host", no scheme).
NEXT_PATH = re.compile(r"^/(?!/)[A-Za-z0-9/_\-.~%?=&]*$")


def unusable_password() -> str:
    """A random secret hashed as the password of a Google-made account: nobody knows it, so it never signs in."""
    return secrets.token_urlsafe(32)


def enabled() -> bool:
    """Whether the Google sign-in is set up on this installation."""
    return bool(settings.GOOGLE_OAUTH_CLIENT_ID and settings.GOOGLE_OAUTH_CLIENT_SECRET)


def redirect_uri() -> str:
    return settings.GOOGLE_OAUTH_REDIRECT_URI or settings.PUBLIC_BASE_URL.rstrip("/") + CALLBACK_PATH


def safe_next(path: str | None) -> str:
    """The return path if it is a path of this site, otherwise the home page (no open redirect)."""
    return path if path and NEXT_PATH.match(path) else "/"


def site_url(path: str, **query: str) -> str:
    """An address on the site the player is sent to after the callback."""
    base = settings.PUBLIC_BASE_URL.rstrip("/") + path
    return f"{base}{'&' if '?' in path else '?'}{urlencode(query)}" if query else base


def _challenge(verifier: str) -> str:
    return base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()


async def start(next_path: str | None) -> tuple[str, str]:
    """Step 1: (Google's consent address, the state for the cookie)."""
    if not enabled():
        raise DomainError("oauth_off")
    state, nonce, verifier = secrets.token_urlsafe(32), secrets.token_urlsafe(32), secrets.token_urlsafe(48)
    await redis_module.redis_client.set(
        _PENDING + state, json.dumps({"nonce": nonce, "verifier": verifier, "next": safe_next(next_path)}),
        ex=PENDING_TTL_S)
    query = {"client_id": settings.GOOGLE_OAUTH_CLIENT_ID, "redirect_uri": redirect_uri(), "response_type": "code",
             "scope": SCOPES, "state": state, "nonce": nonce, "code_challenge": _challenge(verifier),
             "code_challenge_method": "S256", "prompt": "select_account"}
    return f"{AUTHORIZE_URL}?{urlencode(query)}", state


async def _take(key: str) -> JsonObject | None:
    """Read and delete a one-time Redis entry."""
    raw = await redis_module.redis_client.getdel(key)
    return json.loads(raw) if raw else None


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
            raise DomainError("oauth_failed")
        tokens = response.json()
    except (httpx.HTTPError, ValueError) as exc:
        logger.warning("Google token endpoint failed: %s", type(exc).__name__)
        raise DomainError("oauth_failed") from exc
    if not isinstance(tokens, dict):
        logger.warning("Google token endpoint answered no JSON object")
        raise DomainError("oauth_failed")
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
        raise DomainError("oauth_failed") from exc
    if claims.get("iss") not in ISSUERS or not constant_time.same(str(claims.get("nonce", "")), nonce):
        raise DomainError("oauth_failed")
    return claims


@dataclass
class Outcome:
    """What the callback ends with: a player to sign in, or a sign-up token, and where to return."""
    next_path: str
    user: User | None = None
    signup_token: str | None = None


def suggest_username(claims: JsonObject) -> str:
    """A name suggestion from the Google profile (the player changes it): allowed characters only, within the length."""
    raw = str(claims.get("given_name") or claims.get("name") or str(claims.get("email", "")).split("@")[0])
    name = re.sub(r"[^A-Za-z0-9_-]", "", raw.replace(" ", "_"))[:USERNAME_MAX_LENGTH]
    return name if len(name) >= USERNAME_MIN_LENGTH and any(c.isalpha() for c in name) else ""


async def callback(db: AsyncSession, *, code: str, state: str, cookie_state: str | None) -> Outcome:
    """Steps 2 and 3 of the module docstring."""
    if not enabled():
        raise DomainError("oauth_off")
    if not cookie_state or not constant_time.same(cookie_state, state):
        raise DomainError("oauth_failed")
    pending = await _take(_PENDING + state)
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
    token = secrets.token_urlsafe(32)
    await redis_module.redis_client.set(_SIGNUP + token, json.dumps({
        "sub": subject, "email": email if verified else "", "username": suggest_username(claims), "next": next_path,
    }), ex=SIGNUP_TTL_S)
    return Outcome(next_path=next_path, signup_token=token)


async def _link_by_address(db: AsyncSession, user_id: int, subject: str, email: str) -> User | None:
    """
    Link the Google account to the player whose confirmed address it carries, under the player's row (FOR NO KEY UPDATE,
    task 39.117): a password or address change holding the row either finishes first - and the address, read again
    here, decides - or waits for this link and removes it (forget_identities). None - the address left the player
    meanwhile, so this Google account matches nobody now; a player closed meanwhile is returned unlinked (the caller
    refuses it).
    """
    user = await db.scalar(select(User).where(User.id == user_id, User.email == email)
                           .with_for_update(key_share=True).execution_options(populate_existing=True))
    if user is None:
        await db.rollback()
        return None
    if not account_state.is_closed(user):
        db.add(OAuthIdentity(provider=PROVIDER, subject=subject, user_id=user.id))
    await db.commit()
    return user


async def forget_identities(db: AsyncSession, user_id: int) -> None:
    """
    Unlink Google from the player when the sign-in secrets change (cold audit 22.12, task 39.117; owner decision
    22.12.2026): the password (a change, a reset) or the confirmed address (replaced, unlinked). A Google account an
    intruder linked through their address while they held the account stops signing in; the owner's own links back by
    signing in with Google, through the address the account has then (_link_by_address). The caller holds the player's
    row and commits, so a link racing this one either is removed here or sees the new address.
    """
    await db.execute(delete(OAuthIdentity).where(OAuthIdentity.user_id == user_id, OAuthIdentity.provider == PROVIDER))


async def signup_info(token: str) -> JsonObject:
    """What the sign-up form shows: the suggested name and Google's e-mail (the token stays valid)."""
    raw = await redis_module.redis_client.get(_SIGNUP + token)
    if not raw:
        raise DomainError("oauth_expired")
    data = json.loads(raw)
    return {"username": data["username"], "email": data["email"] or None}


async def already_registered(db: AsyncSession, token: str) -> bool:
    """
    Whether the Google account of a pending sign-up already has its player (review of task 39.121): two tabs of one Google
    account signing up at once carry the same address, so the second meets the first's address - Google's own - at its
    write, before the Google key; its refusal must still say "sign in with Google". The token stays valid.
    """
    raw = await redis_module.redis_client.get(_SIGNUP + token)
    if not raw:
        return False
    subject = json.loads(raw)["sub"]
    return await db.scalar(select(OAuthIdentity.id).where(
        OAuthIdentity.provider == PROVIDER, OAuthIdentity.subject == subject)) is not None


async def take_signup(token: str) -> JsonObject:
    """The sign-up of the token, used once (the caller creates the account with it)."""
    data = await _take(_SIGNUP + token)
    if data is None:
        raise DomainError("oauth_expired")
    return data


async def link(db: AsyncSession, user: User, signup: JsonObject) -> None:
    """
    Attach the Google identity of a completed sign-up to the new player (the caller commits). Written at once: another
    sign-up of the same Google account (a second tab past Google's callback before either finished, task 39.121) meets
    the one-account-one-player key here - it waits for the first to commit - and is refused oauth_already_registered
    (the Google account has its player: sign in with Google) instead of username_taken at the commit. The new player is
    already written (registration.create_account), so the key met here can only be the Google account's.
    """
    db.add(OAuthIdentity(provider=PROVIDER, subject=signup["sub"], user_id=user.id))
    try:
        await db.flush()
    except IntegrityError:
        await db.rollback()
        raise DomainError("oauth_already_registered") from None


async def free_email(db: AsyncSession, email: str) -> str | None:
    """Google's verified e-mail for the new account, unless another player already has it."""
    if not email:
        return None
    return None if await db.scalar(select(User.id).where(User.email == email)) else email


async def identities(db: AsyncSession, user: User) -> list[JsonObject]:
    """The player's sign-in identities (settings and the account export): the provider and since when."""
    rows = (await db.execute(select(OAuthIdentity).where(OAuthIdentity.user_id == user.id)
                             .order_by(OAuthIdentity.id))).scalars().all()
    return [{"provider": row.provider, "created_at": row.created_at.isoformat() if row.created_at else None}
            for row in rows]


async def unlink(db: AsyncSession, user: User) -> None:
    """Remove the Google identity; refused (oauth_last_method) while the player has no confirmed e-mail to reset to."""
    if not user.email:
        raise DomainError("oauth_last_method")
    await db.execute(delete(OAuthIdentity).where(OAuthIdentity.user_id == user.id, OAuthIdentity.provider == PROVIDER))
    await db.commit()
