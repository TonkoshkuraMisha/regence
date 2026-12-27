# --- FILE: tests/integration/test_outage_holder_killed.py ---
"""
Task 39.208 (external review 27.12) on a real Redis: the outage lock's holder dies after moving some games; the others
keep beating under its lock; the next holder moves the games left behind by the recorded outage alone. Real WATCH/MULTI
for the lock and the owed list (fakeredis does not prove Redis semantics). Time is a fake clock injected into the manager.
"""

import asyncio
import os

import pytest

from src.services import game_state as game_state_module
from src.services.game_state import OUTAGE_LOCK_KEY, OUTAGE_PENDING_KEY, state_manager

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(not os.getenv("TEST_REDIS_URL"), reason="TEST_REDIS_URL not set (real Redis required)"),
]


class _Clock:
    def __init__(self, now_ms: int):
        self.now = now_ms

    def now_ms(self) -> int:
        return self.now


async def test_a_holder_killed_mid_pass_leaves_the_rest_to_the_next_holder(real_redis, monkeypatch):
    clock = _Clock(1_800_000_000_000)
    monkeypatch.setattr(state_manager, "clock", clock)
    games = (901, 902, 903)
    for gid in games:
        await state_manager.initialize_game(gid, 91, 92, base_time_ms=60_000, increment_ms=0)
    await state_manager.compensate_outage()
    before = {gid: int((await state_manager.get_game_state(gid))["last_move_at"]) for gid in games}
    clock.now += 5 * 60_000

    real_shift, real_release = state_manager._shift_game_clock, game_state_module.delete_if_equal
    moved: list[int] = []

    async def killed_after_one(game_id, *args):
        if moved:
            raise asyncio.CancelledError
        moved.append(game_id)
        return await real_shift(game_id, *args)

    async def nothing_released(*args):
        return False

    monkeypatch.setattr(state_manager, "_shift_game_clock", killed_after_one)
    monkeypatch.setattr(game_state_module, "delete_if_equal", nothing_released)
    with pytest.raises(asyncio.CancelledError):
        await state_manager.compensate_outage()
    monkeypatch.setattr(state_manager, "_shift_game_clock", real_shift)
    monkeypatch.setattr(game_state_module, "delete_if_equal", real_release)
    assert await real_redis.llen(OUTAGE_PENDING_KEY) == 1                  # the outage is still owed

    for _ in range(60):                                                    # the others beat for 30 s
        clock.now += 500
        assert await state_manager.compensate_outage(wait=False) == 0
    await real_redis.delete(OUTAGE_LOCK_KEY)                               # the dead holder's lock expires
    assert await state_manager.compensate_outage(wait=False) == 5 * 60_000
    assert await real_redis.llen(OUTAGE_PENDING_KEY) == 0                  # paid, and forgotten
    for gid in games:
        assert int((await state_manager.get_game_state(gid))["last_move_at"]) == before[gid] + 5 * 60_000, gid
