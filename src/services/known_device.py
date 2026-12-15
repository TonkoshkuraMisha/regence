"""
The known device of the sign-in (owner decision of 13.12.2026, task 43.15 P2-22).

Failed sign-in attempts are limited per account (src/api/rate_limit.py, account_attempt_guard), so a stranger who knows a
player's name could lock that player's sign-in by typing wrong passwords for it. A browser that has signed in to the
account successfully gets a known-device cookie: a JWT signed with SECRET_KEY naming the account (its username key) and a
random device id, valid KNOWN_DEVICE_DAYS. Its attempts are counted under the account AND that device id - a counter of
its own with the same limit - so the stranger's guesses no longer lock the owner out on their own device. Every browser
without a valid cookie for this account still shares the one per-account counter, so guessing a password is limited
exactly as before; a device id is only ever issued after the password (and the second step) was proven, or after a
new password was set through the e-mail reset link (task 39.88) - whoever holds the mailbox could reset it anyway.

What counts as no cookie: a missing, tampered or expired one, one of another account, any other JWT (an access token),
and one issued before the account's token_version last changed (TD-32): a password change or "sign out everywhere"
(auth_sessions.revoke_everywhere) also ends every device's own counter, so a former intruder who once signed in shares
the account's counter again. A cookie from before the claim existed carries version 0, the version of every account
whose sessions were never revoked.
The cookie is HttpOnly, SameSite=Strict and sent only to the /auth routes (cookie_path; only the sign-in reads it),
Secure like the refresh cookie (auth_sessions.cookie_secure). Time is an input (now) so the lifetime is tested past its
end. No server state: nothing to clean up, and a renamed account simply stops matching its old cookies.
"""

import secrets
from datetime import UTC, datetime, timedelta

import jwt
from fastapi import Response

from src.core.config import settings
from src.services.auth_sessions import cookie_secure

KNOWN_DEVICE_COOKIE = "regence_known_device"
# How long a browser stays known after its last successful sign-in (each sign-in issues a fresh cookie).
KNOWN_DEVICE_DAYS = 180
# The JWT's typ claim: an access token (or any other token signed with the same key) is never taken for a device token.
_TYPE = "known_device"


def cookie_path() -> str:
    """The cookie is sent to every /auth route (sign-in, refresh, sign-out...); only the sign-in reads it."""
    return f"{settings.API_V1_STR}/auth"


def issue(account_key: str, now: datetime | None = None, *, token_version: int = 0) -> str:
    """A device token for the account (its username key) at its token_version, valid KNOWN_DEVICE_DAYS from now."""
    moment = now or datetime.now(UTC)
    claims = {"typ": _TYPE, "acct": account_key, "ver": token_version, "did": secrets.token_hex(16),
              "exp": int((moment + timedelta(days=KNOWN_DEVICE_DAYS)).timestamp())}
    return jwt.encode(claims, settings.SECRET_KEY, algorithm=settings.ALGORITHM)


def device_of(token: str | None, account_key: str, now: datetime | None = None, *, token_version: int) -> str | None:
    """The device id of a valid token of this account at its current token_version; None for anything else."""
    if not token:
        return None
    try:
        # The expiry is checked against now below, so a test can move time past it.
        claims = jwt.decode(token, settings.SECRET_KEY, algorithms=[settings.ALGORITHM], options={"verify_exp": False})
    except jwt.InvalidTokenError:
        return None
    expires, device = claims.get("exp"), claims.get("did")
    if claims.get("typ") != _TYPE or claims.get("acct") != account_key or not isinstance(device, str):
        return None
    if claims.get("ver", 0) != token_version:
        return None
    if type(expires) is not int or expires <= (now or datetime.now(UTC)).timestamp():
        return None
    return device


def read_cookie(cookies: dict[str, str]) -> str | None:
    return cookies.get(KNOWN_DEVICE_COOKIE)


def set_cookie(response: Response, account_key: str, token_version: int) -> None:
    """Marks the browser that just signed in to the account (at its current token_version) as known."""
    response.set_cookie(
        KNOWN_DEVICE_COOKIE, issue(account_key, token_version=token_version), max_age=KNOWN_DEVICE_DAYS * 86_400,
        httponly=True, secure=cookie_secure(), samesite="strict", path=cookie_path(),
    )
