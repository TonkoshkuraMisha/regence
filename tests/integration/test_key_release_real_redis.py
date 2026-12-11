"""
Key releases that must not remove a newer value, on a real Redis (task 51.6): the player's game link
(game_state.get_active_game_id), the outage lock (game_state.compensate_outage) and the spectating back reference
(connection_manager.remove_spectator) used a GET, then a DELETE - a value written between the two was deleted with the
stale one. They compare and delete in one WATCH/MULTI now (redis.delete_if_equal); the timeouts leader's renewal
(game_state._hold_timeouts_leadership) compares and renews the same way (redis.pexpire_if_equal). A rival client writes
the newer value at the last moment - right before a plain DELETE or PEXPIRE, or right after the key is read under WATCH -
and the newer value must survive untouched.
"""

import os
from typing import Any

import pytest

from src.core.instance import WORKER_ID
from src.services.connection_manager import manager
from src.services.game_state import OUTAGE_LOCK_KEY, TIMEOUTS_LEADER_KEY, TIMEOUTS_LEADER_TTL_MS, state_manager

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(not os.getenv("TEST_REDIS_URL"), reason="TEST_REDIS_URL not set (real Redis required)"),
]


class _RacingClient:
    """
    The real client, except that a rival writes `rival` into `key` once, at the last moment before our release: right
    before a plain DELETE or PEXPIRE of the key, or right after the key is read inside a WATCH (where the write must abort the
    transaction rather than be deleted). Everything else goes to the real client unchanged.
    """

    def __init__(self, real: Any, key: str, rival: str) -> None:
        self._real, self.key, self._rival = real, key, rival
        self.raced = False

    def __getattr__(self, name: str) -> Any:
        return getattr(self._real, name)

    async def race(self) -> None:
        if not self.raced:
            self.raced = True
            await self._real.set(self.key, self._rival)

    async def delete(self, *keys: str) -> int:
        if self.key in keys:
            await self.race()
        return int(await self._real.delete(*keys))

    async def pexpire(self, key: str, ttl_ms: int) -> bool:
        if key == self.key:
            await self.race()
        return bool(await self._real.pexpire(key, ttl_ms))

    def pipeline(self, *args: Any, **kwargs: Any) -> _RacingPipeline:
        return _RacingPipeline(self._real.pipeline(*args, **kwargs), self)


class _RacingPipeline:
    """A real pipeline whose read of the raced key under WATCH lets the rival write right after it."""

    def __init__(self, pipe: Any, racer: _RacingClient) -> None:
        self._pipe, self._racer = pipe, racer

    async def __aenter__(self) -> _RacingPipeline:
        await self._pipe.__aenter__()
        return self

    async def __aexit__(self, *exc: Any) -> Any:
        return await self._pipe.__aexit__(*exc)

    def __getattr__(self, name: str) -> Any:
        return getattr(self._pipe, name)

    def get(self, key: str) -> Any:
        if key != self._racer.key or not self._pipe.watching:
            return self._pipe.get(key)
        return self._read_then_race(key)

    async def _read_then_race(self, key: str) -> Any:
        value = await self._pipe.get(key)
        await self._racer.race()
        return value


async def test_a_new_game_link_written_during_the_stale_link_cleanup_survives(real_redis, monkeypatch):
    key = "user:7:current_game"
    await real_redis.hset("game:100:state", mapping={"status": "completed", "white_id": "7", "black_id": "8"})
    await real_redis.set(key, "100")                       # a stale link: game 100 is over
    racer = _RacingClient(real_redis, key, "200")          # meanwhile game 200 starts for the player
    monkeypatch.setattr(state_manager, "redis", racer)

    assert await state_manager.get_active_game_id(7) is None
    assert racer.raced
    assert await real_redis.get(key) == "200"


async def test_a_stale_game_link_alone_is_still_cleaned(real_redis):
    await real_redis.hset("game:100:state", mapping={"status": "completed", "white_id": "7", "black_id": "8"})
    await real_redis.set("user:7:current_game", "100")
    assert await state_manager.get_active_game_id(7) is None
    assert await real_redis.get("user:7:current_game") is None


async def test_an_outage_lock_taken_over_after_ours_expired_is_not_released_by_us(real_redis, monkeypatch):
    racer = _RacingClient(real_redis, OUTAGE_LOCK_KEY, "another-worker:1")
    monkeypatch.setattr(state_manager, "redis", racer)

    assert await state_manager.compensate_outage(wait=True) == 0
    assert racer.raced
    assert await real_redis.get(OUTAGE_LOCK_KEY) == "another-worker:1"


async def test_a_game_the_spectator_began_watching_meanwhile_keeps_its_back_reference(real_redis, monkeypatch):
    key = "user:3:spectating"
    await real_redis.sadd("game:50:spectators", "3")
    await real_redis.set(key, "50")
    racer = _RacingClient(real_redis, key, "77")           # the player opens game 77 while 50 lets them go
    monkeypatch.setattr(manager, "redis", racer)

    await manager.remove_spectator(50, 3)
    assert racer.raced
    assert await real_redis.get(key) == "77"
    assert await real_redis.smembers("game:50:spectators") == set()


async def test_a_leadership_taken_over_after_ours_expired_is_not_renewed_by_us(real_redis, monkeypatch):
    await real_redis.set(TIMEOUTS_LEADER_KEY, WORKER_ID, px=TIMEOUTS_LEADER_TTL_MS)   # we lead
    racer = _RacingClient(real_redis, TIMEOUTS_LEADER_KEY, "another-worker")       # ours expires, another takes it
    monkeypatch.setattr(state_manager, "redis", racer)

    assert await state_manager._hold_timeouts_leadership() is False
    assert racer.raced
    assert await real_redis.get(TIMEOUTS_LEADER_KEY) == "another-worker"
    assert await real_redis.pttl(TIMEOUTS_LEADER_KEY) == -1                          # its lifetime is not ours to set


async def test_the_leader_still_renews_its_own_key(real_redis):
    await real_redis.set(TIMEOUTS_LEADER_KEY, WORKER_ID, px=1_000)
    assert await state_manager._hold_timeouts_leadership() is True
    assert await real_redis.pttl(TIMEOUTS_LEADER_KEY) > 1_000
