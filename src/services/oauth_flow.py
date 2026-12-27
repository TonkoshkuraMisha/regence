"""
What the sign-ins with other providers share (Google - src/services/google_oauth.py, task 23.4; Lichess -
src/services/lichess_oauth.py, task 55.2; the rules - docs/RESEARCH.md, "Sign-in with Lichess: mini-spec"):

- the return path after the sign-in (a path of this site only) and the site address the callback redirects to;
- the PKCE challenge of a verifier;
- the one-time Redis entries: the pending sign-in of a state (PENDING_TTL_S) and the sign-up token of a new player
  (SIGNUP_TTL_S), both read and deleted at once (GETDEL), so a repeated callback or a second use finds nothing;
- the player's identities (table oauth_identities, src/models/oauth.py): linking one to a new player, listing them,
  unlinking one while another way in remains (a confirmed address for a reset, or another provider), and forgetting
  them all when the sign-in secrets change (owner decision 22.12.2026, task 39.117).

Refusals carry the provider's display name (`provider`), so the client's text names the provider in both languages.
"""

from __future__ import annotations

import base64
import hashlib
import json
import re
import secrets
from dataclasses import dataclass
from urllib.parse import urlencode

from sqlalchemy import delete, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from src.core.config import settings
from src.core.errors import DomainError
from src.core.types import JsonObject
from src.db import redis as redis_module
from src.models.oauth import OAuthIdentity
from src.models.user import User
from src.services import product_metrics

# The path the flow cookies (state, sign-up token) are sent to: the sign-in routes only.
COOKIE_PATH = "/api/v1/auth/oauth"
# How long a started sign-in and an unfinished sign-up wait.
PENDING_TTL_S = 10 * 60
SIGNUP_TTL_S = 15 * 60
# Where the player may be sent back to after the sign-in: a path of this site only (no "//host", no scheme).
NEXT_PATH = re.compile(r"^/(?!/)[A-Za-z0-9/_\-.~%?=&]*$")
# The providers' names in refusals and logs (brand names: the same in every language).
DISPLAY_NAMES = {"google": "Google", "lichess": "Lichess"}


def refusal(code: str, provider: str) -> DomainError:
    """A refusal of the flow that names the provider (the registry's template takes {provider})."""
    return DomainError(code, provider=DISPLAY_NAMES[provider])


def unusable_password() -> str:
    """A random secret hashed as the password of a provider-made account: nobody knows it, so it never signs in."""
    return secrets.token_urlsafe(32)


def safe_next(path: str | None) -> str:
    """The return path if it is a path of this site, otherwise the home page (no open redirect)."""
    return path if path and NEXT_PATH.match(path) else "/"


def site_url(path: str, **query: str) -> str:
    """An address on the site the player is sent to after the callback."""
    base = settings.PUBLIC_BASE_URL.rstrip("/") + path
    return f"{base}{'&' if '?' in path else '?'}{urlencode(query)}" if query else base


def challenge(verifier: str) -> str:
    """The PKCE S256 challenge of a verifier."""
    return base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()


def new_verifier() -> str:
    return secrets.token_urlsafe(48)


@dataclass
class Outcome:
    """What a callback ends with: a player to sign in, a sign-up token, or a link made; and where to return."""
    next_path: str
    user: User | None = None
    signup_token: str | None = None
    linked: bool = False


async def take_once(key: str) -> JsonObject | None:
    """Read and delete a one-time Redis entry."""
    raw = await redis_module.redis_client.getdel(key)
    return json.loads(raw) if raw else None


def _pending_key(provider: str, state: str) -> str:
    return f"oauth:{provider}:pending:{state}"


def _signup_key(provider: str, token: str) -> str:
    return f"oauth:{provider}:signup:{token}"


async def save_pending(provider: str, state: str, data: JsonObject) -> None:
    await redis_module.redis_client.set(_pending_key(provider, state), json.dumps(data), ex=PENDING_TTL_S)


async def take_pending(provider: str, state: str) -> JsonObject | None:
    return await take_once(_pending_key(provider, state))


async def save_signup(provider: str, data: JsonObject) -> str:
    """Keep a new player's provider identity under a one-time sign-up token; the token."""
    token = secrets.token_urlsafe(32)
    await redis_module.redis_client.set(_signup_key(provider, token), json.dumps(data), ex=SIGNUP_TTL_S)
    return token


async def signup_info(provider: str, token: str) -> JsonObject:
    """What the sign-up form shows: the suggested name and the provider's e-mail (the token stays valid)."""
    raw = await redis_module.redis_client.get(_signup_key(provider, token))
    if not raw:
        raise DomainError("oauth_expired")
    data = json.loads(raw)
    return {"username": data["username"], "email": data["email"] or None}


async def already_registered(db: AsyncSession, provider: str, token: str) -> bool:
    """
    Whether the provider account of a pending sign-up already has its player (review of task 39.121): two tabs of one
    account signing up at once - the second must still hear "sign in with the provider". The token stays valid.
    """
    raw = await redis_module.redis_client.get(_signup_key(provider, token))
    if not raw:
        return False
    subject = json.loads(raw)["sub"]
    return await db.scalar(select(OAuthIdentity.id).where(
        OAuthIdentity.provider == provider, OAuthIdentity.subject == subject)) is not None


async def take_signup(provider: str, token: str) -> JsonObject:
    """The sign-up of the token, used once (the caller creates the account with it)."""
    data = await take_once(_signup_key(provider, token))
    if data is None:
        raise DomainError("oauth_expired")
    return data


async def find_player(db: AsyncSession, provider: str, subject: str) -> User | None:
    """The player a provider account is linked to, if any."""
    identity = await db.scalar(select(OAuthIdentity).where(OAuthIdentity.provider == provider,
                                                           OAuthIdentity.subject == subject))
    return await db.get(User, identity.user_id) if identity else None


async def link(db: AsyncSession, user: User, provider: str, subject: str) -> None:
    """
    Attach the provider identity of a completed sign-up to the new player (the caller commits). Written at once: another
    sign-up of the same provider account (a second tab past the callback before either finished, task 39.121) meets the
    one-account-one-player key here - it waits for the first to commit - and is refused oauth_already_registered
    instead of username_taken at the commit. The new player is already written, so the key met can only be the
    provider account's.
    """
    db.add(OAuthIdentity(provider=provider, subject=subject, user_id=user.id))
    try:
        await db.flush()
    except IntegrityError:
        await db.rollback()
        raise refusal("oauth_already_registered", provider) from None
    # How this player arrived, for the owner's funnel by sign-up method (task 55.4); saved with the account.
    await product_metrics.record_event(db, user.id, product_metrics.SIGN_UP_KINDS[provider])


async def forget_identities(db: AsyncSession, user_id: int) -> None:
    """
    Unlink every provider from the player when the sign-in secrets change (cold audit 22.12, task 39.117; owner decision
    22.12.2026): the password (a change, a reset) or the confirmed address (replaced, unlinked). A provider account an
    intruder linked while they held the account - by its address (Google) or from the settings (Lichess) - stops
    signing in; the owner links theirs again. The caller holds the player's row and commits, so a link racing this one
    either is removed here or sees the change.
    """
    await db.execute(delete(OAuthIdentity).where(OAuthIdentity.user_id == user_id))


async def identities(db: AsyncSession, user: User) -> list[JsonObject]:
    """The player's sign-in identities (settings and the account export): the provider and since when."""
    rows = (await db.execute(select(OAuthIdentity).where(OAuthIdentity.user_id == user.id)
                             .order_by(OAuthIdentity.id))).scalars().all()
    return [{"provider": row.provider, "created_at": row.created_at.isoformat() if row.created_at else None}
            for row in rows]


async def unlink(db: AsyncSession, user: User, provider: str) -> None:
    """
    Remove one provider's identity; refused (oauth_last_method) when it would leave no way in: no confirmed e-mail to
    reset a password to and no other provider. A provider-made account knows no password, so without these it could
    never sign in again. Checked and written under the player's row, so parallel unlinks cannot both pass.
    """
    # Under the player's row (review of task 55.2): two unlinks at once - Google and Lichess on an account without an
    # address - would each see the other provider and both delete; the second now waits and counts again.
    locked = await db.scalar(select(User).where(User.id == user.id).with_for_update(key_share=True)
                             .execution_options(populate_existing=True))
    others = await db.scalar(select(func.count()).select_from(OAuthIdentity).where(
        OAuthIdentity.user_id == user.id, OAuthIdentity.provider != provider))
    if locked is None or (not locked.email and not others):
        await db.rollback()
        raise refusal("oauth_last_method", provider)
    await db.execute(delete(OAuthIdentity).where(OAuthIdentity.user_id == user.id, OAuthIdentity.provider == provider))
    await db.commit()
