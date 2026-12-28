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


async def test_a_join_rewriting_a_ghost_while_it_is_dropped_keeps_its_fresh_entry(real_redis, monkeypatch):
    """Task 39.220 on a real Redis: the prune drops a ghost (an entry whose challenge row names another queue) under
    WATCH on the row. A join that publishes into the ghost's queue between the drop's read and its removal rewrites the
    row; the removal aborts and the fresh challenge stays listed."""
    queue = "queue:1800000:0"
    await real_redis.zadd(queue, {"78": 1500})
    await real_redis.hset("queue:prefs:78", mapping={"user_id": "78", "rating": "1500", "base_time_ms": "60000",
                                                     "increment_ms": "0", "rated": "1"})
    real_pipeline = real_redis.pipeline

    def pipeline_with_a_join_inside(*args, **kwargs):
        pipe = real_pipeline(*args, **kwargs)
        real_hgetall = pipe.hgetall

        async def hgetall_then_join(name):
            row = await real_hgetall(name)                        # still the ghost: the drop is about to remove it...
            await real_redis.hset(name, mapping={"base_time_ms": "1800000"})   # ...when the player publishes there
            return row

        pipe.hgetall = hgetall_then_join
        return pipe

    monkeypatch.setattr(real_redis, "pipeline", pipeline_with_a_join_inside)
    await matchmaker._drop_stray_entry(queue, 78)
    monkeypatch.setattr(real_redis, "pipeline", real_pipeline)
    assert await real_redis.zrange(queue, 0, -1) == ["78"]

    await real_redis.hset("queue:prefs:78", mapping={"base_time_ms": "60000"})          # a ghost again, nobody racing
    await matchmaker._drop_stray_entry(queue, 78)
    assert await real_redis.zrange(queue, 0, -1) == []


async def test_a_challenge_republished_inside_the_take_is_not_deleted(real_redis, monkeypatch):
    """Task 39.221 on a real Redis: the take compares the row's published_at and deletes it in one WATCH/MULTI. A second
    tab republishing between the comparison and the delete aborts the take; the new challenge stays."""
    from src.db.redis import delete_hash_if_field_equal

    await real_redis.hset("queue:prefs:79", mapping={"user_id": "79", "published_at": "1"})
    real_pipeline = real_redis.pipeline

    def pipeline_with_a_republish_inside(*args, **kwargs):
        pipe = real_pipeline(*args, **kwargs)
        real_hget = pipe.hget

        async def hget_then_republish(name, field):
            value = await real_hget(name, field)                 # the row read: the take is about to delete it...
            if value == "1":
                await real_redis.hset(name, mapping={"published_at": "2"})   # ...when the player republishes
            return value

        pipe.hget = hget_then_republish
        return pipe

    monkeypatch.setattr(real_redis, "pipeline", pipeline_with_a_republish_inside)
    assert not await delete_hash_if_field_equal(real_redis, "queue:prefs:79", "published_at", "1")
    monkeypatch.setattr(real_redis, "pipeline", real_pipeline)
    assert await real_redis.hget("queue:prefs:79", "published_at") == "2"
