# --- FILE: tests/integration/test_key_bounds_real_redis.py ---
"""
Task 39.202 on a real Redis: redis.keep_latest_owned keeps an owner's newest `keep` keys and deletes the rest with their
companion keys - the MULTI's LRANGE reply really carries the surplus, so the bound on per-request keys (study rooms,
mini-game rooms) holds on the server, not only on the test double.
"""

import os

import pytest

from src.db import redis as redis_module

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(not os.getenv("TEST_REDIS_URL"), reason="TEST_REDIS_URL not set (real Redis required)"),
]


async def test_an_owner_keeps_only_the_newest_keys_on_real_redis(real_redis):
    for n in range(8):
        await real_redis.set(f"room:{n}", "x", ex=600)
        await real_redis.hset(f"room:{n}:seen", mapping={"a": "1"})
        await redis_module.keep_latest_owned(real_redis, "owner:1", f"room:{n}", 3, 600, companions=(":seen",))
    assert [key async for key in real_redis.scan_iter(match="room:*")] and \
        sorted([key async for key in real_redis.scan_iter(match="room:?")]) == ["room:5", "room:6", "room:7"]
    assert sorted([key async for key in real_redis.scan_iter(match="room:*:seen")]) == \
        ["room:5:seen", "room:6:seen", "room:7:seen"]
    assert await real_redis.lrange("owner:1", 0, -1) == ["room:7", "room:6", "room:5"]
    assert 0 < await real_redis.ttl("owner:1") <= 600
