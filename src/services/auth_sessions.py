# --- FILE: src/services/auth_sessions.py ---
"""
Login sessions (task 17.5): a short access token in client memory + a long refresh token in an httpOnly cookie.

Previously the JWT lived a day in localStorage — any script injected into the page (XSS) could steal it. Now:
* the access token (JWT, ACCESS_TOKEN_EXPIRE_MINUTES) is kept by the client only in memory and sent in Authorization, as
  before;
* the refresh token is a random string in a cookie HttpOnly + SameSite=Strict, path /api/v1/auth: page script cannot
  see it, and it is not sent to other sites or to the rest of the API requests. Redis holds only its hash: refresh:<sha256> →
  a JSON record {u: user_id, v: token_version, s: session id}, lifetime REFRESH_TOKEN_EXPIRE_DAYS.
* Revocation: logout deletes the record; "log out everywhere", password change, turning two-step sign-in on (task 39.4)
  and account deletion increase token_version (revoke_everywhere) —
  all
  refresh tokens with the old version stop working. The version from the record is compared with users.token_version by the
  refresh
  route (src/api/auth.py); this module only stores and reads the record.

Rotation (task 36.12): every refresh gives a new token; the replaced one is still accepted for GRACE_S without a new
cookie, so a second tab refreshing at the same moment is not logged out (tabs share the cookie). A replaced token used
after its grace means someone copied the cookie: that device's session is closed. The player sees the signed-in devices
(browser and system names only, never the User-Agent itself) and can sign any of them out (devices, revoke_session).
"""

import hashlib
import json
import logging
import secrets
import time
from collections.abc import Mapping

from fastapi import Response
from sqlalchemy.ext.asyncio import AsyncSession

from src.core.config import settings
from src.core.types import JsonObject
from src.db import redis as redis_module
from src.models.user import User

logger = logging.getLogger(__name__)

# Name of the cookie with the refresh token and the start of the Redis key under which the session record is stored.
REFRESH_COOKIE = "regence_refresh"
REFRESH_PREFIX = "refresh:"


def _key(token: str) -> str:
    """Redis key for a token: the key holds the sha256 of the token, so the token cannot be recovered from Redis contents."""
    return REFRESH_PREFIX + hashlib.sha256(token.encode()).hexdigest()


def _ttl_s() -> int:
    return settings.REFRESH_TOKEN_EXPIRE_DAYS * 86400


def cookie_secure() -> bool:
    """Secure by default in production; browsers accept such cookies on http://localhost too."""
    return settings.is_production if settings.COOKIE_SECURE is None else settings.COOKIE_SECURE


def read_refresh_cookie(cookies: Mapping[str, str]) -> str | None:
    """Refresh token from the request cookie. The former name (michess_refresh) is not read: the site was never deployed."""
    return cookies.get(REFRESH_COOKIE)


def set_refresh_cookie(response: Response, token: str) -> None:
    response.set_cookie(
        REFRESH_COOKIE, token, max_age=_ttl_s(), httponly=True, secure=cookie_secure(), samesite="strict",
        path=f"{settings.API_V1_STR}/auth",
    )


def clear_refresh_cookie(response: Response, name: str = REFRESH_COOKIE) -> None:
    """Erases the refresh cookie (by default — under the current name)."""
    response.delete_cookie(
        name, httponly=True, secure=cookie_secure(), samesite="strict", path=f"{settings.API_V1_STR}/auth",
    )


# Rotation (task 36.12, owner paper 09 E1). Every refresh replaces the token; the old one keeps working for GRACE_S
# without a new cookie (another tab that refreshed at the same moment), and is remembered for OLD_TOKEN_MEMORY_S: a
# replaced token used after its grace means the cookie was copied - the whole session of that device is closed.
GRACE_S = 60
OLD_TOKEN_MEMORY_S = 24 * 60 * 60
# The player's devices: a Redis hash sessions:<user_id>, field = session id, value = JSON {k: the key of the session's
# current token, b: browser code, o: system code, c: created, l: last used (Unix seconds)}.
SESSIONS_PREFIX = "sessions:"
# Coarse device codes from the User-Agent (first match wins; the client names them). The User-Agent itself is not kept.
BROWSERS = (("edg/", "edge"), ("opr/", "opera"), ("firefox/", "firefox"), ("chrome/", "chrome"), ("safari/", "safari"))
SYSTEMS = (("android", "android"), ("iphone", "ios"), ("ipad", "ios"), ("windows", "windows"), ("mac os", "macos"),
           ("linux", "linux"))
UNKNOWN = "other"


def device_of(user_agent: str | None) -> tuple[str, str]:
    """(browser code, system code) of a User-Agent; "other" where nothing matches."""
    agent = (user_agent or "").lower()
    browser = next((code for marker, code in BROWSERS if marker in agent), UNKNOWN)
    system = next((code for marker, code in SYSTEMS if marker in agent), UNKNOWN)
    return browser, system


def _sessions_key(user_id: int) -> str:
    return f"{SESSIONS_PREFIX}{user_id}"


def _record(user_id: int, version: int, sid: str, grace_until: int | None = None) -> str:
    """A token record: the player, the token version, the session; a replaced token also carries its grace deadline."""
    record: JsonObject = {"u": user_id, "v": version, "s": sid}
    if grace_until is not None:
        record["g"] = grace_until
    return json.dumps(record)


def _parse(value: object) -> JsonObject | None:
    """A token record, also the old "<user_id>:<version>" form (sessions issued before rotation, no session id)."""
    if value is None:
        return None
    text = str(value)
    if text.startswith("{"):
        try:
            record = json.loads(text)
        except ValueError:
            return None
        return record if isinstance(record, dict) and isinstance(record.get("u"), int) else None
    user_id, _, version = text.partition(":")
    if not user_id.isdigit() or not version.lstrip("-").isdigit():
        return None
    return {"u": int(user_id), "v": int(version), "s": None}


async def _remember_device(user_id: int, sid: str, token_key: str, user_agent: str | None, now: int,
                           created: int | None = None) -> None:
    redis = redis_module.redis_client
    browser, system = device_of(user_agent)
    entry = {"k": token_key, "b": browser, "o": system, "c": created or now, "l": now}
    await redis.hset(_sessions_key(user_id), mapping={sid: json.dumps(entry)})
    await redis.expire(_sessions_key(user_id), _ttl_s())


async def issue(user_id: int, token_version: int, user_agent: str | None = None) -> str:
    """
    New login session: a random refresh token, its record in Redis for REFRESH_TOKEN_EXPIRE_DAYS days and the device in
    the player's list (browser and system codes only).
    """
    token = secrets.token_urlsafe(32)
    sid = secrets.token_hex(8)
    await redis_module.redis_client.set(_key(token), _record(user_id, token_version, sid), ex=_ttl_s())
    await _remember_device(user_id, sid, _key(token), user_agent, int(time.time()))
    return token


async def lookup(token: str | None) -> tuple[int, int] | None:
    """(user_id, token_version) of a token that is current or within its grace; None otherwise. Changes nothing."""
    if not token:
        return None
    try:
        record = _parse(await redis_module.redis_client.get(_key(token)))
    except Exception as exc:
        logger.warning("Refresh session lookup failed: %s", exc)
        return None
    if record is None or ("g" in record and record["g"] < time.time()):
        return None
    return record["u"], record["v"]


async def rotate(token: str | None, user_agent: str | None = None) -> tuple[int, int, str | None] | None:
    """
    A refresh: (user_id, token_version, the new token) - or None for the new token when this one was replaced moments ago
    (within GRACE_S: the cookie already holds the new one). None - no session; a replaced token used after its grace
    closes the device's session (theft). An unavailable Redis is None too: the player logs in again.
    """
    if not token:
        return None
    redis = redis_module.redis_client
    now = int(time.time())
    try:
        record = _parse(await redis.get(_key(token)))
        if record is None:
            return None
        if "g" in record:
            return await _replaced(record, now)
        sid = record.get("s") or secrets.token_hex(8)
        # The swap is atomic (SET ... GET): of two tabs refreshing at once only one replaces the token.
        before = _parse(await redis.set(_key(token), _record(record["u"], record["v"], sid, now + GRACE_S),
                                        ex=OLD_TOKEN_MEMORY_S, get=True))
        if before is None or "g" in before:
            return await _replaced(before or record | {"g": now + GRACE_S}, now)
        fresh = secrets.token_urlsafe(32)
        await redis.set(_key(fresh), _record(record["u"], record["v"], sid), ex=_ttl_s())
        entry = await _device_entry(record["u"], sid)
        await _remember_device(record["u"], sid, _key(fresh), user_agent, now, entry.get("c") if entry else None)
        return record["u"], record["v"], fresh
    except Exception as exc:
        logger.warning("Refresh session rotation failed: %s", exc)
        return None


async def _replaced(record: JsonObject, now: int) -> tuple[int, int, str | None] | None:
    """A replaced token: valid without a new cookie within its grace; after it - theft, the device's session closes."""
    if record["g"] >= now:
        return record["u"], record["v"], None
    logger.warning("A replaced refresh token was used again: the session of user %s is closed", record["u"])
    if record.get("s"):
        await revoke_session(record["u"], record["s"])
    return None


async def _device_entry(user_id: int, sid: str) -> JsonObject | None:
    raw = (await redis_module.redis_client.hgetall(_sessions_key(user_id))).get(sid)
    try:
        return json.loads(raw) if raw else None
    except ValueError:
        return None


async def revoke(token: str | None) -> None:
    """Logout on this device: deletes the token's record and the device from the list. A Redis failure is only logged."""
    if not token:
        return
    try:
        record = _parse(await redis_module.redis_client.get(_key(token)))
        await redis_module.redis_client.delete(_key(token))
        if record and record.get("s"):
            await revoke_session(record["u"], record["s"])
    except Exception as exc:
        logger.warning("Refresh session revoke failed: %s", exc)


async def revoke_session(user_id: int, sid: str) -> bool:
    """Sign a device out: its current token stops working and it leaves the list; False when there is no such session."""
    entry = await _device_entry(user_id, sid)
    if entry is None:
        return False
    await redis_module.redis_client.delete(entry["k"])
    await redis_module.redis_client.hdel(_sessions_key(user_id), sid)
    return True


async def forget_all(user_id: int) -> None:
    """Empty the device list ("log out everywhere", a password change: the token version already revokes the tokens)."""
    await redis_module.redis_client.delete(_sessions_key(user_id))


async def revoke_everywhere(db: AsyncSession, user: User) -> None:
    """
    Revoke every token of the player: token_version goes up (access and refresh tokens of the old version stop
    working), their open WebSockets are closed and the device list is emptied. Used by "log out everywhere", a password
    change and turning two-step sign-in on (task 39.4); the caller gives the current client a new session if it should
    stay signed in.
    """
    from src.services.connection_manager import manager

    user.token_version = (user.token_version or 0) + 1
    await db.commit()
    await manager.revoke_sessions(user.id)
    await forget_all(user.id)


async def devices(user_id: int, current_token: str | None) -> list[JsonObject]:
    """
    The player's signed-in devices, the latest used first: id, browser and system codes, when signed in and last used,
    and whether it is this one. A device whose token has expired is dropped from the list on the way.
    """
    redis = redis_module.redis_client
    current = _parse(await redis.get(_key(current_token))) if current_token else None
    out = []
    for sid, raw in (await redis.hgetall(_sessions_key(user_id))).items():
        try:
            entry = json.loads(raw)
        except ValueError:
            entry = None
        if not entry or await redis.get(entry["k"]) is None:
            await redis.hdel(_sessions_key(user_id), sid)
            continue
        out.append({"id": sid, "browser": entry["b"], "system": entry["o"], "signed_in_at": entry["c"],
                    "last_used_at": entry["l"], "current": bool(current and current.get("s") == sid)})
    return sorted(out, key=lambda device: device["last_used_at"], reverse=True)
