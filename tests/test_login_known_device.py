"""
The known device of the sign-in (owner decision of 13.12.2026, task 43.15 P2-22; src/services/known_device.py).

A stranger who knows a player's name could lock their sign-in by typing wrong passwords for it: failed attempts are
counted per account. A browser that has signed in to the account before carries a signed cookie, and its own attempts are
counted apart from that shared counter - the stranger's guesses no longer lock the owner out on their own device, while
every other browser still shares the one per-account limit, so guessing is limited exactly as before. A cookie of
another account, a tampered or expired one counts as no cookie.
"""

from datetime import UTC, datetime, timedelta

import pytest

from src.core.config import settings
from src.core.security import get_password_hash
from src.models.user import User
from src.services import known_device

LOGIN = "/api/v1/auth/login"
PASSWORD = "secret-test-123"
LIMIT = 3


@pytest.fixture
async def owner(db_session, monkeypatch):
    monkeypatch.setattr(settings, "RATE_LIMIT_LOGIN_FAILURES_PER_ACCOUNT", LIMIT)
    db_session.add(User(username="Owner", username_key="owner", hashed_password=get_password_hash(PASSWORD)))
    await db_session.commit()


def _login(client, password: str, username: str = "Owner"):
    return client.post(LOGIN, data={"username": username, "password": password})


def _lock_out_by_a_stranger(client) -> None:
    """A stranger's browser (no device cookie) spends the account's failed attempts."""
    saved = client.cookies.get(known_device.KNOWN_DEVICE_COOKIE)
    client.cookies.delete(known_device.KNOWN_DEVICE_COOKIE)
    for _ in range(LIMIT):
        assert _login(client, "wrong").status_code == 401
    locked = _login(client, PASSWORD)
    assert locked.status_code == 429 and locked.json()["detail"]["code"] == "account_login_locked"
    if saved is not None:
        client.cookies.set(known_device.KNOWN_DEVICE_COOKIE, saved, path=known_device.cookie_path())


async def test_a_successful_sign_in_marks_the_browser_as_known(client, owner):
    response = _login(client, PASSWORD)
    assert response.status_code == 200
    header = response.headers["set-cookie"].lower()
    assert known_device.KNOWN_DEVICE_COOKIE in header
    assert "httponly" in header and "samesite=strict" in header and f"path={known_device.cookie_path()}" in header


async def test_a_strangers_failed_guesses_do_not_lock_the_owner_out_on_a_known_device(client, owner):
    assert _login(client, PASSWORD).status_code == 200          # the owner's browser is known from now on
    _lock_out_by_a_stranger(client)
    assert _login(client, PASSWORD).status_code == 200


async def test_a_known_device_still_has_a_limit_of_its_own(client, owner):
    assert _login(client, PASSWORD).status_code == 200
    for _ in range(LIMIT):
        assert _login(client, "wrong").status_code == 401
    locked = _login(client, PASSWORD)
    assert locked.status_code == 429 and locked.json()["detail"]["code"] == "account_login_locked"
    # Its guesses were its own: a browser without the cookie is not locked by them.
    client.cookies.delete(known_device.KNOWN_DEVICE_COOKIE)
    assert _login(client, PASSWORD).status_code == 200


async def test_a_cookie_of_another_account_a_tampered_or_an_expired_one_counts_as_none(client, owner):
    now = datetime.now(UTC)
    other = known_device.issue("someone-else", now)
    tampered = known_device.issue("owner", now)[:-2] + "xx"
    expired = known_device.issue("owner", now - timedelta(days=known_device.KNOWN_DEVICE_DAYS, minutes=1))
    assert known_device.device_of(known_device.issue("owner", now), "owner", now, token_version=0) is not None
    for token in (other, tampered, expired):
        assert known_device.device_of(token, "owner", now, token_version=0) is None
    # An access token is no device token either.
    from src.core.security import create_access_token
    assert known_device.device_of(create_access_token({"sub": "1", "ver": 0}), "owner", now, token_version=0) is None

    client.cookies.set(known_device.KNOWN_DEVICE_COOKIE, expired, path=known_device.cookie_path())
    _lock_out_by_a_stranger(client)
    assert _login(client, PASSWORD).status_code == 429


async def test_the_device_cookie_ends_after_its_lifetime(owner):
    issued = datetime(2026, 12, 13, tzinfo=UTC)
    token = known_device.issue("owner", issued)
    assert known_device.device_of(token, "owner", issued + timedelta(days=known_device.KNOWN_DEVICE_DAYS - 1),
                                  token_version=0) is not None
    assert known_device.device_of(token, "owner", issued + timedelta(days=known_device.KNOWN_DEVICE_DAYS + 1),
                                  token_version=0) is None


async def test_a_known_devices_sign_in_does_not_free_the_shared_counter_for_strangers(client, owner):
    assert _login(client, PASSWORD).status_code == 200
    _lock_out_by_a_stranger(client)
    assert _login(client, PASSWORD).status_code == 200          # the owner on the known device
    client.cookies.delete(known_device.KNOWN_DEVICE_COOKIE)
    locked = _login(client, PASSWORD)                           # any browser without the cookie is still locked
    assert locked.status_code == 429 and locked.json()["detail"]["code"] == "account_login_locked"


@pytest.mark.parametrize("cookie", ["other_account", "tampered", "access_token"])
async def test_a_cookie_that_is_not_this_accounts_device_does_not_unlock_the_sign_in(client, owner, cookie):
    from src.core.security import create_access_token
    now = datetime.now(UTC)
    token = {"other_account": known_device.issue("someone-else", now),
             "tampered": known_device.issue("owner", now)[:-2] + "xx",
             "access_token": create_access_token({"sub": "1", "ver": 0})}[cookie]
    client.cookies.set(known_device.KNOWN_DEVICE_COOKIE, token, path=known_device.cookie_path())
    _lock_out_by_a_stranger(client)
    assert _login(client, PASSWORD).status_code == 429


async def test_a_failed_sign_in_marks_no_device(client, owner):
    response = _login(client, "wrong")
    assert response.status_code == 401
    assert known_device.KNOWN_DEVICE_COOKIE not in response.headers.get("set-cookie", "")


async def test_two_known_devices_have_counters_of_their_own(client, owner):
    first = known_device.issue("owner")
    second = known_device.issue("owner")
    client.cookies.set(known_device.KNOWN_DEVICE_COOKIE, first, path=known_device.cookie_path())
    for _ in range(LIMIT):
        assert _login(client, "wrong").status_code == 401
    assert _login(client, PASSWORD).status_code == 429          # the first device spent its own attempts
    client.cookies.set(known_device.KNOWN_DEVICE_COOKIE, second, path=known_device.cookie_path())
    assert _login(client, PASSWORD).status_code == 200


async def test_revoking_every_session_also_ends_the_known_devices(client, owner, db_session):
    """
    TD-32: the device cookie outlived a password change or "sign out everywhere" (token_version bumped), so a former
    intruder who once signed in kept a counter of their own next to the shared one. Now such a cookie counts as none.
    """
    from sqlalchemy import update

    assert _login(client, PASSWORD).status_code == 200          # a browser known at token_version 0
    await db_session.execute(update(User).where(User.username_key == "owner").values(token_version=1))
    await db_session.commit()                                   # what a password change does (revoke_everywhere)
    _lock_out_by_a_stranger(client)
    locked = _login(client, PASSWORD)                           # the old cookie no longer gives its own counter
    assert locked.status_code == 429 and locked.json()["detail"]["code"] == "account_login_locked"


async def test_a_cookie_from_before_the_version_claim_counts_as_version_zero():
    import jwt

    now = datetime.now(UTC)
    claims = {"typ": "known_device", "acct": "owner", "did": "d1",
              "exp": int((now + timedelta(days=1)).timestamp())}
    old = jwt.encode(claims, settings.SECRET_KEY, algorithm=settings.ALGORITHM)
    assert known_device.device_of(old, "owner", now, token_version=0) == "d1"
    assert known_device.device_of(old, "owner", now, token_version=1) is None
    fresh = known_device.issue("owner", now, token_version=2)
    assert known_device.device_of(fresh, "owner", now, token_version=2) is not None
    assert known_device.device_of(fresh, "owner", now, token_version=3) is None


async def test_the_browser_that_changed_the_password_stays_known(client, owner):
    """Review of #1022: the password change ends the other devices, but the browser that proved the new one stays known."""
    token = _login(client, PASSWORD).json()["access_token"]
    changed = client.post("/api/v1/auth/change-password", headers={"Authorization": f"Bearer {token}"},
                          json={"current_password": PASSWORD, "new_password": "another-secret-456"})
    assert changed.status_code == 200, changed.text
    assert known_device.KNOWN_DEVICE_COOKIE in changed.headers.get("set-cookie", "")
    saved = client.cookies.get(known_device.KNOWN_DEVICE_COOKIE)
    client.cookies.delete(known_device.KNOWN_DEVICE_COOKIE)
    for _ in range(LIMIT):                                      # a stranger spends the shared counter
        assert _login(client, "wrong").status_code == 401
    client.cookies.set(known_device.KNOWN_DEVICE_COOKIE, saved, path=known_device.cookie_path())
    assert _login(client, "another-secret-456").status_code == 200
