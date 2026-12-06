"""
The house bots' leadership on a real Redis (task 41.36): of several API processes asking at the same moment exactly one
plays the bots, its holder keeps the key by renewing it, and when the holder is gone the key expires and another process
takes it (the in-memory test double ignores expiries, so this runs on a real Redis).
"""

import asyncio
import os

import pytest

from src.services import house_bots

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(not os.getenv("TEST_REDIS_URL"), reason="TEST_REDIS_URL not set (real Redis required)"),
]


async def test_one_process_leads_and_another_takes_over_when_it_is_gone(real_redis, monkeypatch):
    await real_redis.delete(house_bots.HOUSE_BOTS_LEADER_KEY)
    monkeypatch.setattr(house_bots, "LEADER_TTL_MS", 500)
    runners = [house_bots.HouseBotRunner(worker_id=f"api-{i}") for i in range(4)]

    answers = await asyncio.gather(*(runner.lead() for runner in runners))
    assert answers.count(True) == 1
    leader = runners[answers.index(True)]
    assert await leader.lead()                                    # the holder renews its key
    assert not any([await runner.lead() for runner in runners if runner is not leader])

    await asyncio.sleep(0.7)                                      # the holder stopped renewing: the key expires
    successor = next(runner for runner in runners if runner is not leader)
    assert await successor.lead()
    assert not await leader.lead()
    await real_redis.delete(house_bots.HOUSE_BOTS_LEADER_KEY)
