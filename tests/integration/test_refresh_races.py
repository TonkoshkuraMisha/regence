# --- FILE: tests/integration/test_refresh_races.py ---
"""
Task 42.10 on a real Redis: a refresh that runs while the same device is signed out. Before, the rotation's SET ... GET
recreated the just-deleted token key and handed the revoked device a fresh access token (and 60 s of refreshes); the swap
is now one WATCH/MULTI transaction, so the revoke wins.
"""

import os

import pytest

from src.services import auth_sessions

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(not os.getenv("TEST_REDIS_URL"), reason="TEST_REDIS_URL not set (real Redis required)"),
]


async def test_a_refresh_racing_a_sign_out_does_not_bring_the_session_back(real_redis, monkeypatch):
    token = await auth_sessions.issue(7, 0, "Mozilla/5.0 (Windows NT 10.0) Firefox/130.0")
    sid = next(iter(await real_redis.hgetall(auth_sessions._sessions_key(7))))
    real_pipeline = real_redis.pipeline

    revoked: list[bool] = []

    def pipeline_that_lets_a_revoke_in(*args, **kwargs):
        pipe = real_pipeline(*args, **kwargs)
        real_hget = pipe.hget

        async def hget_then_revoke(*a, **k):
            value = await real_hget(*a, **k)
            if not revoked:                                   # once, inside the refresh only
                monkeypatch.setattr(real_redis, "pipeline", real_pipeline)
                revoked.append(await auth_sessions.revoke_session(7, sid))   # the player signs this device out now
            return value

        pipe.hget = hget_then_revoke
        return pipe

    monkeypatch.setattr(real_redis, "pipeline", pipeline_that_lets_a_revoke_in)
    assert await auth_sessions.rotate(token, None, version=0) is None
    assert revoked == [True]
    monkeypatch.setattr(real_redis, "pipeline", real_pipeline)
    assert await real_redis.exists(auth_sessions._key(token)) == 0        # not recreated
    assert await auth_sessions.rotate(token, None, version=0) is None
    assert await real_redis.hgetall(auth_sessions._sessions_key(7)) == {}


async def test_two_tabs_refreshing_at_once_rotate_once(real_redis):
    # Invariant of 36.12 on the new transaction: of two tabs sharing the cookie one rotates, the other gets the grace
    # answer - no theft detection, exactly one new token, the device points to it.
    import asyncio

    token = await auth_sessions.issue(8, 0, None)
    first, second = await asyncio.gather(auth_sessions.rotate(token, None, version=0),
                                         auth_sessions.rotate(token, None, version=0))
    fresh = [r[2] for r in (first, second) if r is not None and r[2] is not None]
    assert len(fresh) == 1 and None in (first[2], second[2])
    device = next(iter((await real_redis.hgetall(auth_sessions._sessions_key(8))).values()))
    assert auth_sessions._key(fresh[0]) in device
    assert await auth_sessions.rotate(fresh[0], None, version=0) is not None              # the new one keeps working


async def test_a_sign_out_racing_a_refresh_never_leaves_the_new_token_alive(real_redis, monkeypatch):
    # Review of 42.10: revoke_session read the device entry (old key), a refresh rotated, then the revoke deleted the old
    # key - the new token stayed alive for a device no longer listed. Now the revoke retries on the moved entry.
    token = await auth_sessions.issue(9, 0, None)
    sid = next(iter(await real_redis.hgetall(auth_sessions._sessions_key(9))))
    real_pipeline = real_redis.pipeline
    rotated: list[str] = []

    def pipeline_with_a_refresh_inside(*args, **kwargs):
        pipe = real_pipeline(*args, **kwargs)
        real_hget = pipe.hget

        async def hget_then_refresh(name, key):
            value = await real_hget(name, key)
            if name == auth_sessions._sessions_key(9) and not rotated:     # only inside the revoke
                monkeypatch.setattr(real_redis, "pipeline", real_pipeline)
                rotated.append((await auth_sessions.rotate(token, None, version=0))[2])
            return value

        pipe.hget = hget_then_refresh
        return pipe

    monkeypatch.setattr(real_redis, "pipeline", pipeline_with_a_refresh_inside)
    assert await auth_sessions.revoke_session(9, sid) is True
    assert rotated and rotated[0] is not None
    assert await real_redis.exists(auth_sessions._key(rotated[0])) == 0          # the new token is gone too
    assert await auth_sessions.rotate(rotated[0], None, version=0) is None


async def test_signing_out_everywhere_racing_a_refresh_leaves_no_refresh_key(real_redis, monkeypatch):
    # Task 51.8: "log out everywhere" erased only the device list, so every refresh key lived on for 30 days and a refresh
    # put the device back. Now the erase takes the listed keys too, in one WATCH/MULTI: a refresh that rotates between
    # its read and its write makes it read again and erase the new key as well.
    token = await auth_sessions.issue(10, 0, None)
    other = await auth_sessions.issue(10, 0, None)
    real_pipeline = real_redis.pipeline
    rotated: list[str] = []

    def pipeline_with_a_refresh_inside(*args, **kwargs):
        pipe = real_pipeline(*args, **kwargs)
        real_hgetall = pipe.hgetall

        async def hgetall_then_refresh(name):
            value = await real_hgetall(name)
            if name == auth_sessions._sessions_key(10) and not rotated:      # only inside the erase
                monkeypatch.setattr(real_redis, "pipeline", real_pipeline)
                rotated.append((await auth_sessions.rotate(token, None, version=0))[2])
            return value

        pipe.hgetall = hgetall_then_refresh
        return pipe

    monkeypatch.setattr(real_redis, "pipeline", pipeline_with_a_refresh_inside)
    await auth_sessions.forget_all(10)
    assert rotated and rotated[0] is not None
    for gone in (rotated[0], other):
        assert await real_redis.exists(auth_sessions._key(gone)) == 0
    assert await real_redis.exists(auth_sessions._sessions_key(10)) == 0
    assert await auth_sessions.rotate(rotated[0], None, version=0) is None
    assert await auth_sessions.devices(10, None, token_version=1) == []


async def test_a_refresh_of_a_stale_version_writes_nothing_on_real_redis(real_redis):
    # The version check runs before the MULTI: a record of a revoked version leaves Redis exactly as it was.
    token = await auth_sessions.issue(11, 0, None)
    before = sorted(await real_redis.keys("*"))
    assert await auth_sessions.rotate(token, None, version=1) is None
    assert sorted(await real_redis.keys("*")) == before
    assert len(await real_redis.hgetall(auth_sessions._sessions_key(11))) == 1


async def test_a_replaced_token_of_a_signed_out_device_gets_nothing_within_its_grace(real_redis):
    # Task 39.120 on a real Redis: the grace answers a second tab only while the device is still in the player's list.
    token = await auth_sessions.issue(9, 0, None)
    rotated = await auth_sessions.rotate(token, None, version=0)
    assert rotated is not None and rotated[2]
    assert await auth_sessions.rotate(token, None, version=0) == (9, 0, None)     # a second tab: the grace answer
    sid = next(iter(await real_redis.hgetall(auth_sessions._sessions_key(9))))
    assert await auth_sessions.revoke_session(9, sid) is True
    assert await auth_sessions.rotate(token, None, version=0) is None


async def test_a_device_refreshed_many_times_keeps_a_bounded_number_of_keys_on_real_redis(real_redis, monkeypatch):
    """Task 39.202 on a real Redis: the forgotten replaced token is erased inside the rotation's MULTI, so a device's
    refresh keys stay at most 1 + REPLACED_TOKENS_KEPT however long it refreshes."""
    clock = [1_000_000.0]
    monkeypatch.setattr(auth_sessions.time, "time", lambda: clock[0])
    token = first = await auth_sessions.issue(9, 0, None)
    for _ in range(auth_sessions.REPLACED_TOKENS_KEPT + 10):
        clock[0] += 3600
        _, _, token = await auth_sessions.rotate(token, None, version=0)
    keys = [key async for key in real_redis.scan_iter(match=f"{auth_sessions.REFRESH_PREFIX}*")]
    assert len(keys) == 1 + auth_sessions.REPLACED_TOKENS_KEPT
    assert await real_redis.exists(auth_sessions._key(first)) == 0
    await auth_sessions.forget_all(9)
    assert [key async for key in real_redis.scan_iter(match=f"{auth_sessions.REFRESH_PREFIX}*")] == []
