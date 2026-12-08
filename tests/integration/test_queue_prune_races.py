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



async def test_a_real_join_racing_a_prune_stays_in_the_lobby(pg, real_redis, monkeypatch):
    # Review of 42.5: join_queue wrote SADD active_queues before ZADD queue - a prune landing between them saw an empty
    # queue, removed it, and the player's challenge was then never listed. A prune runs before each of join's two writes.
    from src.models.user import User

    async with pg() as db:
        user = User(username="race_joiner", hashed_password="pw")
        db.add(user)
        await db.commit()
        user_id = user.id
    queue = "queue:61000:0"
    real_zadd, real_sadd = real_redis.zadd, real_redis.sadd

    async def zadd_after_a_prune(name, mapping, *args, **kwargs):
        if name == queue:
            await matchmaker._prune_queue(queue)
        return await real_zadd(name, mapping, *args, **kwargs)

    async def sadd_after_a_prune(name, *values):
        if name == "active_queues" and queue in values:
            await matchmaker._prune_queue(queue)
        return await real_sadd(name, *values)

    monkeypatch.setattr(real_redis, "zadd", zadd_after_a_prune)
    monkeypatch.setattr(real_redis, "sadd", sadd_after_a_prune)
    async with pg() as db:
        await matchmaker.join_queue(user_id, "race_joiner", 1500, 61_000, 0, db=db)
    monkeypatch.setattr(real_redis, "zadd", real_zadd)
    monkeypatch.setattr(real_redis, "sadd", real_sadd)

    assert await real_redis.sismember("active_queues", queue)
    assert user_id in {row["user_id"] for row in await matchmaker.get_queue_players()}
