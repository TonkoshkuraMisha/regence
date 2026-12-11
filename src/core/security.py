"""
Passwords and login tokens.

* A password is stored only as a hash (users.hashed_password): Argon2id (argon2-cffi, the RFC 9106 parameters below,
  task 35.13 by standard section 10). Hashes made before 35.13 are bcrypt; they are still checked (the bcrypt library),
  and a successful login replaces such a hash with Argon2id (password_needs_rehash, src/api/auth.py). Bots and archived
  players have instead of a hash a marker that matches no password - one cannot log in as them.
* The access token is a JWT signed with SECRET_KEY: sub - the player id (a name can be changed, an id cannot), ver - the
  token version (users.token_version). A password change and "log out everywhere" increase the version, and all tokens
  issued earlier stop being accepted (the check is src/api/deps.user_from_token). The lifetime is
  ACCESS_TOKEN_EXPIRE_MINUTES.

Long login (a refresh token in a cookie) - src/services/auth_sessions.py.

Hashing never runs on the event loop (review 03.12.2026): one Argon2id call is ~50 ms of CPU and 64 MiB, and the same
process serves live games over WebSocket. Request code awaits hash_password / check_password, which run the work in
a thread with at most PASSWORD_HASH_CONCURRENCY at once per event loop (a login burst can neither stall the clocks nor
take gigabytes of memory), waiting at most PASSWORD_HASH_QUEUE_TIMEOUT_S for a slot (then 503 password_hashing_busy);
callers end their read transaction first (src/db/session.end_reads), so a waiting hash holds no DB connection.
tests/test_no_blocking_hash.py forbids the synchronous functions inside async code of src/.
A value that is no hash (bots, archive) is still checked against a dummy hash, so the answer takes the same time and
does not tell such accounts apart from real ones.
"""

import asyncio
import weakref
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Any

import bcrypt
import jwt
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError

from src.core.config import settings
from src.core.executors import run_hashing

if TYPE_CHECKING:  # the model imports this module's neighbours; only the annotation needs it
    from src.models.user import User

# Argon2id cost, the RFC 9106 "low memory" profile: 3 passes over 64 MiB with 4 lanes (about 50 ms on a server core).
# Raising them later is safe: password_needs_rehash re-hashes each player at their next login.
ARGON2_TIME_COST = 3
ARGON2_MEMORY_KIB = 64 * 1024
ARGON2_PARALLELISM = 4
_argon2 = PasswordHasher(time_cost=ARGON2_TIME_COST, memory_cost=ARGON2_MEMORY_KIB, parallelism=ARGON2_PARALLELISM)

# How many hashes may run at once in one process: 2 x 64 MiB per process (WEB_CONCURRENCY processes) keeps a login
# burst well inside the server's memory; the rest wait their turn off the event loop.
PASSWORD_HASH_CONCURRENCY = 2
# How long a request waits for a free hashing slot before it is refused with password_hashing_busy (503): a login flood
# gets a quick "try again" instead of piling up requests that each hold a worker and, until review 2, a DB connection.
PASSWORD_HASH_QUEUE_TIMEOUT_S = 2.0
# One limit per event loop: an asyncio.Semaphore belongs to the loop it was first used in, and Celery tasks run each in a
# loop of their own (asyncio.run), so a single module-level one broke the second task (review 2, N-12).
_hash_slots: weakref.WeakKeyDictionary[asyncio.AbstractEventLoop, asyncio.Semaphore] = weakref.WeakKeyDictionary()


class PasswordHasherBusyError(Exception):
    """No hashing slot freed up within PASSWORD_HASH_QUEUE_TIMEOUT_S; the API answers 503 password_hashing_busy."""

# The prefixes of the two hash formats in users.hashed_password; anything else (the bots' marker) is no hash.
_ARGON2_PREFIX = "$argon2"
_BCRYPT_PREFIXES = ("$2a$", "$2b$", "$2y$")


def verify_password(plain_password: str, hashed_password: str) -> bool:
    """
    Checks the password against the hash from users.hashed_password (Argon2id, or bcrypt made before task 35.13).

    A value that is neither hash (the marker of bots and archived players) matches no password: the function returns
    False and does not raise - otherwise an attempt to log in as a bot would give a 500 error.
    """
    if not hashed_password:
        return False
    if hashed_password.startswith(_ARGON2_PREFIX):
        try:
            return _argon2.verify(hashed_password, plain_password)
        except (VerifyMismatchError, VerificationError, InvalidHashError):
            return False
    if hashed_password.startswith(_BCRYPT_PREFIXES):
        try:
            return bcrypt.checkpw(plain_password.encode(), hashed_password.encode())
        except ValueError:
            return False
    return False


def _slots() -> asyncio.Semaphore:
    """The limit of concurrent hashes of the running event loop, created on its first use."""
    loop = asyncio.get_running_loop()
    slots = _hash_slots.get(loop)
    if slots is None:
        slots = _hash_slots[loop] = asyncio.Semaphore(PASSWORD_HASH_CONCURRENCY)
    return slots


async def _hashing[T](work: Callable[[], T]) -> T:
    """work in a thread under the loop's limit; PasswordHasherBusyError when no slot frees up in time."""
    slots = _slots()
    try:
        await asyncio.wait_for(slots.acquire(), timeout=PASSWORD_HASH_QUEUE_TIMEOUT_S)
    except TimeoutError as exc:
        raise PasswordHasherBusyError from exc
    try:
        return await run_hashing(work)   # its own pool: neither engine work nor slow pushes take its threads (task 43.9)
    finally:
        slots.release()


async def check_password(plain_password: str, hashed_password: str | None) -> bool:
    """
    verify_password off the event loop. A missing or non-hash value (no account, a bot or archive marker) is checked
    against DUMMY_PASSWORD_HASH and answers False, so every refusal costs the same time.
    """
    target = hashed_password if hashed_password and hashed_password.startswith((_ARGON2_PREFIX, *_BCRYPT_PREFIXES)) else None
    ok = await _hashing(lambda: verify_password(plain_password, target or DUMMY_PASSWORD_HASH))
    return ok and target is not None


async def hash_password(password: str) -> str:
    """get_password_hash off the event loop, under the same limit."""
    return await _hashing(lambda: get_password_hash(password))


def password_needs_rehash(hashed_password: str) -> bool:
    """True for a real hash that is not Argon2id with today's parameters: the login that just proved the password
    stores a fresh hash. The bots' marker is no hash and is never replaced."""
    if hashed_password.startswith(_ARGON2_PREFIX):
        try:
            return _argon2.check_needs_rehash(hashed_password)
        except InvalidHashError:
            return False
    return hashed_password.startswith(_BCRYPT_PREFIXES)


def get_password_hash(password: str) -> str:
    """An Argon2id hash for a new password - only it is stored in the database. Synchronous: async code awaits
    hash_password instead."""
    return _argon2.hash(password)


# A real hash of a password nobody has: a refusal for an unknown login or a non-hash marker is checked against it, so
# it takes as long as a wrong password of a real account.
DUMMY_PASSWORD_HASH = get_password_hash("timing-equalizer-not-a-real-password")


class InvalidTokenError(Exception):
    """The token is not signed by us, has expired or has an old format."""


def create_user_token(user: User, expires_delta: timedelta | None = None) -> str:
    """
    A user JWT: sub - the id (a name could be changed, an id cannot), ver - the token version,
    by which all previously issued tokens are revoked.
    """
    return create_access_token({"sub": str(user.id), "ver": int(user.token_version or 0)}, expires_delta)


def decode_user_token(token: str) -> tuple[int, int]:
    """(user_id, token_version) from the token; InvalidTokenError for foreign, expired and old tokens."""
    try:
        payload = jwt.decode(token, settings.SECRET_KEY, algorithms=[settings.ALGORITHM])
    except jwt.InvalidTokenError as exc:
        raise InvalidTokenError(str(exc)) from exc
    subject, version = payload.get("sub"), payload.get("ver")
    # Old-format tokens (sub = user name, without ver) are not accepted: log in again. ASCII digits only ("²" passes
    # isdigit and then breaks int()), and a real integer version - a JSON true is a bool, which is an int (task 42.18).
    if (not isinstance(subject, str) or not (subject.isascii() and subject.isdigit())
            or type(version) is not int):
        raise InvalidTokenError("unsupported token format")
    return int(subject), version


def create_access_token(data: dict[str, Any], expires_delta: timedelta | None = None) -> str:
    """
    Signs a JWT with the data fields and an expiry exp: expires_delta, and without it -
    ACCESS_TOKEN_EXPIRE_MINUTES. Player tokens are issued by create_user_token; tests call this function directly.
    """
    to_encode = data.copy()
    if expires_delta:
        expire = datetime.now(UTC) + expires_delta
    else:
        expire = datetime.now(UTC) + timedelta(minutes=settings.ACCESS_TOKEN_EXPIRE_MINUTES)

    to_encode.update({"exp": expire})
    encoded_jwt = jwt.encode(to_encode, settings.SECRET_KEY, algorithm=settings.ALGORITHM)
    return encoded_jwt
