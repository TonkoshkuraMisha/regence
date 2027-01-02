# --- FILE: src/api/rate_limit.py ---
"""
Request rate limiting: endpoints that load Stockfish, login and registration, e-mails, game import,
the open API and engine-free sections (each section has its own counter), as well as WebSocket messages
(src/api/websockets.py calls consume_in_process). Every route has a limit (task 43.12): a section without one of its own gets
section_limit on its router - one counter per section (scope) per player, shared by all its routes and the player's tabs,
or per address without sign-in; tests/test_route_limits.py fails on a route without a limit or a named reason.

A fixed window in Redis (INCR + EXPIRE): the key ratelimit:{scope}:{who}:{window number}, where "who" is user:<id>,
ip:<address>, account:<name> or to:<e-mail>. The quota is counted per user if the request
came with a valid Bearer token, otherwise per IP address (guest games with bots and viewing
analysis are available without login). The token is only decoded, without touching the DB (a revoked but not yet expired token
is still counted for its player - that is enough for the counter). The limits themselves are the RATE_LIMIT_* settings
(src/core/config.py). When Redis is unavailable requests are let through: an accounting failure must not stop the site -
except the scopes that guard accounts (ACCOUNT_GUARD_SCOPES: login, failed logins, registration, mail, guardian codes
and invite codes; task 35.13, task 39.225, standard section 10 "login protection must not disappear"). They fall back
to counters in the memory of the process (_LocalCounters); nginx limit_req on /api/v1/auth/ (frontend/nginx.conf) caps
the address in front of all processes.

WebSocket messages are counted in the memory of the process that holds the socket (consume_in_process, owner decision
of 02.01.2027, task 40.7): a Redis transaction on every move, pong and chat line was the largest single Redis caller of
the event loop in load run 14. Each API process counts on its own, so a player whose tabs sit in different processes gets
up to (processes x limit) messages per window; a flood from one socket is still cut at the limit.

Failed attempts (wrong passwords and codes, scope login_failures) - FailedAttemptGuard: the attempt is counted before the
slow check and given back unless it fails, so parallel guesses cannot outrun the limit (task 39.6). Every check of an
account's secret - the sign-in, a password confirmation, a guardian code, a second-step code - takes the account's guard
from account_attempt_guard, so they all share one counter.

DailyQuota - daily quotas of the free tier; while FREE_TIER_LIMITS is off, they limit nothing.
"""

import hashlib
import ipaddress
import logging
import time
from collections.abc import Awaitable, Callable
from typing import Any

import jwt
from fastapi import HTTPException, Request, status

from src.core.config import settings
from src.core.errors import ApiError
from src.db import redis as redis_module

logger = logging.getLogger(__name__)

# The scopes that guard accounts: password guessing, mass sign-ups, mail sent to strangers, guardian codes (a code may be
# 4 characters; its daily limit, task 39.225) and invite codes. While Redis is down they are counted in this process
# instead of being let through.
ACCOUNT_GUARD_SCOPES = frozenset({"login", "login_failures", "register", "mail", "guardian_failures", "invite_check"})
# How many keys the in-process fallback keeps before it drops the expired ones (each key is one address or account in
# one window, so this bounds the memory of a long outage under an attack from many addresses).
LOCAL_COUNTERS_PURGE_AT = 10_000
# The count a new identity gets while the fallback is full of live counters: above any limit, so it is refused.
LOCAL_COUNTERS_REFUSED = 1 << 30


# How many keys the WebSocket counters of one process keep before they drop the expired ones: a key is one player's group
# in one window (a few per connected player), so this bounds the memory (tens of MB) far above one process's players.
PROCESS_COUNTERS_PURGE_AT = 100_000


class _LocalCounters:
    """
    Fixed-window counters in the memory of one process: the fallback of ACCOUNT_GUARD_SCOPES while Redis is unavailable,
    and the WebSocket message limits (consume_in_process). Every uvicorn process counts on its own, so a player gets at
    most (processes x limit) per window - still a limit. purge_at bounds the keys; when_full is the count a new key gets
    while every kept counter is still live.
    """

    def __init__(self, purge_at: int | None = None, when_full: int = LOCAL_COUNTERS_REFUSED) -> None:
        self._counts: dict[str, tuple[int, float]] = {}
        self._purge_at = LOCAL_COUNTERS_PURGE_AT if purge_at is None else purge_at
        self._when_full = when_full
        # While full of live counters, no purge before the earliest of them expires: a purge then would free nothing,
        # and it walks every key - on every new key's message it would hold the event loop (review of task 40.7).
        self._next_purge = 0.0

    def incr(self, key: str, window_s: int) -> int:
        """Counts one more attempt under key (a key already carries its window number) and returns the total."""
        now = time.time()
        if key not in self._counts and len(self._counts) >= self._purge_at:
            if now >= self._next_purge:
                self._counts = {k: v for k, v in self._counts.items() if v[1] > now}
                if len(self._counts) >= self._purge_at:
                    self._next_purge = min(expires for _, expires in self._counts.values())
            if len(self._counts) >= self._purge_at:
                # Still full of live counters (an attack from many identities while Redis is down): no counter is ever
                # evicted - that would hand a guessed account a fresh allowance - and a new identity gets when_full until
                # windows end: refused for the account guards, the safe side (independent review, C-12); let through
                # for the WebSocket limits, which only pace honest players.
                return self._when_full
        count, expires = self._counts.get(key, (0, now + window_s + 1))
        if expires <= now:
            count, expires = 0, now + window_s + 1
        self._counts[key] = (count + 1, expires)
        return count + 1

    def decr(self, key: str) -> None:
        """Gives one counted attempt back (a reserved attempt that turned out not to be a failure)."""
        count, expires = self._counts.get(key, (0, 0.0))
        if count > 0:
            self._counts[key] = (count - 1, expires)

    def get(self, key: str) -> int:
        """The attempts counted under key, 0 once its window has passed."""
        count, expires = self._counts.get(key, (0, 0.0))
        return count if expires > time.time() else 0

    def clear(self) -> None:
        """Forgets every counter (tests)."""
        self._counts.clear()


_local = _LocalCounters()
# The WebSocket message counters of this process: a new player is let through (count 1) if the process were ever full.
_process = _LocalCounters(PROCESS_COUNTERS_PURGE_AT, when_full=1)


def _client_identity(request: Request) -> str:
    """"user:<id>" by the token signature and expiry (the token version is not checked, the DB is not read), otherwise
    "ip:<address>"."""
    auth_header = request.headers.get("authorization", "")
    scheme, _, token = auth_header.partition(" ")
    if scheme.lower() == "bearer" and token:
        try:
            payload = jwt.decode(token, settings.SECRET_KEY, algorithms=[settings.ALGORITHM])
            subject = payload.get("sub")
            if subject:
                return f"user:{subject}"
        except jwt.InvalidTokenError:
            pass
    return f"ip:{limit_address(request)}"


def client_identity(request: Request) -> str:
    """The player by token, and without login - the address: a shared limit key for endpoints open to guests."""
    return _client_identity(request)


def client_ip(request: Request) -> str:
    """
    The client address. In production uvicorn serves with proxy_headers (src/serve.py) and takes it from X-Forwarded-For,
    which nginx sets; without a proxy - the connection address. "unknown" - the address could not be determined.
    """
    return request.client.host if request.client else "unknown"


# The network size an IPv6 address is counted by in the limits (task 39.215): a provider hands one customer a whole /64
# (2^64 addresses), so per address every limit "by address" was void for them and their keys multiplied in Redis.
IPV6_LIMIT_PREFIX = 64


def limit_address(request: Request) -> str:
    """
    The address the limits count a client by (task 39.215): an IPv4 address as it is (an IPv4-mapped IPv6 one as its
    IPv4 address), an IPv6 address as its /IPV6_LIMIT_PREFIX network; anything unparsable ("unknown") as it is. Only for
    limit keys - the CAPTCHA check, fair play and the address records keep the client's own address (client_ip).
    """
    host = client_ip(request)
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        return host
    if isinstance(address, ipaddress.IPv6Address):
        if address.ipv4_mapped is not None:
            return str(address.ipv4_mapped)
        return str(ipaddress.ip_network(f"{address}/{IPV6_LIMIT_PREFIX}", strict=False))
    return host


def window_clock() -> float:
    """
    The wall clock the fixed windows are numbered by. A seam of its own so the tests can pin every test into one window
    (tests/conftest.py): with the real clock, a test that makes N requests and expects the N+1-th refused fails whenever
    the requests straddle a window's end (merge train 101: the Patreon webhook test).
    """
    return time.time()


def _window(window_s: int) -> tuple[int, int]:
    """(the number of the current window, seconds until its end)."""
    now = int(window_clock())
    return now // window_s, max(1, window_s - now % window_s)


def _too_many(code: str, retry_after: int) -> HTTPException:
    """429 with an error code; how many seconds to retry - both in the header and in the parameters for the text."""
    return ApiError(
        status.HTTP_429_TOO_MANY_REQUESTS, code,
        headers={"Retry-After": str(retry_after)}, retry_after=retry_after,
    )


# The longest identity kept as it is in a limiter key; a longer one is stored as its SHA-256 (task 39.86): an identity can
# come from a player's input (the name typed at sign-in), and a 1 MB name made a 1 MB Redis key for the whole window.
IDENTITY_KEY_MAX = 128


def limit_key(scope: str, identity: str, window_id: int) -> str:
    """The Redis key of one limiter window: ratelimit:{scope}:{identity}:{window}, the identity bounded (IDENTITY_KEY_MAX)."""
    if len(identity) > IDENTITY_KEY_MAX:
        identity = "sha256:" + hashlib.sha256(identity.encode("utf-8", "surrogatepass")).hexdigest()
    return f"ratelimit:{scope}:{identity}:{window_id}"


async def try_consume(scope: str, identity: str, limit: int, window_s: int) -> bool:
    """
    Counts an attempt; False if there are already more than limit of them in the current window.
    limit <= 0 - no limit. When Redis is unavailable it lets through (fail-open), except ACCOUNT_GUARD_SCOPES.
    """
    if limit <= 0:
        return True
    window_id, _ = _window(window_s)
    key = limit_key(scope, identity, window_id)
    redis_client = redis_module.redis_client
    try:
        count = await _count_in_window(redis_client, key, window_s)
    except Exception as exc:
        # Redis is unavailable: an account guard counts in this process, anything else is let through (fail-open).
        logger.warning("Rate limiter unavailable for %s: %s", scope, exc)
        if scope not in ACCOUNT_GUARD_SCOPES:
            return True
        count = _local.incr(key, window_s)
    return count <= limit


def consume_in_process(scope: str, identity: str, limit: int, window_s: int) -> bool:
    """
    Counts an attempt in the memory of this process (no Redis round trip); False over limit in the current window.
    For the WebSocket message limits only (the module docstring): the count is per process. limit <= 0 - no limit.
    """
    if limit <= 0:
        return True
    window_id, _ = _window(window_s)
    return _process.incr(limit_key(scope, identity, window_id), window_s) <= limit


async def _count_in_window(redis_client: Any, key: str, window_s: int) -> int:
    """
    One more attempt under key (_step_in_window).
    """
    return await _step_in_window(redis_client, key, window_s, 1)


async def _step_in_window(redis_client: Any, key: str, window_s: int, delta: int) -> int:
    """
    Adds delta to a window counter and returns the new count: INCRBY and EXPIRE NX in one MULTI (task 39.212), so the
    key never exists without an expiry. A separate INCR then EXPIRE left one when the connection dropped in between
    (review 2, C-12); SET NX EX before the INCR still did when the key expired between the two calls - the INCR made a
    new key without one. NX keeps the window's first expiry: later steps never push it out. EXPIRE NX needs Redis 7.0
    or later (DEPLOY.md).
    """
    async with redis_client.pipeline(transaction=True) as pipe:
        pipe.incrby(key, delta)
        pipe.expire(key, window_s + 1, nx=True)
        count, _ = await pipe.execute()
    return int(count)


async def enforce_rate_limit(scope: str, identity: str, limit: int, window_s: int, code: str) -> None:
    """Like try_consume, but for HTTP: raises 429 with Retry-After."""
    if not await try_consume(scope, identity, limit, window_s):
        raise _too_many(code, _window(window_s)[1])


class FailedAttemptGuard:
    """
    A failed-attempt limit that parallel requests cannot outrun (cold audit, task 39.6): the attempt is counted BEFORE
    the slow check (one INCR - of N parallel guesses at most `limit` get past it), and given back when the check did not
    fail. Use as `async with FailedAttemptGuard(...) as attempt:`; call attempt.failed() on a wrong password or code -
    then the attempt stays counted; any other way out (success, a missing second step, an error) gives it back.
    Over the limit - 429 with Retry-After, the attempt not counted. Redis down: the in-process fallback of
    ACCOUNT_GUARD_SCOPES, like try_consume.
    """

    def __init__(self, scope: str, identity: str, limit: int, window_s: int, code: str) -> None:
        self._scope, self._limit, self._window_s, self._code = scope, limit, window_s, code
        window_id, self._retry_after = _window(window_s)
        self._key = limit_key(scope, identity, window_id)
        self._counted = False
        self._in_local = False  # counted in the process fallback (Redis was down): given back there too
        self._failed = False

    def failed(self) -> None:
        """The check failed: the reserved attempt stays counted."""
        self._failed = True

    async def __aenter__(self) -> FailedAttemptGuard:
        if self._limit <= 0:
            return self
        try:
            count = await _count_in_window(redis_module.redis_client, self._key, self._window_s)
        except Exception as exc:
            logger.warning("Rate limiter unavailable for %s: %s", self._scope, exc)
            if self._scope not in ACCOUNT_GUARD_SCOPES:
                return self
            count = _local.incr(self._key, self._window_s)
            self._in_local = True
        self._counted = True
        if count > self._limit:
            await self._give_back()
            raise _too_many(self._code, self._retry_after)
        return self

    async def __aexit__(self, *exc_info: object) -> None:
        if not self._failed:
            await self._give_back()

    async def _give_back(self) -> None:
        if not self._counted:
            return
        self._counted = False
        if self._in_local:
            # Given back where it was counted: a Redis that came back meanwhile must not get a -1 (a free guess).
            _local.decr(self._key)
            return
        try:
            # The key keeps an expiry even if its window ended in between (a bare DECR would recreate it without one).
            await _step_in_window(redis_module.redis_client, self._key, self._window_s, -1)
        except Exception as exc:
            logger.warning("Rate limiter unavailable for %s: %s", self._scope, exc)
            _local.decr(self._key)


def account_attempt_guard(account: str, code: str) -> FailedAttemptGuard:
    """
    The failed-attempt guard of one account (scope login_failures, RATE_LIMIT_LOGIN_FAILURES_* settings): a wrong
    password, guardian code or second-step code all count against the same per-account limit, so guessing one secret
    cannot go around the limit of another. account is "account:<username key>"; code is the 429 refusal.
    """
    return FailedAttemptGuard("login_failures", account, settings.RATE_LIMIT_LOGIN_FAILURES_PER_ACCOUNT,
                              settings.RATE_LIMIT_LOGIN_FAILURES_WINDOW_S, code)


async def record_attempt(scope: str, identity: str, window_s: int) -> None:
    """
    Increases the counter without checking (DailyQuota counts done work with it). Its scopes do not guard accounts, so a
    Redis failure just skips the count; account secrets are counted by FailedAttemptGuard.
    """
    window_id, _ = _window(window_s)
    key = limit_key(scope, identity, window_id)
    try:
        await _count_in_window(redis_module.redis_client, key, window_s)
    except Exception as exc:
        logger.warning("Rate limiter unavailable for %s: %s", scope, exc)


DAY_S = 86400


class DailyQuota:
    """
    The daily quota of the free tier for costly engine work (task 23.3): full game analysis, the mentor.
    Active only when FREE_TIER_LIMITS is on (tiers - 25.1). Completed work is counted, not the
    attempt: check() is the dependency before the computation, record() - after a successful response. The window is a UTC day.
    """

    def __init__(self, scope: str, limit_setting: str):
        self.scope = f"daily_{scope}"
        self.limit_setting = limit_setting

    def limit(self) -> int:
        """The current daily limit; 0 - the quota is off (FREE_TIER_LIMITS is not enabled)."""
        return int(getattr(settings, self.limit_setting)) if settings.FREE_TIER_LIMITS else 0

    async def check(self, request: Request) -> None:
        """
        Refusal 429 daily_limit_reached if the daily quota is already exhausted. When Redis is unavailable the request is let
        through:
        an accounting failure must not stop the site.
        """
        limit = self.limit()
        if limit <= 0:
            return
        window_id, retry_after = _window(DAY_S)
        try:
            used = int(await redis_module.redis_client.get(
                limit_key(self.scope, _client_identity(request), window_id)) or 0)
        except Exception as exc:
            logger.warning("Daily quota unavailable for %s: %s", self.scope, exc)
            return
        if used >= limit:
            raise ApiError(
                status.HTTP_429_TOO_MANY_REQUESTS, "daily_limit_reached",
                headers={"Retry-After": str(retry_after)}, limit=limit, hours=-(-retry_after // 3600),
            )

    async def record(self, request: Request) -> None:
        """Counts completed work against the daily quota (called after a successful response)."""
        if self.limit() > 0:
            await record_attempt(self.scope, _client_identity(request), DAY_S)


def rate_limit(scope: str, limit_setting: str, guest_limit_setting: str | None = None,
               code: str = "engine_rate_limited",
               window_setting: str = "RATE_LIMIT_WINDOW_S") -> Callable[[Request], Awaitable[None]]:
    """
    A FastAPI dependency factory for engine endpoints. limit_setting is the name of the Settings field
    with the per-window limit, read on every request (convenient to override in tests and via .env).
    guest_limit_setting is a separate limit for requests without a token. code is the 429 error code (by
    default - the engine one; endpoints without an engine have their own text). window_setting names the window's
    length (RATE_LIMIT_WINDOW_S by default). The dependency carries its scope (rate_limit_scope): the guard
    tests/test_route_limits.py finds every route's limit by it.
    """

    async def _dependency(request: Request) -> None:
        identity = _client_identity(request)
        setting = guest_limit_setting if guest_limit_setting and identity.startswith("ip:") else limit_setting
        await enforce_rate_limit(
            scope,
            identity,
            int(getattr(settings, setting)),
            int(getattr(settings, window_setting)),
            code,
        )

    _dependency.rate_limit_scope = scope  # type: ignore[attr-defined]
    return _dependency


def section_limit(scope: str) -> Callable[[Request], Awaitable[None]]:
    """
    The default limit of a section (task 43.12): its own counter per player (RATE_LIMIT_SECTION) or, without a token, per
    address (RATE_LIMIT_SECTION_GUEST - higher, since a school or a cafe shares one address). Put on the router, so a new
    route of the section is limited without anyone remembering it.
    """
    return rate_limit(scope, "RATE_LIMIT_SECTION", "RATE_LIMIT_SECTION_GUEST", code="rate_limited")
