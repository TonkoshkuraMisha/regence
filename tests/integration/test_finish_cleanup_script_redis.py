# --- FILE: tests/integration/test_finish_cleanup_script_redis.py ---
"""
The cleanup of a recorded game as one Lua script (game_state.CLEAR_FINISHED_GAME_LUA, task 40.7) on real Redis 7.4:
it removes the state, the command and move logs, the active-games member, the clock deadline and the pending finish,
and each player's current-game mark only while it still names this game (task 43.3) - a player already in the next
game keeps that link. A game whose hash is already gone still leaves the sets, and its players' marks stay (nothing
names them). The mock and fakeredis stand in for this script elsewhere; only real Redis proves the Lua.
"""

import os

import pytest

from src.services import game_state
from src.services.game_state import GAME_DEADLINES_KEY, PENDING_FINISH_KEY, state_manager

pytestmark = pytest.mark.skipif(not (os.getenv("TEST_DATABASE_URL") and os.getenv("TEST_REDIS_URL")),
                                reason="TEST_DATABASE_URL / TEST_REDIS_URL are not set")

GAME, NEXT_GAME, WHITE, BLACK = 901, 902, 41, 42


async def _seed(redis) -> None:
    await redis.hset(f"game:{GAME}:state", mapping={"white_id": str(WHITE), "black_id": str(BLACK), "status": "completed"})
    await redis.rpush(f"game:{GAME}:commands", "c1")
    await redis.rpush(f"game:{GAME}:moves", '{"notation": "e2e4"}')
    await redis.sadd("active_games", str(GAME), str(NEXT_GAME))
    await redis.zadd(GAME_DEADLINES_KEY, {str(GAME): 1, str(NEXT_GAME): 2})
    await redis.zadd(PENDING_FINISH_KEY, {str(GAME): 1, str(NEXT_GAME): 2})
    await redis.set(f"user:{WHITE}:current_game", str(GAME))
    await redis.set(f"user:{BLACK}:current_game", str(NEXT_GAME))     # black is already in the next game


async def test_the_script_clears_the_game_and_only_the_marks_that_still_name_it(real_redis):
    await _seed(real_redis)

    await state_manager.clear_game_state(GAME)

    assert await real_redis.exists(f"game:{GAME}:state", f"game:{GAME}:commands", f"game:{GAME}:moves") == 0
    assert await real_redis.smembers("active_games") == {str(NEXT_GAME)}
    assert await real_redis.zrange(GAME_DEADLINES_KEY, 0, -1) == [str(NEXT_GAME)]
    assert await real_redis.zrange(PENDING_FINISH_KEY, 0, -1) == [str(NEXT_GAME)]
    assert await real_redis.get(f"user:{WHITE}:current_game") is None
    assert await real_redis.get(f"user:{BLACK}:current_game") == str(NEXT_GAME)


async def test_without_the_hash_the_sets_are_cleared_and_the_marks_stay(real_redis):
    await _seed(real_redis)
    await real_redis.delete(f"game:{GAME}:state")

    await state_manager.clear_game_state(GAME)

    assert await real_redis.zscore(PENDING_FINISH_KEY, str(GAME)) is None
    assert not await real_redis.sismember("active_games", str(GAME))
    assert await real_redis.get(f"user:{WHITE}:current_game") == str(GAME)    # no hash, no players to compare


async def test_the_script_runs_again_after_redis_forgets_it(real_redis):
    # A Redis restart empties the script cache: the client loads the script again on NOSCRIPT (redis-py AsyncScript).
    await _seed(real_redis)
    await real_redis.script_flush()

    await state_manager.clear_game_state(GAME)

    assert await real_redis.exists(f"game:{GAME}:state") == 0


async def _commands(redis) -> dict[str, int]:
    """The number of calls of each command so far (INFO commandstats)."""
    stats = await redis.info("commandstats")
    return {name.removeprefix("cmdstat_"): int(value["calls"]) for name, value in stats.items()}


def _added(before: dict[str, int], after: dict[str, int]) -> dict[str, int]:
    return {name: calls - before.get(name, 0) for name, calls in after.items() if calls != before.get(name, 0)}


async def test_the_cleanup_is_one_command_and_the_finish_read_one_pair(real_redis):
    # The speed-up itself (task 40.7, review of #1948): under a burst each round trip waits for the busy event loop, so
    # a cleanup that grew back to a read and per-player WATCH/MULTI would be 275 ms again with every other test green.
    await _seed(real_redis)
    await real_redis.script_load(game_state.CLEAR_FINISHED_GAME_LUA)   # loaded, as after the first finish
    before = await _commands(real_redis)
    await state_manager.read_finished_game(GAME)
    read = await _commands(real_redis)
    await state_manager.clear_game_state(GAME)
    after = await _commands(real_redis)
    assert _added(before, read) == {"hgetall": 1, "lrange": 1, "info": 1}
    # The script's own HMGET/GET/DEL/SREM/ZREM run inside EVALSHA and are counted too; no WATCH, MULTI or EXEC.
    cleanup = _added(read, after)
    assert cleanup.get("evalsha") == 1 and not {"watch", "multi", "exec", "hgetall"} & cleanup.keys(), cleanup
