# --- FILE: tests/test_auth_hardening.py ---
"""
Login and registration: attempt limits (password guessing), username rules,
uniqueness and case-insensitive login, reserved names.
"""

import pytest
from sqlalchemy import select

from src.core import security
from src.core.config import settings
from src.models.user import User

REGISTER = "/api/v1/auth/register"
LOGIN = "/api/v1/auth/login"
PASSWORD = "secret-test-123"


def _register(client, username: str, password: str = PASSWORD):
    return client.post(REGISTER, json={"username": username, "password": password})


def _login(client, username: str, password: str = PASSWORD):
    return client.post(LOGIN, data={"username": username, "password": password})


# --- Username ----------------------------------------------------------------------

def test_register_response_hides_trust_factor(client):
    res = _register(client, "Misha")
    assert res.status_code == 201
    body = res.json()
    assert body["username"] == "Misha"
    assert "trust_factor" not in body


@pytest.mark.parametrize("name", [
    "ab",                  # shorter than 3 characters
    "a" * 31,              # longer than 30
    "Misha K",             # space
    " Misha",              # leading space
    "Мorphy",              # Cyrillic "М" + Latin letters: spoofs a bot/player name
    "misha​",         # invisible character
    "misha!",
    "12345",               # no letters at all
    "--__--",
])
def test_invalid_usernames_are_rejected(client, name):
    assert _register(client, name).status_code == 422


@pytest.mark.parametrize("name", ["Misha_K", "misha-2006", "Петро", "їжак_1"])
def test_valid_usernames_are_accepted(client, name):
    assert _register(client, name).status_code == 201


# ("me" is shorter than three characters, so the length rule already rejects it.)
@pytest.mark.parametrize("name", ["games", "Leaderboard", "ADMIN", "morphy", "Steinitz", "Capablanca"])
def test_reserved_usernames_are_rejected(client, name):
    res = _register(client, name)
    assert res.status_code == 400
    assert res.json()["detail"]["code"] == "username_reserved"


@pytest.mark.parametrize("first, second", [("Misha", "misha"), ("Петро", "петро"), ("їжак", "ЇЖАК")])
def test_usernames_are_unique_regardless_of_case(client, first, second):
    assert _register(client, first).status_code == 201
    res = _register(client, second)
    assert res.status_code == 400
    assert res.json()["detail"]["code"] == "username_taken"


async def test_registered_user_gets_username_key(client, db_session):
    assert _register(client, "Петро").status_code == 201
    user = (await db_session.execute(select(User).where(User.username == "Петро"))).scalars().one()
    assert user.username_key == "петро"


# --- Login ----------------------------------------------------------------------------------

def test_login_is_case_insensitive_and_opens_the_canonical_account(client):
    assert _register(client, "Misha").status_code == 201
    res = _login(client, "mISHA")
    assert res.status_code == 200
    me = client.get("/api/v1/profile/me", headers={"Authorization": f"Bearer {res.json()['access_token']}"})
    assert me.json()["username"] == "Misha"


def test_unknown_user_still_runs_password_check(client, monkeypatch):
    """The response for a non-existent account must not be faster: timing would reveal whether it exists."""
    checked: list[str] = []

    def spy_verify(plain, hashed):
        checked.append(hashed)
        return False

    monkeypatch.setattr(security, "verify_password", spy_verify)
    assert _login(client, "nobody_here").status_code == 401
    assert checked == [security.DUMMY_PASSWORD_HASH]


def test_failed_logins_lock_the_account_temporarily(client, monkeypatch, freeze_rate_limit_window):
    monkeypatch.setattr(settings, "RATE_LIMIT_LOGIN_FAILURES_PER_ACCOUNT", 3)
    assert _register(client, "victim").status_code == 201
    assert _register(client, "bystander").status_code == 201

    for _ in range(3):
        assert _login(client, "victim", "wrong-password").status_code == 401

    # Even the correct password is not checked until the window expires: guessing is stopped.
    locked = _login(client, "VICTIM")
    assert locked.status_code == 429
    assert int(locked.headers["Retry-After"]) > 0

    assert _login(client, "bystander").status_code == 200  # other accounts are not affected


def test_successful_logins_do_not_count_as_failures(client, monkeypatch):
    monkeypatch.setattr(settings, "RATE_LIMIT_LOGIN_FAILURES_PER_ACCOUNT", 2)
    assert _register(client, "regular").status_code == 201
    for _ in range(5):
        assert _login(client, "regular").status_code == 200


def test_login_attempts_are_limited_per_ip(client, monkeypatch, freeze_rate_limit_window):
    monkeypatch.setattr(settings, "RATE_LIMIT_LOGIN_PER_IP", 3)
    for i in range(3):
        assert _login(client, f"spray_{i}", "guess").status_code == 401
    assert _login(client, "spray_4", "guess").status_code == 429


def test_registrations_are_limited_per_ip(client, monkeypatch, freeze_rate_limit_window):
    monkeypatch.setattr(settings, "RATE_LIMIT_REGISTER_PER_IP", 2)
    assert _register(client, "first_one").status_code == 201
    assert _register(client, "second_one").status_code == 201
    assert _register(client, "third_one").status_code == 429


async def test_an_attempt_counted_while_redis_was_down_is_given_back_in_the_process(monkeypatch):
    """Review of #540: counted in the in-process fallback, it is given back there - never as a -1 in a recovered Redis."""
    from src.api import rate_limit
    from src.db import redis as redis_module

    class DownThenUp:
        def __init__(self):
            self.down = True
            self.calls: list[str] = []

        async def set(self, *args, **kwargs):
            if self.down:
                raise ConnectionError("redis down")
            self.calls.append("set")

        async def incr(self, *args, **kwargs):
            raise ConnectionError("redis down")

        async def decr(self, *args, **kwargs):
            self.calls.append("decr")

    flaky = DownThenUp()
    monkeypatch.setattr(redis_module, "redis_client", flaky)
    rate_limit._local.clear()
    guard = rate_limit.FailedAttemptGuard("login_failures", "account:flaky", 5, 900, "account_login_locked")
    async with guard:
        flaky.down = False  # Redis is back before the check ends
    assert flaky.calls == []
    assert rate_limit._local.get(guard._key) == 0


@pytest.mark.parametrize("path", ["/tournaments", "/tournaments/career", "/profile/me"])
def test_a_request_without_a_token_gets_the_coded_refusal(client, path):
    """No Authorization header at all: the same coded 401 as a bad token, not the security scheme's bare English text
    (a signed-out visitor saw "Not authenticated" on the tournaments page)."""
    answer = client.get(f"{settings.API_V1_STR}{path}")
    assert answer.status_code == 401
    assert answer.json()["detail"]["code"] == "not_authenticated"
    assert answer.headers["www-authenticate"] == "Bearer"


def test_a_bad_token_and_no_token_are_refused_alike(client):
    bad = client.get(f"{settings.API_V1_STR}/profile/me", headers={"Authorization": "Bearer nonsense"})
    none = client.get(f"{settings.API_V1_STR}/profile/me")
    assert (bad.status_code, bad.json()["detail"]["code"]) == (none.status_code, none.json()["detail"]["code"])


@pytest.mark.parametrize("header", ["Basic eDp5", "Bearer ", "Bearer"])
def test_a_malformed_authorization_header_gets_the_coded_refusal(client, header):
    """Not a bearer token at all (another scheme, an empty token): the scheme yields no token, the answer is the coded 401."""
    answer = client.get(f"{settings.API_V1_STR}/profile/me", headers={"Authorization": header})
    assert (answer.status_code, answer.json()["detail"]["code"]) == (401, "not_authenticated")


def test_an_over_long_name_at_sign_in_is_a_wrong_name_and_leaves_no_long_key(client, monkeypatch):
    """
    Task 39.86: the sign-in form did not bound the name, and the per-account limiter put it whole into a Redis key that
    lived 15 minutes - a 1 MB name, a 1 MB key per request. Now such a name is a wrong name, refused before any key.
    """
    from src.api import rate_limit

    keys: list[str] = []
    real = rate_limit._count_in_window

    async def spy(redis_client, key, window_s):
        keys.append(key)
        return await real(redis_client, key, window_s)

    monkeypatch.setattr(rate_limit, "_count_in_window", spy)
    answer = _login(client, "x" * 100_000)
    assert answer.status_code == 401 and answer.json()["detail"]["code"] == "login_failed"
    assert keys and all(":ip:" in key for key in keys)   # the per-address counts only, no account key


def test_a_long_identity_is_kept_in_a_limiter_key_as_its_hash():
    """Task 39.86, the class: whatever identity a caller passes, the limiter's key stays bounded."""
    from src.api.rate_limit import IDENTITY_KEY_MAX, limit_key

    assert limit_key("login", "ip:10.0.0.1", 7) == "ratelimit:login:ip:10.0.0.1:7"
    long_key = limit_key("login", "account:" + "y" * 1_000_000, 7)
    assert len(long_key) < IDENTITY_KEY_MAX and long_key.startswith("ratelimit:login:sha256:")
    assert long_key != limit_key("login", "account:" + "y" * 999_999, 7)


async def test_a_name_as_long_as_the_column_still_signs_in_one_longer_is_a_wrong_name(client, db_session):
    """
    Review of 39.86: the bound is the width of users.username, not the registration cap - accounts registered before the
    cap was lowered (or grown by NFKC) have longer names and must still sign in.
    """
    from src.api.auth import LOGIN_NAME_MAX_LENGTH
    from src.schemas.user import USERNAME_MAX_LENGTH, username_key

    name = "l" * LOGIN_NAME_MAX_LENGTH
    assert LOGIN_NAME_MAX_LENGTH > USERNAME_MAX_LENGTH
    db_session.add(User(username=name, username_key=username_key(name),
                        hashed_password=security.get_password_hash(PASSWORD)))
    await db_session.commit()
    assert _login(client, name).status_code == 200
    too_long = _login(client, name + "l")
    assert too_long.status_code == 401 and too_long.json()["detail"]["code"] == "login_failed"


def test_ipv6_addresses_are_counted_by_their_slash_64_network():
    """External review 27.12 (task 39.215): an IPv6 client owns a whole /64, so per address no limit applied to them."""
    from starlette.requests import Request

    from src.api.rate_limit import limit_address

    def at(host: str | None) -> str:
        return limit_address(Request({"type": "http", "headers": [], "method": "GET", "path": "/",
                                      "client": (host, 1) if host else None}))

    assert at("2001:db8:1:2::1") == at("2001:db8:1:2:ffff:ffff:ffff:ffff") == "2001:db8:1:2::/64"
    assert at("2001:db8:1:3::1") != at("2001:db8:1:2::1")
    assert at("203.0.113.9") == "203.0.113.9"
    assert at("::ffff:203.0.113.9") == "203.0.113.9"            # an IPv4 client seen through an IPv6 socket
    assert at(None) == "unknown"


async def test_two_addresses_of_one_ipv6_network_share_the_login_limit(monkeypatch, freeze_rate_limit_window):
    """Task 39.215, the client's real path: logins from two addresses of one /64 count against one limit; another /64
    has its own."""
    from httpx import ASGITransport, AsyncClient

    from src.main import app

    monkeypatch.setattr(settings, "RATE_LIMIT_LOGIN_PER_IP", 1)

    async def login_from(host: str) -> int:
        transport = ASGITransport(app=app, client=(host, 4321))
        async with AsyncClient(transport=transport, base_url="http://test") as http:
            response = await http.post(LOGIN, data={"username": "nobody_here", "password": "guess"})
            return response.status_code

    assert await login_from("2001:db8:7:7::1") == 401
    assert await login_from("2001:db8:7:7::beef") == 429          # the same network: the limit is spent
    assert await login_from("2001:db8:7:8::1") == 401             # another network
