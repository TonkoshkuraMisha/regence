# --- FILE: tests/integration/test_queue_prune_races.py ---
"""
Task 42.5 on a real Redis: an empty queue leaves active_queues under WATCH, so a challenge published into it at the same
moment keeps it listed - a waiting player is never hidden from the lobby by the cleanup.
"""

import os

import pytest

from src.services.matchmaker import matchmaker

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(not os.getenv("TEST_REDIS_URL"), reason="TEST_REDIS_URL not set (real Redis required)"),
]


async def test_a_challenge_published_during_the_prune_keeps_its_queue(real_redis, monkeypatch):
    queue = "queue:60000:0"
    await real_redis.sadd("active_queues", queue)
    real_pipeline = real_redis.pipeline

    def pipeline_with_a_join_inside(*args, **kwargs):
        pipe = real_pipeline(*args, **kwargs)
        real_zcard = pipe.zcard

        async def zcard_then_join(name):
            count = await real_zcard(name)                       # empty: the prune is about to remove it...
            await real_redis.zadd(queue, {"77": 1500})            # ...when a player publishes a challenge into it
            await real_redis.sadd("active_queues", queue)
            return count

        pipe.zcard = zcard_then_join
        return pipe

    monkeypatch.setattr(real_redis, "pipeline", pipeline_with_a_join_inside)
    await matchmaker._prune_queue(queue)
    assert await real_redis.sismember("active_queues", queue)        # still listed: the player stays visible


async def test_an_empty_queue_is_pruned(real_redis):
    await real_redis.sadd("active_queues", "queue:60001:0")
    await matchmaker._prune_queue("queue:60001:0")
    assert not await real_redis.sismember("active_queues", "queue:60001:0")
