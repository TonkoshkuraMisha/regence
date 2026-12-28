# --- FILE: tests/test_auth_sessions.py ---
"""
Login sessions (task 17.5): short-lived access token + refresh token in an httpOnly cookie, renewal and revocation.
Task 36.12: every refresh rotates the token, a replaced one works only within its grace and a late replay signs the
device out; the player lists the signed-in devices and signs any of them out.
"""

import time

import pytest

from src.db import redis as redis_module
from src.services import auth_sessions

REGISTER = "/api/v1/auth/register"
LOGIN = "/api/v1/auth/login"
REFRESH = "/api/v1/auth/refresh"
LOGOUT = "/api/v1/auth/logout"
PASSWORD = "secret-test-123"


def _login(client, name: str = "Sessioner"):
    client.post(REGISTER, json={"username": name, "password": PASSWORD})
    return client.post(LOGIN, data={"username": name, "password": PASSWORD})


async def _live(token: str) -> tuple[int, int] | None:
    """(user_id, token_version) of a token that is current or within its grace; None otherwise. The tests' view of the
    store - the service itself reads records through owner_of and rotate (auth_sessions.lookup had no caller, 39.88)."""
    record = auth_sessions._parse(await redis_module.redis_client.get(auth_sessions._key(token)))
    if record is None or ("g" in record and record["g"] < time.time()):
        return None
    return record["u"], record["v"]


def _me(client, token: str):
    return client.get("/api/v1/profile/me", headers={"Authorization": f"Bearer {token}"})


def test_login_sets_an_http_only_strict_cookie_for_auth_paths_only(client):
    res = _login(client)
    assert res.status_code == 200 and res.json()["access_token"]
    cookie = res.headers["set-cookie"]
    assert cookie.startswith(f"{auth_sessions.REFRESH_COOKIE}=")
    assert "HttpOnly" in cookie and "SameSite=strict" in cookie and "Path=/api/v1/auth" in cookie
    assert "Max-Age=2592000" in cookie  # 30 days


def test_refresh_gives_a_working_access_token(client):
    _login(client)
    res = client.post(REFRESH)
    assert res.status_code == 200
    assert _me(client, res.json()["access_token"]).json()["username"] == "Sessioner"


def test_without_cookie_refresh_is_401(client):
    res = client.post(REFRESH)
    assert res.status_code == 401 and res.json()["detail"]["code"] == "not_authenticated"


def test_logout_revokes_the_session_and_clears_the_cookie(client):
    _login(client)
    res = client.post(LOGOUT)
    assert res.status_code == 204 and 'Max-Age=0' in res.headers["set-cookie"]
    assert client.post(REFRESH).status_code == 401


def test_a_logout_with_redis_down_answers_503_keeps_the_cookie_and_works_on_retry(client, monkeypatch):
    """Task 39.212: with Redis unreachable the logout deleted nothing yet answered 204 and cleared the cookie - the
    session lived on for 30 days, out of the device's reach. Now 503 and the cookie stays; the retry signs out."""
    from redis.exceptions import ConnectionError as RedisConnectionError

    from src.db import redis as redis_module

    _login(client)
    cookie = client.cookies.get(auth_sessions.REFRESH_COOKIE)
    real_get = redis_module.redis_client.get

    async def unreachable(*args, **kwargs):
        raise RedisConnectionError("Redis is restarting")

    monkeypatch.setattr(redis_module.redis_client, "get", unreachable)
    res = client.post(LOGOUT)
    assert res.status_code == 503 and res.json()["detail"]["code"] == "session_store_unavailable"
    assert "set-cookie" not in res.headers and client.cookies.get(auth_sessions.REFRESH_COOKIE) == cookie

    monkeypatch.setattr(redis_module.redis_client, "get", real_get)
    assert client.post(LOGOUT).status_code == 204
    assert client.post(REFRESH).status_code == 401


def test_a_logout_that_cannot_pin_the_device_down_answers_503(client, monkeypatch):
    """Task 39.212: another tab rotating the device's token on every attempt made revoke_session give up, and the
    logout swallowed it - 204, while the token that tab rotated in stayed alive. The logout now says it did not finish."""
    _login(client)
    old = client.cookies.get(auth_sessions.REFRESH_COOKIE)
    assert client.post(REFRESH).status_code == 200                      # another tab rotates: a new cookie
    fresh = client.cookies.get(auth_sessions.REFRESH_COOKIE)
    client.cookies.set(auth_sessions.REFRESH_COOKIE, old, path="/api/v1/auth")

    async def kept_changing(user_id, sid):
        raise auth_sessions.SessionStoreUnavailable("the device kept changing while being signed out")

    real = auth_sessions.revoke_session
    monkeypatch.setattr(auth_sessions, "revoke_session", kept_changing)
    res = client.post(LOGOUT)
    assert res.status_code == 503 and "set-cookie" not in res.headers

    # The retry still finds the session (the token's own key goes last) and signs the device out for real: the token
    # the other tab rotated in dies too, not only the replaced one.
    monkeypatch.setattr(auth_sessions, "revoke_session", real)
    assert client.post(LOGOUT).status_code == 204
    client.cookies.set(auth_sessions.REFRESH_COOKIE, fresh, path="/api/v1/auth")
    assert client.post(REFRESH).status_code == 401


def test_a_logout_after_another_tab_rotated_deletes_the_new_token_too(client):
    """The other tab's rotation points the device at a new token; signing out with the replaced one (within its grace)
    deletes the token the device holds now, not only the old key."""
    _login(client)
    old = client.cookies.get(auth_sessions.REFRESH_COOKIE)
    assert client.post(REFRESH).status_code == 200                      # another tab rotates: a new cookie
    fresh = client.cookies.get(auth_sessions.REFRESH_COOKIE)
    assert fresh != old
    client.cookies.set(auth_sessions.REFRESH_COOKIE, old, path="/api/v1/auth")
    assert client.post(LOGOUT).status_code == 204
    client.cookies.set(auth_sessions.REFRESH_COOKIE, fresh, path="/api/v1/auth")
    assert client.post(REFRESH).status_code == 401


def test_logout_everywhere_revokes_refresh_sessions(client):
    token = _login(client).json()["access_token"]
    stolen = client.cookies.get(auth_sessions.REFRESH_COOKIE)
    assert client.post("/api/v1/auth/logout-all", headers={"Authorization": f"Bearer {token}"}).status_code == 204
    client.cookies.set(auth_sessions.REFRESH_COOKIE, stolen, path="/api/v1/auth")
    assert client.post(REFRESH).status_code == 401


def test_password_change_keeps_this_client_and_drops_the_others(client):
    token = _login(client).json()["access_token"]
    other_device = client.cookies.get(auth_sessions.REFRESH_COOKIE)
    res = client.post("/api/v1/auth/change-password", headers={"Authorization": f"Bearer {token}"},
                      json={"current_password": PASSWORD, "new_password": "another-secret"})
    assert res.status_code == 200
    assert client.post(REFRESH).status_code == 200  # new cookie for this client
    client.cookies.set(auth_sessions.REFRESH_COOKIE, other_device, path="/api/v1/auth")
    assert client.post(REFRESH).status_code == 401


def test_deleted_account_cannot_refresh(client):
    token = _login(client).json()["access_token"]
    res = client.post("/api/v1/account/delete", headers={"Authorization": f"Bearer {token}"},
                      json={"password": PASSWORD})
    assert res.status_code == 200 and "delete_after" in res.json()
    assert client.post(REFRESH).status_code == 401


async def test_sessions_are_stored_as_hashes():
    token = await auth_sessions.issue(7, 3)
    assert await _live(token) == (7, 3)
    from src.db import redis as redis_module
    assert await redis_module.redis_client.get(f"{auth_sessions.REFRESH_PREFIX}{token}") is None  # not stored in plain text
    await auth_sessions.revoke(token)
    assert await _live(token) is None


def test_refresh_ignores_the_old_platform_cookie_name(client):
    """A cookie under the platform's former name (michess_refresh) is not read: the site was never deployed."""
    _login(client)
    token = client.cookies.get(auth_sessions.REFRESH_COOKIE)
    client.cookies.clear()
    client.cookies.set("michess_refresh", token, path="/api/v1/auth")
    assert client.post(REFRESH).status_code == 401


# Rotation, theft detection and the device list (task 36.12, E1).
CHROME_WINDOWS = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36"


def _cookie(client) -> str:
    return client.cookies.get(auth_sessions.REFRESH_COOKIE)


def _use(client, token: str):
    client.cookies.set(auth_sessions.REFRESH_COOKIE, token, path="/api/v1/auth")
    return client.post(REFRESH)


def test_device_codes_from_the_user_agent():
    assert auth_sessions.device_of(CHROME_WINDOWS) == ("chrome", "windows")
    assert auth_sessions.device_of("Mozilla/5.0 (iPhone; CPU iPhone OS 18_0) Version/18.0 Mobile Safari/604.1") == (
        "safari", "ios")
    assert auth_sessions.device_of("Mozilla/5.0 (X11; Linux x86_64; rv:133.0) Gecko/20100101 Firefox/133.0") == (
        "firefox", "linux")
    assert auth_sessions.device_of(None) == ("other", "other")


def test_refresh_rotates_the_token_and_a_late_replay_closes_the_device(client, monkeypatch):
    clock = [1_000_000.0]
    monkeypatch.setattr(auth_sessions.time, "time", lambda: clock[0])
    _login(client)
    first = _cookie(client)
    assert client.post(REFRESH).status_code == 200
    second = _cookie(client)
    assert second != first  # rotated
    # Another tab with the old cookie a moment later: still signed in, no new cookie (it already has the new one).
    clock[0] += auth_sessions.GRACE_S - 1
    within = _use(client, first)
    assert within.status_code == 200 and "set-cookie" not in within.headers
    # The old cookie used after the grace: someone copied it - the device is signed out, the new token too.
    clock[0] += 10
    assert _use(client, first).status_code == 401
    assert _use(client, second).status_code == 401


def test_a_device_signed_out_within_the_grace_gets_nothing_for_its_replaced_cookie(client, monkeypatch):
    """
    Cold audit 22.12 (task 39.120): a sign-out deleted only the device's current token; the replaced one kept its grace
    mark and for up to GRACE_S still bought a full access token. The grace now needs the device still signed in.
    """
    clock = [1_000_000.0]
    monkeypatch.setattr(auth_sessions.time, "time", lambda: clock[0])
    _login(client)
    replaced = _cookie(client)
    assert client.post(REFRESH).status_code == 200            # rotated: the cookie holds the new token
    assert client.post(LOGOUT).status_code == 204              # the player signs this device out
    clock[0] += 1
    assert _use(client, replaced).status_code == 401


def test_a_device_signed_out_from_the_list_within_the_grace_gets_nothing_for_its_replaced_cookie(client, monkeypatch):
    """Task 39.120: the same for a device signed out from another device's list of sessions."""
    clock = [1_000_000.0]
    monkeypatch.setattr(auth_sessions.time, "time", lambda: clock[0])
    headers = {"Authorization": f"Bearer {_login(client).json()['access_token']}"}
    this_device = _cookie(client)
    client.post(LOGIN, data={"username": "Sessioner", "password": PASSWORD})   # a second device
    replaced = _cookie(client)
    assert client.post(REFRESH).status_code == 200            # the second device rotates its token
    client.cookies.set(auth_sessions.REFRESH_COOKIE, this_device, path="/api/v1/auth")
    other = [s for s in client.get("/api/v1/auth/sessions", headers=headers).json()["sessions"] if not s["current"]]
    assert client.delete(f"/api/v1/auth/sessions/{other[0]['id']}", headers=headers).status_code == 204
    clock[0] += 1
    assert _use(client, replaced).status_code == 401


async def test_a_legacy_record_is_read_and_rotated():
    from src.db import redis as redis_module
    await redis_module.redis_client.set(auth_sessions._key("legacy"), "5:2")
    assert await _live("legacy") == (5, 2)
    user_id, version, fresh = await auth_sessions.rotate("legacy", version=2)
    assert (user_id, version) == (5, 2) and fresh
    assert await _live(fresh) == (5, 2)


def test_the_device_list_and_signing_one_out(client):
    client.headers["User-Agent"] = CHROME_WINDOWS
    token = _login(client).json()["access_token"]
    headers = {"Authorization": f"Bearer {token}"}
    this_device = _cookie(client)
    client.post(LOGIN, data={"username": "Sessioner", "password": PASSWORD})  # a second device
    other_device = _cookie(client)
    client.cookies.set(auth_sessions.REFRESH_COOKIE, this_device, path="/api/v1/auth")
    sessions = client.get("/api/v1/auth/sessions", headers=headers).json()["sessions"]
    assert len(sessions) == 2
    assert {(s["browser"], s["system"]) for s in sessions} == {("chrome", "windows")}
    current = [s for s in sessions if s["current"]]
    other = [s for s in sessions if not s["current"]]
    assert len(current) == 1 and len(other) == 1
    assert client.delete(f"/api/v1/auth/sessions/{other[0]['id']}", headers=headers).status_code == 204
    assert _use(client, other_device).status_code == 401
    assert _use(client, this_device).status_code == 200
    missing = client.delete("/api/v1/auth/sessions/nope", headers=headers)
    assert missing.status_code == 404 and missing.json()["detail"]["code"] == "session_not_found"


# --- Task 42.3: an unreachable session store is not a missing session ----------------------------------------------------

def test_a_redis_blip_on_refresh_answers_503_and_keeps_the_cookie(client, monkeypatch):
    # The access token ran out during a 2-3 s Redis restart: the refresh answered 401 and erased the cookie, signing the
    # player out for good in the middle of a game. Now 503 and the cookie stays; once Redis is back the refresh works.
    from redis.exceptions import ConnectionError as RedisConnectionError

    from src.db import redis as redis_module

    _login(client)
    cookie = client.cookies.get(auth_sessions.REFRESH_COOKIE)
    real_pipeline = redis_module.redis_client.pipeline

    def unreachable(*args, **kwargs):
        raise RedisConnectionError("Redis is restarting")

    monkeypatch.setattr(redis_module.redis_client, "pipeline", unreachable)
    res = client.post(REFRESH)
    assert res.status_code == 503 and res.json()["detail"]["code"] == "session_store_unavailable"
    assert "set-cookie" not in res.headers and client.cookies.get(auth_sessions.REFRESH_COOKIE) == cookie

    monkeypatch.setattr(redis_module.redis_client, "pipeline", real_pipeline)
    assert client.post(REFRESH).status_code == 200


def test_a_swap_that_fails_midway_leaves_the_old_token_current(client, monkeypatch):
    # The grace mark, the new token and the device are one transaction: a failure in it marks nothing, so the client's
    # retry with the old cookie is a normal refresh, not a replay taken for theft.
    from redis.exceptions import ConnectionError as RedisConnectionError

    from src.db import redis as redis_module

    _login(client)
    pipeline_class = type(redis_module.redis_client.pipeline())       # the in-memory test double's pipeline
    real_execute = pipeline_class.execute
    calls = {"n": 0}

    async def failing_once(self):
        swap = any(cmd[0] == "set" and str(cmd[1]).startswith(auth_sessions.REFRESH_PREFIX) for cmd in self.commands)
        if swap:
            calls["n"] += 1
            if calls["n"] == 1:
                raise RedisConnectionError("Redis dropped the connection")
        return await real_execute(self)

    monkeypatch.setattr(pipeline_class, "execute", failing_once)
    assert client.post(REFRESH).status_code == 503
    first = client.post(REFRESH)
    assert first.status_code == 200 and first.json()["access_token"]



async def test_a_sign_in_ends_after_its_absolute_lifetime_however_often_refreshed(monkeypatch):
    """Task 43.15: the sliding refresh lifetime let an active (or a stolen, kept-alive) session live for ever."""
    clock = [1_000_000.0]
    monkeypatch.setattr(auth_sessions.time, "time", lambda: clock[0])
    token = await auth_sessions.issue(1, 0, "Mozilla/5.0 Firefox/120.0")
    for _ in range(4):                                          # refreshed every 20 days, always within the slide
        clock[0] += 20 * 86400
        _, _, token = await auth_sessions.rotate(token, version=0)
    assert token is not None                                    # day 80: still signed in
    clock[0] += 20 * 86400                                      # day 100: past REFRESH_SESSION_MAX_DAYS (90)
    assert await auth_sessions.rotate(token, version=0) is None
    assert await auth_sessions.devices(1, None, token_version=0) == []


# --- Task 51.8: a revoked device stays gone ---------------------------------------------------------------------------

def _refresh_records() -> dict[str, dict]:
    """Every refresh-token record in the in-memory Redis double, by key."""
    import json

    from src.db import redis as redis_module
    return {key: json.loads(value) for key, value in redis_module.redis_client.kv.items()
            if key.startswith(auth_sessions.REFRESH_PREFIX)}


def _devices(client, access_token: str) -> list[dict]:
    return client.get("/api/v1/auth/sessions", headers={"Authorization": f"Bearer {access_token}"}).json()["sessions"]


def test_after_logout_everywhere_an_old_cookie_brings_no_device_back(client):
    # Before: the refresh with the old cookie rotated first (a fresh refresh key for 30 days, the device back in the list)
    # and only then compared the version and answered 401 - a phantom device the player had just signed out.
    token = _login(client).json()["access_token"]
    old_cookie = _cookie(client)
    assert client.post("/api/v1/auth/logout-all", headers={"Authorization": f"Bearer {token}"}).status_code == 204
    assert _refresh_records() == {}                                   # the listed devices' keys are erased too

    assert _use(client, old_cookie).status_code == 401
    assert _refresh_records() == {}                                   # no new refresh key was written
    client.cookies.clear()                                            # the old cookie set by hand stays in the jar
    fresh = client.post(LOGIN, data={"username": "Sessioner", "password": PASSWORD})
    sessions = _devices(client, fresh.json()["access_token"])
    assert len(sessions) == 1 and sessions[0]["current"]              # only the new sign-in


def test_after_a_password_change_an_old_cookie_brings_no_device_back(client):
    token = _login(client).json()["access_token"]
    old_cookie = _cookie(client)
    res = client.post("/api/v1/auth/change-password", headers={"Authorization": f"Bearer {token}"},
                      json={"current_password": PASSWORD, "new_password": "another-secret"})
    assert res.status_code == 200
    new_cookie, new_token = _cookie(client), res.json()["access_token"]
    kept = _refresh_records()
    assert list(kept) == [auth_sessions._key(new_cookie)]             # only this client's new session

    assert _use(client, old_cookie).status_code == 401
    assert _refresh_records() == kept                                 # the refused refresh wrote nothing
    client.cookies.set(auth_sessions.REFRESH_COOKIE, new_cookie, path="/api/v1/auth")
    sessions = _devices(client, new_token)
    assert len(sessions) == 1 and sessions[0]["current"]


async def test_a_rotation_with_a_stale_version_writes_nothing():
    from src.db import redis as redis_module
    token = await auth_sessions.issue(11, 0, None)
    before = dict(redis_module.redis_client.kv), {k: dict(v) for k, v in redis_module.redis_client.store.items()}
    assert await auth_sessions.rotate(token, None, version=1) is None
    after = dict(redis_module.redis_client.kv), {k: dict(v) for k, v in redis_module.redis_client.store.items()}
    assert after == before


async def test_the_device_list_drops_a_device_of_an_old_token_version():
    # A device whose token carries a version the player has since revoked is not signed in: it leaves the list and its
    # key goes, even if something left them behind.
    from src.db import redis as redis_module
    stale = await auth_sessions.issue(12, 0, None)
    current = await auth_sessions.issue(12, 1, None)
    listed = await auth_sessions.devices(12, current, token_version=1)
    assert [device["current"] for device in listed] == [True]
    assert await redis_module.redis_client.get(auth_sessions._key(stale)) is None
    assert len(await redis_module.redis_client.hgetall(auth_sessions._sessions_key(12))) == 1


# --- Review of #860 ---------------------------------------------------------------------------------------------------

def _user_id(client, access_token: str) -> int:
    return _me(client, access_token).json()["id"]


def test_a_redis_failure_erasing_devices_after_a_password_change_still_answers_success(client, monkeypatch):
    # The new password is committed before the devices are erased: a failure there used to answer 500 and never set the
    # new cookie, signing the player out. The version bump already refuses the old cookie.
    token = _login(client).json()["access_token"]
    old_cookie = _cookie(client)

    async def unreachable(user_id):
        raise auth_sessions.SessionStoreUnavailable("Redis is restarting")

    monkeypatch.setattr(auth_sessions, "forget_all", unreachable)
    res = client.post("/api/v1/auth/change-password", headers={"Authorization": f"Bearer {token}"},
                      json={"current_password": PASSWORD, "new_password": "another-secret"})
    assert res.status_code == 200 and res.json()["access_token"]
    new_cookie = _cookie(client)
    assert auth_sessions.REFRESH_COOKIE in res.headers["set-cookie"] and new_cookie != old_cookie
    assert _use(client, old_cookie).status_code == 401
    assert _use(client, new_cookie).status_code == 200


async def test_a_record_newer_than_the_database_read_is_refused_but_kept(client):
    # Only an older version is revoked (as in the device list); a newer one means the read lagged a commit.
    from src.db import redis as redis_module
    user_id = _user_id(client, _login(client).json()["access_token"])
    newer = await auth_sessions.issue(user_id, 5, None)
    assert _use(client, newer).status_code == 401
    assert await redis_module.redis_client.get(auth_sessions._key(newer)) is not None


def test_a_second_tab_within_the_grace_gets_an_access_token_through_the_owner_check(client):
    _login(client)
    first = _cookie(client)
    assert client.post(REFRESH).status_code == 200                    # tab 1 rotates
    second = _cookie(client)
    other_tab = _use(client, first)                                    # tab 2, a moment later, with the old cookie
    assert other_tab.status_code == 200 and other_tab.json()["access_token"]
    assert "set-cookie" not in other_tab.headers                       # the jar already holds the new one
    assert _use(client, second).status_code == 200


def test_a_redis_blip_reading_the_owner_answers_503_and_keeps_the_cookie(client, monkeypatch):
    from redis.exceptions import ConnectionError as RedisConnectionError

    from src.db import redis as redis_module

    _login(client)
    cookie = _cookie(client)
    real_get = redis_module.redis_client.get

    async def get_failing_for_sessions(name):
        if str(name).startswith(auth_sessions.REFRESH_PREFIX):
            raise RedisConnectionError("Redis is restarting")
        return await real_get(name)

    monkeypatch.setattr(redis_module.redis_client, "get", get_failing_for_sessions)
    res = client.post(REFRESH)
    assert res.status_code == 503 and res.json()["detail"]["code"] == "session_store_unavailable"
    assert "set-cookie" not in res.headers and _cookie(client) == cookie
    monkeypatch.setattr(redis_module.redis_client, "get", real_get)
    assert client.post(REFRESH).status_code == 200


async def test_a_legacy_record_refreshes_through_the_route(client):
    # A "<user_id>:<version>" record issued before rotation passes the owner check and is rotated into the JSON form.
    from src.db import redis as redis_module
    user_id = _user_id(client, _login(client).json()["access_token"])
    await redis_module.redis_client.set(auth_sessions._key("legacy-cookie"), f"{user_id}:0")
    res = _use(client, "legacy-cookie")
    assert res.status_code == 200 and res.json()["access_token"]
    rotated = res.cookies.get(auth_sessions.REFRESH_COOKIE)
    assert rotated and rotated != "legacy-cookie"
    client.cookies.clear()                                             # the jar holds the hand-set cookie too
    assert _use(client, rotated).status_code == 200


async def test_the_new_session_of_a_password_change_survives_a_racing_refresh_of_the_old_cookie():
    # Both orders of an old-cookie refresh around a password change (the version bump, forget_all, the new session):
    # the old cookie ends refused, the new session keeps working and is the only device listed.
    old = await auth_sessions.issue(21, 0, None)
    assert await auth_sessions.owner_of(old) == (21, 0)                # the refresh read the owner and version 0 ...
    await auth_sessions.forget_all(21)                                 # ... the change commits version 1 and erases
    new = await auth_sessions.issue(21, 1, None)
    assert await auth_sessions.rotate(old, None, version=0) is None    # ... the late swap finds nothing
    _, _, new = await auth_sessions.rotate(new, None, version=1)
    assert new is not None

    old = await auth_sessions.issue(22, 0, None)
    _, _, swapped = await auth_sessions.rotate(old, None, version=0)   # the old refresh swaps first ...
    await auth_sessions.forget_all(22)                                 # ... then the change erases the list
    new = await auth_sessions.issue(22, 1, None)
    assert await auth_sessions.owner_of(swapped) is None               # the swapped-in key went with the list
    assert (await auth_sessions.rotate(new, None, version=1))[2] is not None
    assert len(await auth_sessions.devices(22, None, token_version=1)) == 1


# --- Task 39.88: a bounded device list --------------------------------------------------------------------------------

def _ticking_clock(monkeypatch) -> None:
    """Each reading of the module's clock is 10 s later, so sign-ins have distinct last-use times."""
    from types import SimpleNamespace

    clock = iter(range(1_000, 100_000, 10))
    monkeypatch.setattr(auth_sessions, "time", SimpleNamespace(time=lambda: next(clock)))

async def test_a_sign_in_past_the_cap_signs_out_the_least_used_device(monkeypatch):
    """Every sign-in added a device for good; past the cap the least recently used one is signed out, not the new one."""
    from src.db import redis as redis_module

    monkeypatch.setattr(auth_sessions, "SESSION_DEVICES_MAX", 3)
    _ticking_clock(monkeypatch)
    tokens = [await auth_sessions.issue(31, 0, None) for _ in range(4)]

    assert await _live(tokens[0]) is None            # the oldest device is signed out, token and all
    assert all([await _live(token) == (31, 0) for token in tokens[1:]])
    assert len(await redis_module.redis_client.hgetall(auth_sessions._sessions_key(31))) == 3


async def test_the_device_list_reads_every_token_in_one_round_trip(monkeypatch):
    """The list made one GET per device; it reads the tokens with a single MGET."""
    from src.db import redis as redis_module

    tokens = [await auth_sessions.issue(32, 0, None) for _ in range(5)]
    redis = redis_module.redis_client
    gets: list[str] = []
    real_get = redis.get

    async def counting_get(key, *args, **kwargs):
        gets.append(key)
        return await real_get(key, *args, **kwargs)

    monkeypatch.setattr(redis, "get", counting_get)
    listed = await auth_sessions.devices(32, tokens[-1], token_version=0)
    assert len(listed) == 5 and sum(device["current"] for device in listed) == 1
    assert gets == [auth_sessions._key(tokens[-1])]                 # only the current token, to mark "this device"


async def test_a_broken_device_entry_past_the_cap_is_dropped_and_the_sign_in_works(monkeypatch):
    """Review of 39.88: an entry that is JSON but names no token raised KeyError inside the sign-in - a 500."""
    from src.db import redis as redis_module

    monkeypatch.setattr(auth_sessions, "SESSION_DEVICES_MAX", 1)
    _ticking_clock(monkeypatch)
    redis = redis_module.redis_client
    await redis.hset(auth_sessions._sessions_key(33), mapping={"broken": '{"l": 1}', "listy": "[1, 2]"})
    token = await auth_sessions.issue(33, 0, None)

    assert await _live(token) == (33, 0)
    assert len(await redis.hgetall(auth_sessions._sessions_key(33))) == 1      # only the new device is left


async def test_one_sign_in_signs_out_only_a_bounded_number_of_surplus_devices(monkeypatch):
    """Review of 39.88: a list grown before the cap is trimmed over several sign-ins, not all in one request."""
    from src.db import redis as redis_module

    _ticking_clock(monkeypatch)
    tokens = [await auth_sessions.issue(34, 0, None) for _ in range(6)]
    monkeypatch.setattr(auth_sessions, "SESSION_DEVICES_MAX", 2)
    monkeypatch.setattr(auth_sessions, "SESSION_EVICTIONS_PER_SIGN_IN", 2)
    await auth_sessions.issue(34, 0, None)

    assert len(await redis_module.redis_client.hgetall(auth_sessions._sessions_key(34))) == 5
    assert [await _live(token) for token in tokens[:2]] == [None, None]   # the two least used went


def test_a_changed_password_is_the_one_that_signs_in(client):
    """
    Cold audit 23.12.2026, task 39.140: the change answered success and stored nothing - spending the reset letters
    re-read the player under its lock (populate_existing) and, with the sessions' autoflush off, overwrote the new hash
    with the stored one. Afterwards the new password signs in and the old one is refused.
    """
    token = _login(client, "Changer").json()["access_token"]
    res = client.post("/api/v1/auth/change-password", headers={"Authorization": f"Bearer {token}"},
                      json={"current_password": PASSWORD, "new_password": "another-secret"})
    assert res.status_code == 200
    client.cookies.clear()
    assert client.post(LOGIN, data={"username": "Changer", "password": "another-secret"}).status_code == 200
    old = client.post(LOGIN, data={"username": "Changer", "password": PASSWORD})
    assert old.status_code == 401


# --- Task 39.202: a device's refreshes leave a bounded number of keys -------------------------------------------------

async def test_a_device_refreshed_again_and_again_keeps_a_bounded_number_of_refresh_keys(monkeypatch):
    """External review 27.12: every refresh left the replaced token's key for a day with no cap, so one script refreshing
    in a loop filled Redis (noeviction) and stopped every write of the site. A device now keeps at most
    REPLACED_TOKENS_KEPT replaced tokens; the one falling off is erased in the same transaction."""
    clock = [1_000_000.0]
    monkeypatch.setattr(auth_sessions.time, "time", lambda: clock[0])
    token = await auth_sessions.issue(41, 0, None)
    first = token
    for _ in range(auth_sessions.REPLACED_TOKENS_KEPT * 3):
        clock[0] += 3600                                     # an hour apart: the rotation is never throttled
        _, _, token = await auth_sessions.rotate(token, version=0)
        assert token is not None
    assert len(_refresh_records()) <= 1 + auth_sessions.REPLACED_TOKENS_KEPT
    assert await auth_sessions.owner_of(first) is None       # the oldest replaced token is gone, not kept for a day
    assert await _live(token) == (41, 0)


async def test_rapid_refreshes_of_one_device_are_throttled_and_write_no_new_keys(monkeypatch):
    """A loop of refreshes within an hour rotates at most ROTATIONS_PER_HOUR times; the rest get an access token for the
    current cookie (no new token, no new key), as a second tab does."""
    clock = [1_000_000.0]
    monkeypatch.setattr(auth_sessions.time, "time", lambda: clock[0])
    token = await auth_sessions.issue(42, 0, None)
    rotated = 0
    for _ in range(200):
        clock[0] += 1
        user_id, version, fresh = await auth_sessions.rotate(token, version=0)
        assert (user_id, version) == (42, 0)
        if fresh is not None:
            rotated += 1
            token = fresh
    assert rotated == auth_sessions.ROTATIONS_PER_HOUR
    assert len(_refresh_records()) == 1 + auth_sessions.ROTATIONS_PER_HOUR
    clock[0] += 3600                                         # an hour later the device rotates again
    assert (await auth_sessions.rotate(token, version=0))[2] is not None


async def test_a_replaced_token_still_in_the_window_used_late_closes_the_device(monkeypatch):
    """Theft detection keeps working for the replaced tokens a device still remembers."""
    clock = [1_000_000.0]
    monkeypatch.setattr(auth_sessions.time, "time", lambda: clock[0])
    stolen = await auth_sessions.issue(43, 0, None)
    token = stolen
    for _ in range(5):
        clock[0] += 3600
        _, _, token = await auth_sessions.rotate(token, version=0)
    assert await auth_sessions.rotate(stolen, version=0) is None     # replayed after its grace: theft
    assert await _live(token) is None                                # the device is signed out, the current token too
    assert _refresh_records() == {}                                  # and its replaced tokens with it


async def test_signing_out_everywhere_erases_the_replaced_tokens_too(monkeypatch):
    clock = [1_000_000.0]
    monkeypatch.setattr(auth_sessions.time, "time", lambda: clock[0])
    token = await auth_sessions.issue(44, 0, None)
    for _ in range(3):
        clock[0] += 3600
        _, _, token = await auth_sessions.rotate(token, version=0)
    await auth_sessions.forget_all(44)
    assert _refresh_records() == {}


def test_the_throttle_never_counts_past_the_remembered_tokens():
    """The throttle counts rotations from the remembered replaced tokens, so it needs at least as many of them."""
    assert auth_sessions.ROTATIONS_PER_HOUR <= auth_sessions.REPLACED_TOKENS_KEPT
    # A thief rotating as fast as allowed cannot push the victim's cookie out of memory within a day (review of 39.202).
    assert auth_sessions.REPLACED_TOKENS_KEPT / auth_sessions.ROTATIONS_PER_HOUR * 3600 >= \
        auth_sessions.OLD_TOKEN_MEMORY_S


def test_a_throttled_refresh_through_the_route_answers_an_access_token_and_keeps_the_cookie(client, monkeypatch):
    clock = [1_000_000.0]
    monkeypatch.setattr(auth_sessions.time, "time", lambda: clock[0])
    _login(client)
    for _ in range(auth_sessions.ROTATIONS_PER_HOUR):
        clock[0] += auth_sessions.GRACE_S + 1                 # past each grace: every refresh uses the current cookie
        assert "set-cookie" in client.post(REFRESH).headers
    clock[0] += auth_sessions.GRACE_S + 1
    throttled = client.post(REFRESH)
    assert throttled.status_code == 200 and "set-cookie" not in throttled.headers
    assert _me(client, throttled.json()["access_token"]).json()["username"] == "Sessioner"


async def test_a_sign_in_past_its_absolute_lifetime_erases_its_replaced_tokens(monkeypatch):
    clock = [1_000_000.0]
    monkeypatch.setattr(auth_sessions.time, "time", lambda: clock[0])
    token = await auth_sessions.issue(45, 0, None)
    for _ in range(3):
        clock[0] += 3600
        _, _, token = await auth_sessions.rotate(token, version=0)
    clock[0] += (auth_sessions.settings.REFRESH_SESSION_MAX_DAYS + 1) * 86400
    assert await auth_sessions.rotate(token, version=0) is None
    assert _refresh_records() == {}


@pytest.mark.parametrize("stored, parsed", [
    ('{"u": 7, "v": 2, "s": "a"}', {"u": 7, "v": 2, "s": "a"}),
    ('{"u": 7, "v": "2", "s": "a"}', None),       # a version of another type: never compared, never a TypeError
    ('{"u": 7, "s": "a"}', None),
    ('{"u": true, "v": 2, "s": "a"}', None),       # bool is an int subclass, not a player id
    ('{"u": 7, "v": 2, "s": "a", "g": 99}', {"u": 7, "v": 2, "s": "a", "g": 99}),
    ('{"u": 7, "v": 2, "s": "a", "g": "99"}', None),   # a grace deadline is compared with now
    ("7:2", {"u": 7, "v": 2, "s": None}),
])
def test_a_token_record_needs_an_integer_player_and_version(stored, parsed):
    """Task 39.212: _parse checked only "u"; a "v" of another type reached `record["v"] < token_version` (a 500) or
    an equality that never holds."""
    assert auth_sessions._parse(stored) == parsed


def test_a_revoked_refresh_token_is_refused_even_when_its_erase_fails(client, monkeypatch):
    """Review of 39.212: a token of an older version is refused before anything is written; a Redis error while erasing
    it must not turn the known refusal into a 503 the client keeps retrying."""
    _login(client)
    real_owner = auth_sessions.owner_of

    async def older(token):
        found = await real_owner(token)
        return (found[0], found[1] - 1) if found else None

    async def store_down(token):
        raise auth_sessions.SessionStoreUnavailable("the session store is down")

    monkeypatch.setattr(auth_sessions, "owner_of", older)
    monkeypatch.setattr(auth_sessions, "revoke", store_down)
    assert client.post(REFRESH).status_code == 401
