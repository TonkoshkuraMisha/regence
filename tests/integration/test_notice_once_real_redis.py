"""
A scheduled notice is claimed once per player and period on a real Redis (task 39.72): two runs claiming at the same
moment get exactly one claim (SET NX), which the in-memory mock cannot prove.
"""
import asyncio
import os

import pytest

from src.services import notifications

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(not os.getenv("TEST_REDIS_URL"), reason="TEST_REDIS_URL not set (real Redis required)"),
]


async def test_two_runs_claiming_at_once_get_one_claim(real_redis):
    claims = await asyncio.gather(*(notifications.claim_once("workout_reminder", "2026-12-15", 7) for _ in range(8)))
    assert sorted(claims) == [False] * 7 + [True]
    assert await notifications.claim_once("workout_reminder", "2026-12-16", 7)       # the next period is free again
    ttl = await real_redis.ttl("notified:workout_reminder:2026-12-15:7")
    assert 0 < ttl <= notifications.ONCE_MARKER_TTL_S
