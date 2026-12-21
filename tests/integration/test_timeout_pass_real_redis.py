"""
The timeout pass on a real Redis (task 39.105): it takes at most TIMEOUT_PASS_MAX_GAMES due games, the oldest deadlines
first (ZRANGEBYSCORE ... LIMIT), and a failing game's deadline moves to the end of its pause only later (ZADD GT) and only
while the game is still listed (ZADD XX) - the in-memory mock models these options, this proves Redis does the same.
"""

import os

import pytest

from src.services import game_state as game_state_module
from src.services.game_state import GAME_DEADLINES_KEY, state_manager

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(not os.getenv("TEST_REDIS_URL"), reason="TEST_REDIS_URL not set (real Redis required)"),
]

NOW = 10_000_000


async def test_the_pass_reads_the_oldest_due_games_up_to_the_limit(real_redis, monkeypatch):
    checked: list[int] = []

    async def check(game_id, game_id_str, manager, now_ms):
        checked.append(game_id)
        await real_redis.zrem(GAME_DEADLINES_KEY, game_id_str)       # finished, as a real check leaves it

    monkeypatch.setattr(game_state_module, "TIMEOUT_PASS_MAX_GAMES", 2)
    monkeypatch.setattr(state_manager, "_check_game_timeout", check)
    monkeypatch.setattr(state_manager, "_timeout_failures", {})
    await real_redis.zadd(GAME_DEADLINES_KEY, {"1": NOW - 1000, "2": NOW - 3000, "3": NOW - 2000, "4": NOW + 1000})

    await state_manager.check_timeouts_once(None, now_ms=NOW)
    assert checked == [2, 3]
    await state_manager.check_timeouts_once(None, now_ms=NOW)
    assert checked == [2, 3, 1]                                      # game 4 is not due yet


async def test_postponing_moves_only_later_and_only_a_listed_game(real_redis):
    await real_redis.zadd(GAME_DEADLINES_KEY, {"5": NOW - 1000, "6": NOW + 60_000})
    for game_id in ("5", "6", "7"):
        await state_manager._postpone_deadline(game_id, NOW + 1000, NOW)
    assert await real_redis.zscore(GAME_DEADLINES_KEY, "5") == NOW + 1000      # a past deadline moves to the pause's end
    assert await real_redis.zscore(GAME_DEADLINES_KEY, "6") == NOW + 60_000    # a later one a move set stays
    assert await real_redis.zscore(GAME_DEADLINES_KEY, "7") is None            # a finished game is not put back
