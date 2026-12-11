"""
Compare-and-delete and the claims that rely on Redis atomicity, on a real Redis (task 43.17): a lock or a reservation is
released only by its owner (redis.delete_if_equal), a mini-game room lets one action in at a time and never loses a
lock taken over after an expiry, and the anti-cheat evaluates a game once under two parallel finishes.
"""

import asyncio
import os

import pytest

from src.core.errors import DomainError
from src.db import redis as redis_module
from src.services import anticheat, mini_game_rooms

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(not os.getenv("TEST_REDIS_URL"), reason="TEST_REDIS_URL not set (real Redis required)"),
]


async def test_delete_if_equal_deletes_only_its_own_value(real_redis):
    await real_redis.set("lock", "mine")
    assert not await redis_module.delete_if_equal(real_redis, "lock", "someone-else")
    assert await real_redis.get("lock") == "mine"
    assert await redis_module.delete_if_equal(real_redis, "lock", "mine")
    assert await real_redis.get("lock") is None
    assert not await redis_module.delete_if_equal(real_redis, "lock", "mine")      # already gone


async def test_a_room_lets_one_action_in_and_keeps_a_lock_taken_after_an_expiry(real_redis):
    first = mini_game_rooms._Locked("ROOM1")
    await first.__aenter__()
    with pytest.raises(DomainError) as busy:
        await mini_game_rooms._Locked("ROOM1").__aenter__()
    assert busy.value.code == "mini_room_busy"

    await real_redis.delete(first.key)                    # the first action outlived LOCK_TTL_S
    second = mini_game_rooms._Locked("ROOM1")
    await second.__aenter__()                             # another action takes the room
    await first.__aexit__(None, None, None)               # the slow one finishes late
    assert await real_redis.get(second.key) == second.token
    await second.__aexit__(None, None, None)
    assert await real_redis.get(second.key) is None


async def test_a_game_is_evaluated_once_under_parallel_finishes(real_redis):
    claims = await asyncio.gather(*(anticheat._claim_first_evaluation(4242) for _ in range(8)))
    assert sorted(claims) == [False] * 7 + [True]
