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
  all refresh tokens with the old version stop working, and the listed devices' tokens are erased with the list
  (forget_all). The refresh route (src/api/auth.py) reads the record's owner (owner_of), compares its version with
  users.token_version and passes that version to rotate, which writes nothing for a record of another version (task
  51.8: the rotation ran first and put a revoked device back in the list for 30 days). The device list also drops a
  device whose token carries an older version.

Absolute lifetime (task 43.15): a sign-in ends REFRESH_SESSION_MAX_DAYS after it began, however often it is refreshed
(the device's first sign-in time "c" in its entry); the next refresh answers "no session".
Rotation (task 36.12): every refresh gives a new token; the replaced one is still accepted for GRACE_S without a new
cookie, so a second tab refreshing at the same moment is not logged out (tabs share the cookie) - while that device is
still signed in: a device signed out within the grace gets nothing for its replaced token (task 39.120). A replaced
token used after its grace means someone copied the cookie: that device's session is closed. The swap is one WATCH/MULTI
transaction (task 42.10: a sign-out racing a refresh can no longer bring the token back), and an unreachable Redis is
SessionStoreUnavailable - the refresh route answers 503 and keeps the cookie (task 42.3), never "no session". The
player sees the signed-in devices (browser and system names only, never the User-Agent itself) and can sign any of them
out (devices, revoke_session - also one WATCH/MULTI transaction, so a refresh racing it cannot keep a token alive).
Bounded keys (task 39.202, external review 27.12): every rotation used to leave the replaced token's key for
OLD_TOKEN_MEMORY_S with no cap, so a script refreshing in a loop filled Redis (maxmemory with noeviction) and stopped
every write of the site. A device now remembers at most REPLACED_TOKENS_KEPT replaced tokens (their keys are listed in
its entry; the one falling off is erased in the rotation's transaction, and signing the device out erases them all), and
it rotates at most ROTATIONS_PER_HOUR times an hour - a refresh past that gets an access token for the current cookie
without a new token, as a second tab does. Theft detection covers the replaced tokens still remembered: a thief
rotating as fast as allowed needs REPLACED_TOKENS_KEPT / ROTATIONS_PER_HOUR hours (24, as long as OLD_TOKEN_MEMORY_S) to
push the victim's cookie out of memory, so a victim back within a day (a laptop closed overnight) still closes the
stolen session (review of 39.202: 12 rotations an hour shrank that window to 4 hours).
"""

import hashlib
import json
import logging
import secrets
import time
from collections.abc import Mapping
from typing import Any

from fastapi import Response
from redis.exceptions import RedisError, WatchError
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm.attributes import set_committed_value

from src.core.config import settings
from src.core.types import JsonObject
from src.db import redis as redis_module
from src.models.user import User
from src.services import email_links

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


# Rotation (task 36.12, owner paper 09 E1). Every refresh replaces the token (at most ROTATIONS_PER_HOUR an hour); the
# old one keeps working for GRACE_S without a new cookie (another tab that refreshed at the same moment), and is
# remembered for OLD_TOKEN_MEMORY_S: a replaced token used after its grace means the cookie was copied - the whole
# session of that device is closed.
GRACE_S = 60
OLD_TOKEN_MEMORY_S = 24 * 60 * 60
# How many times a refresh re-reads its token when another tab or a sign-out changed it mid-swap (task 42.10).
ROTATE_ATTEMPTS = 3
# Task 39.202: the replaced tokens one device remembers (theft detection) - the bound on its refresh keys in Redis.
REPLACED_TOKENS_KEPT = 48
# Task 39.202: most rotations of one device within ROTATION_WINDOW_S. A refresh past it still gets its access token,
# only without a new cookie, so it costs the player nothing; kept low so REPLACED_TOKENS_KEPT covers a day of a thief's
# rotations (see the module docstring). Must not exceed REPLACED_TOKENS_KEPT: the throttle counts the remembered ones.
ROTATIONS_PER_HOUR = 2
ROTATION_WINDOW_S = 3600
# The player's devices: a Redis hash sessions:<user_id>, field = session id, value = JSON {k: the key of the session's
# current token, b: browser code, o: system code, c: created, l: last used (Unix seconds), r: the replaced tokens still
# remembered as [key, rotated at] pairs, oldest first (task 39.202)}.
SESSIONS_PREFIX = "sessions:"
# Most devices one player stays signed in on (task 39.88): every sign-in adds an entry, so a script signing in again and
# again grew the hash and the device list's reads without end. A sign-in past the cap signs the least recently used
# devices out - a volume limit, nobody is refused a sign-in.
SESSION_DEVICES_MAX = 30
# Most surplus devices one sign-in signs out (review of 39.88): a list grown before the cap existed is trimmed over a
# few sign-ins instead of hundreds of WATCH/MULTI rounds inside one sign-in request.
SESSION_EVICTIONS_PER_SIGN_IN = 20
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
    """
    A token record, also the old "<user_id>:<version>" form (sessions issued before rotation, no session id); None when
    it is not one. "u" and "v" must be ints (not bools), and "g", when present, an int too (task 39.212): another type
    would reach a comparison with a number - a 500 - or an equality that never holds.
    """
    if value is None:
        return None
    text = str(value)
    if text.startswith("{"):
        try:
            record = json.loads(text)
        except ValueError:
            return None
        valid = (isinstance(record, dict) and all(type(record.get(field)) is int for field in ("u", "v"))
                 and ("g" not in record or type(record["g"]) is int))
        return record if valid else None
    user_id, _, version = text.partition(":")
    number = version.lstrip("-")
    if not (user_id.isascii() and user_id.isdigit()) or not (number.isascii() and number.isdigit()):
        return None
    return {"u": int(user_id), "v": int(version), "s": None}


def _device_record(token_key: str, user_agent: str | None, now: int, created: int | None = None,
                   replaced: list[list[Any]] | None = None) -> JsonObject:
    """A device's entry in the player's list: its current token key, browser and system codes, first and last use, and
    the replaced tokens it still remembers."""
    browser, system = device_of(user_agent)
    entry: JsonObject = {"k": token_key, "b": browser, "o": system, "c": created or now, "l": now}
    if replaced:
        entry["r"] = replaced
    return entry


def _replaced_of(entry: str | None) -> list[list[Any]]:
    """The [key, rotated at] pairs of a device's remembered replaced tokens; [] when unreadable or absent."""
    try:
        parsed = json.loads(entry) if entry else None
    except ValueError:
        return []
    return _replaced_pairs(parsed)


def _replaced_pairs(entry: object) -> list[list[Any]]:
    """The valid [key, rotated at] pairs of a parsed device entry's "r"; [] when it has none."""
    pairs = entry.get("r", []) if isinstance(entry, dict) else []
    if not isinstance(pairs, list):
        return []
    return [[pair[0], pair[1]] for pair in pairs
            if isinstance(pair, list) and len(pair) == 2 and isinstance(pair[0], str)
            and pair[0].startswith(REFRESH_PREFIX) and isinstance(pair[1], int) and not isinstance(pair[1], bool)]


async def _remember_device(user_id: int, sid: str, token_key: str, user_agent: str | None, now: int,
                           created: int | None = None) -> None:
    redis = redis_module.redis_client
    entry = _device_record(token_key, user_agent, now, created)
    await redis.hset(_sessions_key(user_id), mapping={sid: json.dumps(entry)})
    await redis.expire(_sessions_key(user_id), _ttl_s())
    if await redis.hlen(_sessions_key(user_id)) > SESSION_DEVICES_MAX:
        await _sign_out_least_used(user_id, keep=sid)


def _last_used(raw: str) -> int:
    """When a device entry was last used; an unreadable entry counts as the oldest."""
    try:
        return int(json.loads(raw)["l"])
    except (ValueError, KeyError, TypeError):
        return 0


async def _sign_out_least_used(user_id: int, *, keep: str) -> None:
    """
    Signs out the least recently used devices beyond SESSION_DEVICES_MAX, never the one just signed in. Each goes
    through revoke_session (its token and its entry together, safe against a racing refresh); an entry too broken to
    name its token is only dropped from the list.
    """
    redis = redis_module.redis_client
    entries = await redis.hgetall(_sessions_key(user_id))
    others = sorted((sid for sid in entries if sid != keep), key=lambda sid: _last_used(entries[sid]))
    surplus = min(max(0, len(entries) - SESSION_DEVICES_MAX), SESSION_EVICTIONS_PER_SIGN_IN)
    for sid in others[:surplus]:
        try:
            if not await revoke_session(user_id, sid):
                await redis.hdel(_sessions_key(user_id), sid)
        except SessionStoreUnavailable:
            # A device refreshing all the time is left for the next sign-in's pass; this sign-in is not failed for it.
            logger.warning("Device %s of user %s kept changing; not signed out over the cap", sid, user_id)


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


class SessionStoreUnavailable(Exception):
    """The session store (Redis) could not be reached: the session is neither confirmed nor refused (task 42.3)."""


async def owner_of(token: str | None) -> tuple[int, int] | None:
    """
    (user_id, token_version) written in a token's record, whatever its state (current, within or past its grace); None -
    no such record. Changes nothing: the refresh route reads it to check the version against the database before any
    write (task 51.8). SessionStoreUnavailable - Redis could not be reached.
    """
    if not token:
        return None
    try:
        record = _parse(await redis_module.redis_client.get(_key(token)))
    except (RedisError, OSError) as exc:
        logger.warning("Refresh session store unavailable: %s", exc)
        raise SessionStoreUnavailable from exc
    return (record["u"], record["v"]) if record is not None else None


async def rotate(token: str | None, user_agent: str | None = None, *,
                 version: int) -> tuple[int, int, str | None] | None:
    """
    A refresh: (user_id, token_version, the new token) - or None for the new token when this one was replaced moments ago
    (within GRACE_S while the device is still signed in: the cookie already holds the new one) or the device already
    rotated ROTATIONS_PER_HOUR times this hour (task 39.202: the cookie stays as it is). None - no session (never
    issued, signed out - within the grace too, task 39.120 - or revoked); a replaced token used after its grace closes
    the device's session (theft).
    version - the player's current users.token_version: a record of another version is refused before anything is
    written (task 51.8: the rotation used to run first and wrote a fresh 30-day token and the device's entry back for a
    device just signed out everywhere; the route only then compared versions and answered 401, leaving a phantom device
    in the list).
    SessionStoreUnavailable - Redis could not be reached: nothing is known about the session, so the caller answers 503
    and keeps the cookie (task 42.3: a Redis blip at the moment the access token ran out answered 401 and erased the
    cookie - the player was signed out for good in the middle of a game).
    The swap is one Redis transaction under WATCH (task 42.10): the old token's grace mark, the new token and the
    device's entry are written together or not at all, and a token deleted meanwhile (a sign-out, a revoke) is never
    written back - before, SET ... GET recreated a just-revoked key and handed that device a fresh access token.
    """
    if not token:
        return None
    now = int(time.time())
    try:
        return await _rotate(redis_module.redis_client, token, user_agent, now, version)
    except (RedisError, OSError) as exc:
        logger.warning("Refresh session store unavailable: %s", exc)
        raise SessionStoreUnavailable from exc


async def _rotate(redis: Any, token: str, user_agent: str | None, now: int,
                  version: int) -> tuple[int, int, str | None] | None:
    """The swap of rotate: WATCH the token, read it, then the grace mark, the new token and the device in one MULTI;
    another tab's rotation or a revoke in between makes it read again. A record of another token version ends it with
    None before the MULTI - nothing is written for a revoked sign-in; a device past ROTATIONS_PER_HOUR gets no new token
    and nothing is written either."""
    key = _key(token)
    for _ in range(ROTATE_ATTEMPTS):
        async with redis.pipeline(transaction=True) as pipe:
            await pipe.watch(key)
            record = _parse(await pipe.get(key))
            if record is None or record["v"] != version:
                return None                                   # never issued, signed out or revoked
            if "g" in record:
                return await _replaced(pipe, record, now)     # another tab has just rotated it
            user_id, version = record["u"], record["v"]
            sid = record.get("s") or secrets.token_hex(8)
            known = await pipe.hget(_sessions_key(user_id), sid)
            created = _created_at(known)
            if created is not None and now - created > settings.REFRESH_SESSION_MAX_DAYS * 86400:
                # Past the absolute lifetime (task 43.15): however active, a sign-in ends and the player signs in again
                # - a stolen cookie that keeps being refreshed cannot live for ever.
                pipe.multi()
                pipe.delete(key, *(old for old, _ in _replaced_of(known)))   # its remembered replaced tokens too
                pipe.hdel(_sessions_key(user_id), sid)
                try:
                    await pipe.execute()
                except WatchError:
                    continue
                return None
            replaced = _replaced_of(known)
            if sum(1 for _, at in replaced if at > now - ROTATION_WINDOW_S) >= ROTATIONS_PER_HOUR:
                # Rotated too often this hour (task 39.202): the current cookie keeps working, no new token, no new key.
                return user_id, version, None
            replaced.append([key, now])
            dropped = [old for old, _ in replaced[:-REPLACED_TOKENS_KEPT]]
            replaced = replaced[-REPLACED_TOKENS_KEPT:]
            fresh = secrets.token_urlsafe(32)
            pipe.multi()
            pipe.set(key, _record(user_id, version, sid, now + GRACE_S), ex=OLD_TOKEN_MEMORY_S)
            if dropped:
                pipe.delete(*dropped)                         # forgotten replaced tokens: the bound on the keys
            pipe.set(_key(fresh), _record(user_id, version, sid), ex=_ttl_s())
            pipe.hset(_sessions_key(user_id), mapping={
                sid: json.dumps(_device_record(_key(fresh), user_agent, now, created, replaced))})
            pipe.expire(_sessions_key(user_id), _ttl_s())
            try:
                await pipe.execute()
            except WatchError:
                continue                                      # changed meanwhile: decide on the fresh record
            return user_id, version, fresh
    record = _parse(await redis.get(key))
    if record is None or record["v"] != version:
        return None                                       # deleted meanwhile: signed out
    if "g" in record:
        return await _replaced(redis, record, now)
    # Still current after every attempt - nothing known for sure: 503, the cookie stays and the client retries.
    raise SessionStoreUnavailable("the token kept changing during the refresh")


def _created_at(entry: str | None) -> int | None:
    """When the device signed in, from its stored entry; None - unknown."""
    try:
        return int(json.loads(entry)["c"]) if entry else None
    except (ValueError, KeyError, TypeError):
        return None


async def _replaced(redis: Any, record: JsonObject, now: int) -> tuple[int, int, str | None] | None:
    """
    A replaced token: valid without a new cookie within its grace while its device is still signed in; after the grace -
    theft, the device's session closes. A sign-out deletes only the device's current token and its entry in the list, so
    a device signed out within the grace (a logout, a revoke from the device list) is found by its missing entry and its
    replaced token gives nothing (cold audit 22.12, task 39.120: the grace answered from the record alone and handed a
    signed-out device an access token for up to GRACE_S). redis - the client, or the rotation's pipeline before MULTI.
    """
    if record["g"] >= now:
        sid = record.get("s")
        if sid and await redis.hget(_sessions_key(record["u"]), sid) is not None:
            return record["u"], record["v"], None
        return None                                           # signed out within the grace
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
    """
    Logout on this device: deletes the token's record and the device from the list - with it the token another tab
    rotated in to replace this one (revoke_session deletes whatever the device's entry names now).
    SessionStoreUnavailable - Redis could not be reached, or the device kept changing while being signed out: nothing is
    known to be deleted, so the caller answers 503 and keeps the cookie for a retry (task 39.212). Before, the failure
    was only logged and the logout answered 204 with the cookie cleared, while the session - and a token another tab had
    just rotated in - lived on for up to REFRESH_TOKEN_EXPIRE_DAYS.
    The device goes first and the token's own record last: a retry after a failure in between still finds the session
    to sign out, instead of answering 204 over a device that lives on.
    """
    if not token:
        return
    try:
        record = _parse(await redis_module.redis_client.get(_key(token)))
        if record and record.get("s"):
            await revoke_session(record["u"], record["s"])
        await redis_module.redis_client.delete(_key(token))
    except (RedisError, OSError) as exc:
        logger.warning("Refresh session revoke failed: %s", exc)
        raise SessionStoreUnavailable from exc


async def revoke_session(user_id: int, sid: str) -> bool:
    """
    Sign a device out: its current token stops working and it leaves the list; False when there is no such session or
    its entry names no token (the caller drops such an entry).
    Read and delete are one WATCH/MULTI transaction on the device list (review of 42.10): a refresh that rotates the token
    in between points the entry at a new key, so the delete is retried on the new one - it never deletes the old key and
    leaves the new token alive.
    """
    redis = redis_module.redis_client
    for _ in range(ROTATE_ATTEMPTS):
        async with redis.pipeline(transaction=True) as pipe:
            await pipe.watch(_sessions_key(user_id))
            raw = await pipe.hget(_sessions_key(user_id), sid)
            token_key = _token_key_of(raw)
            if token_key is None:
                return False
            pipe.multi()
            pipe.delete(token_key, *(old for old, _ in _replaced_of(raw)))  # its remembered replaced tokens too
            pipe.hdel(_sessions_key(user_id), sid)
            try:
                await pipe.execute()
            except WatchError:
                continue                                  # the entry moved to a new token meanwhile: delete that one
            return True
    raise SessionStoreUnavailable("the device kept changing while being signed out")


async def forget_all(user_id: int) -> None:
    """
    Erase every listed device and its current refresh token ("log out everywhere", a password change, an account
    deletion). The token version already refuses those tokens; erasing them keeps no record of a revoked sign-in for up
    to REFRESH_TOKEN_EXPIRE_DAYS (task 51.8: only the list went, the refresh:<sha256> keys stayed). One WATCH/MULTI on
    the device list: a refresh that rotates meanwhile points an entry at a new key, so the erase reads the list again
    and erases that key too - it never leaves a fresh token behind.
    """
    redis = redis_module.redis_client
    sessions_key = _sessions_key(user_id)
    for _ in range(ROTATE_ATTEMPTS):
        async with redis.pipeline(transaction=True) as pipe:
            await pipe.watch(sessions_key)
            entries = await pipe.hgetall(sessions_key)
            token_keys = [key for key in (_token_key_of(raw) for raw in entries.values()) if key]
            token_keys += [old for raw in entries.values() for old, _ in _replaced_of(raw)]  # task 39.202
            pipe.multi()
            if token_keys:
                pipe.delete(*token_keys)
            pipe.delete(sessions_key)
            try:
                await pipe.execute()
            except WatchError:
                continue                                  # a refresh moved an entry meanwhile: erase its new key
            return
    raise SessionStoreUnavailable("the device list kept changing while being erased")


async def forget_all_after_revoke(user_id: int) -> None:
    """
    forget_all after the token version bump is committed (revoke_everywhere, the e-mail password reset, the account
    deletion). The bump already refuses every old token, and the refresh route and the device list erase what is left
    when it is next seen - so a failure here (Redis unreachable, or the list kept changing) is logged with the player
    and swallowed: the committed password change still answers success and gives the client its new session (review
    of #860: a SessionStoreUnavailable here answered 500 after the change, or signed the player out).
    """
    try:
        await forget_all(user_id)
    except (SessionStoreUnavailable, RedisError, OSError) as exc:
        logger.warning("Signed-in devices of user %s not erased after a revoke (the token version refuses them): %r",
                       user_id, exc)


def _token_key_of(entry: str | None) -> str | None:
    """The Redis key of a device's current refresh token, from its stored entry; None - unreadable."""
    try:
        key = json.loads(entry)["k"] if entry else None
    except (ValueError, KeyError, TypeError):
        return None
    return key if isinstance(key, str) and key.startswith(REFRESH_PREFIX) else None


async def bump_token_version(db: AsyncSession, user: User) -> int:
    """
    Raises the player's token version by one in the database itself - `token_version + 1`, not the value the session
    once read (cold audit 22.12, task 39.122): two revocations at once (a password change and a reset, a reset and a
    deletion) each add one, and neither writes back a version the other already passed, which kept the tokens of the
    version in between valid. Without commit; the caller's object gets the new value. The only writer of the column
    (guard: tests/test_token_version_writes.py).
    """
    version = await db.scalar(update(User).where(User.id == user.id).values(token_version=User.token_version + 1)
                              .returning(User.token_version).execution_options(synchronize_session=False))
    if version is None:
        raise LookupError(f"no users row {user.id} to revoke")  # the caller holds the player: never expected
    set_committed_value(user, "token_version", version)
    return int(version)


async def write_password(db: AsyncSession, user: User, checked_hash: str, new_hash: str,
                         checked_version: int | None = None) -> bool:
    """
    Writes a new password hash only if the stored one is still `checked_hash` - the hash the current password was just
    verified against (task 39.122). Checking a password and hashing a new one take a second with no lock held; a reset
    by e-mail committed in that second must win, not be overwritten by a change (or a sign-in's rehash) that proved the
    old password. With checked_version, also only while the tokens are still of that version: a "log out everywhere"
    in that second revoked the very session asking for the change. The row is locked (FOR NO KEY UPDATE, task 39.125)
    until the caller's commit; False - something changed meanwhile, nothing is written.
    """
    stored = (await db.execute(select(User.hashed_password, User.token_version).where(User.id == user.id)
                               .with_for_update(key_share=True))).one_or_none()
    if stored is None or stored[0] != checked_hash or (checked_version is not None and stored[1] != checked_version):
        return False
    user.hashed_password = new_hash
    return True


async def revoke_everywhere(db: AsyncSession, user: User) -> None:
    """
    Revoke every token of the player: token_version goes up (access and refresh tokens of the old version stop
    working), their push subscriptions and their unconfirmed address letters are spent in the same commit, their open
    WebSockets are closed and the device list is emptied. Used by "log out everywhere", a password change and turning
    two-step sign-in on (task 39.4); the caller gives the current client a new session if it should stay signed in.
    """
    from src.services import web_push
    from src.services.connection_manager import manager

    await bump_token_version(db, user)
    # The browsers' push subscriptions go too (cold audit 10.12, task 39.63): a device signed out everywhere, or
    # after a password change because of a leak, used to keep receiving the player's notifications.
    await web_push.forget_all(db, user.id)
    # An address letter asked for before is spent too (cold audit 22.12, task 39.116): an intruder with the leaked
    # password asked to bind their own mailbox and kept the letter; after the owner shut them out, following it made
    # the intruder's address the account's, and a password reset to it took the account back.
    await email_links.spend_unused(db, user.id, email_links.VERIFY)
    await db.commit()
    await manager.revoke_sessions(user.id)
    await forget_all_after_revoke(user.id)             # the listed devices' refresh keys too (task 51.8)


async def devices(user_id: int, current_token: str | None, *, token_version: int) -> list[JsonObject]:
    """
    The player's signed-in devices, the latest used first: id, browser and system codes, when signed in and last used,
    and whether it is this one. A device whose token has expired, or carries a version older than the player's
    token_version (revoked by "log out everywhere" or a password change, task 51.8), is dropped from the list on the way
    and its token key erased. Only an older version is dropped: a newer one belongs to a sign-in made after this request
    read the player.
    """
    redis = redis_module.redis_client
    current = _parse(await redis.get(_key(current_token))) if current_token else None
    out = []
    listed: list[tuple[str, JsonObject | None]] = []
    for sid, raw in (await redis.hgetall(_sessions_key(user_id))).items():
        try:
            listed.append((sid, json.loads(raw)))
        except ValueError:
            listed.append((sid, None))
    # Every device's token record in one round trip (task 39.88), not a GET per device.
    token_keys = [entry["k"] for _, entry in listed if entry is not None]
    records = dict(zip(token_keys, await redis.mget(token_keys), strict=True)) if token_keys else {}
    for sid, entry in listed:
        stored = records.get(entry["k"]) if entry else None
        record = _parse(stored) if stored is not None else None
        if entry is None or record is None or record["v"] < token_version:
            if entry is not None and stored is not None:
                # Only the stale value just read (merge train 17: a GET then a DELETE could erase a key rewritten in
                # between - tests/test_no_get_then_delete.py).
                await redis_module.delete_if_equal(redis, entry["k"], stored)
            if replaced := [old for old, _ in _replaced_pairs(entry)]:
                await redis.delete(*replaced)             # a dropped device's replaced tokens go with it (39.202)
            await redis.hdel(_sessions_key(user_id), sid)
            continue
        out.append({"id": sid, "browser": entry["b"], "system": entry["o"], "signed_in_at": entry["c"],
                    "last_used_at": entry["l"], "current": bool(current and current.get("s") == sid)})
    return sorted(out, key=lambda device: device["last_used_at"], reverse=True)
