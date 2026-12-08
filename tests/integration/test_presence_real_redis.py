"""
The batch reads of the status dot (task 44.1) on a real Redis: connection_manager.online_among and
state_manager.active_games_of send non-transactional pipelines, whose replies come back in order only on a real server
(the in-memory double replays them one by one). A stale connection mark is pruned in the same round trip, a finished
game or a link to another player's game does not count, and a missing game hash does not break the batch.
"""

import os

import pytest

from src.services import connection_manager as cm
from src.services.connection_manager import PRESENCE_STALE_MS, manager
from src.services.game_state import state_manager

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(not os.getenv("TEST_REDIS_URL"), reason="TEST_REDIS_URL not set (real Redis required)"),
]

NOW_MS = 2_000_000_000


async def test_online_among_reads_fresh_marks_and_prunes_stale(real_redis, monkeypatch):
    monkeypatch.setattr(manager, "redis", real_redis)
    monkeypatch.setattr(cm, "_now_ms", lambda: NOW_MS)
    await real_redis.zadd("presence:user:1", {"a": NOW_MS - 1_000})
    await real_redis.zadd("presence:user:2", {"b": NOW_MS - PRESENCE_STALE_MS - 1})
    await real_redis.zadd("presence:user:3", {"c": NOW_MS - PRESENCE_STALE_MS - 1, "d": NOW_MS})
    assert await manager.online_among([1, 2, 3, 4, 1]) == {1, 3}
    assert await real_redis.zcard("presence:user:2") == 0
    assert await real_redis.zrange("presence:user:3", 0, -1) == ["d"]


async def test_active_games_of_matches_only_live_games_of_the_player(real_redis):
    await real_redis.hset("game:10:state", mapping={"status": "in_progress", "white_id": "1", "black_id": "2"})
    await real_redis.hset("game:11:state", mapping={"status": "completed", "white_id": "3", "black_id": "4"})
    await real_redis.hset("game:12:state", mapping={"status": "in_progress", "white_id": "7", "black_id": "8"})
    links = {"1": "10", "2": "10", "3": "11", "5": "12", "6": "99"}   # 5 points at a game of others, 6 at a gone hash
    for uid, gid in links.items():
        await real_redis.set(f"user:{uid}:current_game", gid)
    assert await state_manager.active_games_of([1, 2, 3, 5, 6, 9]) == {1: (10, 2), 2: (10, 1)}
    assert await state_manager.active_games_of([]) == {}
