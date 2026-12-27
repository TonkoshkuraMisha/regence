"""
Task 35.13 (standard section 10): passwords are hashed with Argon2id and old bcrypt hashes move to it at login; the
limits that guard accounts keep counting while Redis is down.
"""

import bcrypt
import pytest
from sqlalchemy import select

from src.api import rate_limit
from src.core.config import settings
from src.core.security import get_password_hash, password_needs_rehash, verify_password
from src.db import redis as redis_module
from src.models.user import User
from src.services.player_kinds import ARCHIVE_PASSWORD_MARKER

LOGIN = "/api/v1/auth/login"
PASSWORD = "secret-test-123"


def _bcrypt(password: str) -> str:
    return bcrypt.hashpw(password.encode(), bcrypt.gensalt(rounds=4)).decode()


# --- Hashing rules ------------------------------------------------------------------------------

def test_new_hashes_are_argon2id():
    hashed = get_password_hash(PASSWORD)
    assert hashed.startswith("$argon2id$")
    assert verify_password(PASSWORD, hashed) and not verify_password("wrong", hashed)
    assert not password_needs_rehash(hashed)


def test_old_bcrypt_hashes_still_verify_and_need_a_rehash():
    old = _bcrypt(PASSWORD)
    assert verify_password(PASSWORD, old) and not verify_password("wrong", old)
    assert password_needs_rehash(old)


@pytest.mark.parametrize("not_a_hash", [ARCHIVE_PASSWORD_MARKER, "", "$argon2id$broken", "$2b$broken"])
def test_a_value_that_is_no_hash_matches_nothing(not_a_hash):
    assert verify_password("anything", not_a_hash) is False
    assert password_needs_rehash(not_a_hash) is (not_a_hash == "$2b$broken")


# --- Login moves an old hash to Argon2id ----------------------------------------------------------

async def test_login_with_a_bcrypt_hash_stores_argon2id(client, db_session):
    user = User(username="OldTimer", username_key="oldtimer", hashed_password=_bcrypt(PASSWORD))
    db_session.add(user)
    await db_session.commit()
    user_id = user.id

    response = client.post(LOGIN, data={"username": "OldTimer", "password": PASSWORD})

    assert response.status_code == 200
    db_session.expire_all()
    stored = (await db_session.execute(select(User.hashed_password).where(User.id == user_id))).scalar_one()
    assert stored.startswith("$argon2id$") and verify_password(PASSWORD, stored)


# --- Account guards without Redis -------------------------------------------------------------

class _DownPipeline:
    """A pipeline of a stopped Redis: commands queue in memory as in redis-py, the execute fails."""

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False

    def __getattr__(self, name):
        return lambda *args, **kwargs: self

    async def execute(self):
        raise ConnectionError("redis is down")


class _RedisDown:
    """A Redis client whose every call fails, like a stopped container."""

    def pipeline(self, transaction=True):
        return _DownPipeline()

    def __getattr__(self, name):
        async def fail(*args, **kwargs):
            raise ConnectionError("redis is down")
        return fail


@pytest.fixture
def redis_down(monkeypatch):
    monkeypatch.setattr(redis_module, "redis_client", _RedisDown())
    rate_limit._local.clear()
    yield
    rate_limit._local.clear()


async def test_failed_logins_still_lock_the_account_without_redis(client, db_session, redis_down, monkeypatch):
    monkeypatch.setattr(settings, "RATE_LIMIT_LOGIN_FAILURES_PER_ACCOUNT", 3)
    db_session.add(User(username="Target", username_key="target", hashed_password=get_password_hash(PASSWORD)))
    await db_session.commit()

    codes = [client.post(LOGIN, data={"username": "Target", "password": "wrong"}).status_code for _ in range(3)]
    locked = client.post(LOGIN, data={"username": "Target", "password": PASSWORD})

    assert codes == [401, 401, 401]
    assert locked.status_code == 429 and locked.json()["detail"]["code"] == "account_login_locked"


async def test_an_ordinary_limit_still_lets_through_without_redis(redis_down):
    # Outside the account guards an accounting failure must not stop the site.
    assert all([await rate_limit.try_consume("feedback", "ip:1.2.3.4", 1, 60) for _ in range(5)])


async def test_an_account_guard_counts_in_the_process_without_redis(redis_down):
    allowed = [await rate_limit.try_consume("register", "ip:1.2.3.4", 2, 60) for _ in range(4)]
    assert allowed == [True, True, False, False]


async def test_async_check_and_hash_run_off_the_loop_and_refuse_non_hashes():
    from src.core import security

    hashed = await security.hash_password("correct horse")
    assert await security.check_password("correct horse", hashed)
    assert not await security.check_password("wrong", hashed)
    # A bot's marker, an empty value and no account are refused - after the same dummy-hash work as a wrong password.
    for marker in ("!bot", "", None):
        assert not await security.check_password("timing-equalizer-not-a-real-password", marker)


# --- Review 2 (03.12.2026): N-12, N-03 ----------------------------------------------------------------------------

def test_hashing_works_in_one_event_loop_after_another():
    """Celery runs each task in its own loop (asyncio.run): the limit must not belong to the first loop only (N-12)."""
    import asyncio

    from src.core import security

    async def contended() -> list[str]:
        # More requests than slots: some wait, and an asyncio.Semaphore binds to the loop it first waited in.
        return await asyncio.gather(*(security.hash_password(str(n)) for n in range(security.PASSWORD_HASH_CONCURRENCY + 2)))

    first = asyncio.run(contended())
    second = asyncio.run(contended())  # a module-level semaphore raised "bound to a different event loop" here
    assert all(h.startswith("$argon2") for h in first + second)


async def test_a_full_hashing_queue_answers_busy_instead_of_piling_up(monkeypatch):
    import asyncio

    from src.core import security

    monkeypatch.setattr(security, "PASSWORD_HASH_QUEUE_TIMEOUT_S", 0.05)
    slots = security._slots()
    for _ in range(security.PASSWORD_HASH_CONCURRENCY):
        await slots.acquire()  # every slot is taken
    try:
        with pytest.raises(security.PasswordHasherBusyError):
            await security.check_password("x", security.DUMMY_PASSWORD_HASH)
    finally:
        for _ in range(security.PASSWORD_HASH_CONCURRENCY):
            slots.release()
    assert await asyncio.wait_for(security.check_password("x", security.DUMMY_PASSWORD_HASH), 5) is False


def test_the_busy_refusal_is_a_503_with_its_code(client, monkeypatch):
    from src.api import auth as auth_module
    from src.core import security

    async def busy(*args, **kwargs):
        raise security.PasswordHasherBusyError

    monkeypatch.setattr(auth_module, "check_password", busy)
    response = client.post("/api/v1/auth/login", data={"username": "anyone", "password": "whatever-123"})
    assert response.status_code == 503 and response.json()["detail"]["code"] == "password_hashing_busy"


def test_login_frees_the_db_connection_before_the_hash(client, monkeypatch):
    """N-03: the hash may wait for a slot; the request's read transaction ends first."""
    from src.api import auth as auth_module

    order: list[str] = []
    real_end, real_check = auth_module.end_reads, auth_module.check_password

    async def spy_end(db):
        order.append("end_reads")
        await real_end(db)

    async def spy_check(*args, **kwargs):
        order.append("check_password")
        return await real_check(*args, **kwargs)

    monkeypatch.setattr(auth_module, "end_reads", spy_end)
    monkeypatch.setattr(auth_module, "check_password", spy_check)
    client.post("/api/v1/auth/login", data={"username": "anyone", "password": "whatever-123"})
    assert order[:2] == ["end_reads", "check_password"]


async def test_a_busy_hasher_postpones_the_rehash_but_not_the_login(client, db_session, monkeypatch):
    """Independent review of #494: the password is proven; only the bcrypt-to-Argon2id upgrade waits."""
    import bcrypt
    from sqlalchemy import select

    from src.api import auth as auth_module
    from src.core import security
    from src.models.user import User

    assert client.post("/api/v1/auth/register", json={
        "username": "oldhash", "password": "an-old-password-1", "accept_terms": True}).status_code == 201
    user = (await db_session.execute(select(User).where(User.username == "oldhash"))).scalar_one()
    user.hashed_password = bcrypt.hashpw(b"an-old-password-1", bcrypt.gensalt(rounds=4)).decode()
    await db_session.commit()

    async def busy(*args, **kwargs):
        raise security.PasswordHasherBusyError

    monkeypatch.setattr(auth_module, "hash_password", busy)
    response = client.post("/api/v1/auth/login", data={"username": "oldhash", "password": "an-old-password-1"})
    assert response.status_code == 200


async def test_a_rehash_at_sign_in_never_overwrites_a_reset_committed_meanwhile(client, db_session, monkeypatch):
    """
    Review of 39.122: the sign-in proved the old (maybe leaked) bcrypt password and rehashed it while the owner's reset
    committed - the rehash used to write the old password back. It writes only over the hash it checked now.
    """
    from sqlalchemy import update

    from src.api import auth as auth_routes

    user = User(username="Racer", username_key="racer", hashed_password=_bcrypt(PASSWORD))
    db_session.add(user)
    await db_session.commit()
    user_id = user.id
    owner_hash = get_password_hash("the-owners-reset-pass")
    real = auth_routes.hash_password

    async def reset_meanwhile(password: str) -> str:
        await db_session.execute(update(User).where(User.id == user_id).values(hashed_password=owner_hash))
        await db_session.commit()
        return await real(password)

    monkeypatch.setattr(auth_routes, "hash_password", reset_meanwhile)
    assert client.post(LOGIN, data={"username": "Racer", "password": PASSWORD}).status_code == 200
    db_session.expire_all()
    assert (await db_session.execute(select(User.hashed_password).where(User.id == user_id))).scalar_one() == owner_hash
