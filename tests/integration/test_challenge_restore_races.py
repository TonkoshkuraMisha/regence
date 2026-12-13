# --- FILE: tests/integration/test_challenge_restore_races.py ---
"""
Task 52.2 on a real Redis (CLAUDE.md 5.3): the player cancels their lobby challenge while a failed start puts it back.
However the two interleave, the challenge stays cancelled: the cancel sets its mark before it removes the row, and the
put-back writes the row before it reads the mark (write, then read on both sides). The worst interleaving - the cancel
landing between the put-back's check and its write - is forced deterministically (a timer sweep cannot hit a window of
a few Redis round trips reliably), and the plain race of the two is run as well.
"""

import asyncio
import os

import pytest

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(not os.getenv("TEST_REDIS_URL"), reason="TEST_REDIS_URL not set (real Redis required)"),
]

ROUNDS = 20
PLAYER = 5201


def _prefs() -> dict[str, str]:
    return {"user_id": str(PLAYER), "username": "challenger", "rating": "1500", "min_rating": "1300",
            "max_rating": "1700", "base_time_ms": "180000", "increment_ms": "2000", "rated": "0", "published_at": "0"}


async def _challenge_left(real_redis) -> bool:
    from src.services.matchmaker import matchmaker

    listed = [p for p in await matchmaker.get_queue_players() if int(p["user_id"]) == PLAYER]
    return bool(listed) or bool(await real_redis.exists(f"queue:prefs:{PLAYER}"))


async def test_a_cancel_inside_the_put_back_leaves_no_challenge(real_redis, monkeypatch):
    from src.services.matchmaker import matchmaker

    original = real_redis.hsetnx

    async def cancel_then_write(key, field, value):
        await matchmaker.withdraw(PLAYER)       # the cancel lands after the put-back checked the mark
        return await original(key, field, value)

    monkeypatch.setattr(real_redis, "hsetnx", cancel_then_write)
    await matchmaker._restore_challenge(PLAYER, _prefs())
    assert not await _challenge_left(real_redis)


async def test_a_cancel_racing_the_put_back_leaves_no_challenge(real_redis):
    from src.services.matchmaker import _withdrawn_key, matchmaker

    for _ in range(ROUNDS):
        await real_redis.delete(_withdrawn_key(PLAYER))
        await asyncio.gather(matchmaker.withdraw(PLAYER), matchmaker._restore_challenge(PLAYER, _prefs()))
        assert not await _challenge_left(real_redis)
