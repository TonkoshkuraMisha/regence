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

    def pipeline_that_lets_a_revoke_in(*args, **kwargs):
        pipe = real_pipeline(*args, **kwargs)
        real_hget = pipe.hget

        async def hget_then_revoke(*a, **k):
            value = await real_hget(*a, **k)
            await auth_sessions.revoke_session(7, sid)        # the player signs this device out right now
            return value

        pipe.hget = hget_then_revoke
        return pipe

    monkeypatch.setattr(real_redis, "pipeline", pipeline_that_lets_a_revoke_in)
    assert await auth_sessions.rotate(token, None) is None
    monkeypatch.setattr(real_redis, "pipeline", real_pipeline)
    assert await real_redis.exists(auth_sessions._key(token)) == 0        # not recreated
    assert await auth_sessions.rotate(token, None) is None
    assert await real_redis.hgetall(auth_sessions._sessions_key(7)) == {}
