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
PASSWORD = "secret123"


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

class _RedisDown:
    """A Redis client whose every call fails, like a stopped container."""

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
