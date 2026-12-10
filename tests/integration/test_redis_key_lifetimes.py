"""
Small Redis keys get a lifetime with their first write, in the same MULTI (task 45.20, cold review 08.12, F-14), on a
real Redis - the in-memory double ignores expiries. Before: the arena's waiting hash and the defence-drill recent list
had no expiry at all (an ended arena or a player who never came back kept a key forever), and the engine signal's
HINCRBY and EXPIRE were two round trips, so a failure between them left a key without a lifetime.
"""

import os

import pytest

from src.api import fair_play
from src.db import redis as redis_module
from src.services import arena, defense_drills

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(not os.getenv("TEST_REDIS_URL"), reason="TEST_REDIS_URL not set (real Redis required)"),
]


async def _ttl(key: str) -> int:
    return int(await redis_module.redis_client.ttl(key))


async def test_the_arena_waiting_list_expires_and_every_write_renews_it(real_redis):
    key = arena._wait_key(9101)
    await arena._mark_waiting(9101, 1, "100.0")
    assert 0 < await _ttl(key) <= arena.WAIT_KEY_TTL_S
    await redis_module.redis_client.expire(key, 5)
    await arena._mark_waiting(9101, 2, "101.0")
    assert await _ttl(key) > 5
    assert await redis_module.redis_client.hgetall(key) == {"1": "100.0", "2": "101.0"}


async def test_the_recent_drill_list_expires_and_stays_short(real_redis, monkeypatch):
    monkeypatch.setattr(defense_drills, "RECENT_KEPT", 3)
    for drill_id in range(5):
        await defense_drills._remember_recent(9102, drill_id)
    key = defense_drills._recent_key(9102)
    assert 0 < await _ttl(key) <= defense_drills.RECENT_TTL_S
    assert await redis_module.redis_client.lrange(key, 0, -1) == ["4", "3", "2"]


async def test_the_engine_signal_has_a_lifetime_from_its_first_count(real_redis):
    await fair_play._record_engine_signal(9103, 1, 2)
    await fair_play._record_engine_signal(9103, 1, 2)
    key = fair_play._engine_signal_key(9103, 1)
    assert 0 < await _ttl(key) <= fair_play.ENGINE_SIGNAL_TTL_S
    assert await fair_play.engine_requesters_during_game(9103, 1) == {2: 2}
