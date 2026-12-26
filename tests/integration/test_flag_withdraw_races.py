# --- FILE: tests/integration/test_flag_withdraw_races.py ---
"""
Task 39.189 on a real Redis (CLAUDE.md 5.3): the fair-play flag withdraws a player's rated lobby challenge while the
player replaces it with a casual one. However the two interleave, the casual challenge stays: the withdrawal reads and
removes the rated challenge in one transaction under WATCH, so a challenge changed in between is read again. The worst
interleaving - the replacement landing between the read and the removal - is forced deterministically (a timer sweep
cannot hit a window of a few Redis round trips reliably), and the plain race of the two is run as well.
"""

import asyncio
import os

import pytest

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(not os.getenv("TEST_REDIS_URL"), reason="TEST_REDIS_URL not set (real Redis required)"),
]

ROUNDS = 20
PLAYER = 5301
PREFS_KEY = f"queue:prefs:{PLAYER}"


def _prefs(rated: bool) -> dict[str, str]:
    return {"user_id": str(PLAYER), "username": "flagged", "rating": "1500", "min_rating": "1300",
            "max_rating": "1700", "base_time_ms": "180000", "increment_ms": "0", "rated": "1" if rated else "0",
            "provisional": "0", "published_at": "0"}


async def _publish(real_redis, rated: bool) -> None:
    """A challenge as join_queue writes it: the queue's row, its listing, then the settings."""
    from src.services.matchmaker import _queue_name

    queue = _queue_name(180000, 0, rated)
    await real_redis.zadd(queue, {str(PLAYER): 1500})
    await real_redis.sadd("active_queues", queue)
    await real_redis.hset(PREFS_KEY, mapping=_prefs(rated))


async def _replace_with_casual(real_redis) -> None:
    """The player cancels the rated challenge and publishes a casual one (join_queue: leave_queue, then the writes)."""
    from src.services.matchmaker import matchmaker

    await matchmaker.leave_queue(PLAYER)
    await _publish(real_redis, rated=False)


async def _listed(real_redis) -> list[bool]:
    """Whether each lobby row of the player is rated."""
    from src.services.matchmaker import matchmaker

    return [bool(p.get("rated")) for p in await matchmaker.get_queue_players() if int(p["user_id"]) == PLAYER]


async def test_a_casual_challenge_published_inside_the_withdrawal_stays(real_redis, monkeypatch):
    from src.services.matchmaker import matchmaker

    await _publish(real_redis, rated=True)
    replaced = False

    def replacing(read):
        """The read of the challenge, after which the player replaces it, through another connection."""
        async def read_then_replace(name):
            nonlocal replaced
            prefs = await read(name)
            if name == PREFS_KEY and prefs and not replaced:
                replaced = True
                await _replace_with_casual(real_redis)
            return prefs
        return read_then_replace

    real_pipeline = real_redis.pipeline

    def hooked_pipeline(*args, **kwargs):
        pipe = real_pipeline(*args, **kwargs)
        # Only a transaction reads at once after its WATCH; a batch (the lobby's read of every challenge) queues its
        # reads and must keep doing so.
        if kwargs.get("transaction", args[0] if args else True):
            pipe.hgetall = replacing(pipe.hgetall)
        return pipe

    monkeypatch.setattr(real_redis, "pipeline", hooked_pipeline)
    monkeypatch.setattr(real_redis, "hgetall", replacing(real_redis.hgetall))

    assert await matchmaker.withdraw_rated_challenge(PLAYER) is False
    assert replaced
    assert await _listed(real_redis) == [False]


async def test_the_flag_racing_a_casual_replacement_never_takes_the_casual_challenge(real_redis):
    from src.services.matchmaker import matchmaker

    for _ in range(ROUNDS):
        await real_redis.flushdb()
        await _publish(real_redis, rated=True)
        await asyncio.gather(matchmaker.withdraw_rated_challenge(PLAYER), _replace_with_casual(real_redis))
        assert await _listed(real_redis) == [False]


async def test_a_rated_challenge_alone_is_withdrawn(real_redis):
    from src.services.matchmaker import _queue_name, matchmaker

    await _publish(real_redis, rated=True)
    assert await matchmaker.withdraw_rated_challenge(PLAYER) is True
    assert await _listed(real_redis) == []
    assert not await real_redis.exists(PREFS_KEY)
    # The emptied queue is pruned from the lobby's list (_prune_queue), as leave_queue does.
    assert _queue_name(180000, 0, True) not in await real_redis.smembers("active_queues")
