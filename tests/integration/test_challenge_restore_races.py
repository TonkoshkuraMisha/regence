# --- FILE: tests/integration/test_challenge_restore_races.py ---
"""
Task 52.2 on a real Redis (CLAUDE.md 5.3): the player cancels their lobby challenge while a failed start puts it back.
However the two interleave, the challenge stays cancelled: the cancel sets its mark before it removes the row, and the
put-back writes the row before it reads the mark (write, then read on both sides). The worst interleaving - the cancel
landing between the put-back's check and its write - is forced deterministically (a timer sweep cannot hit a window of
a few Redis round trips reliably), and the plain race of the two is run as well.

The row is put back in one write (redis.hset_if_absent, task 52.2): a reader never sees it half written, and of two
writers racing for an empty key exactly one wins, whole.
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


@pytest.fixture(autouse=True)
def an_open_account(monkeypatch):
    """These tests prove the Redis side of the put-back on a real Redis without a database: the account check of task
    39.206 (tests/test_matchmaker_paths.py proves it) answers "open, not flagged" here."""
    from src.services.matchmaker import matchmaker

    async def open_account(c_id, prefs):
        return True

    monkeypatch.setattr(matchmaker, "_may_restore", open_account)


def _prefs() -> dict[str, str]:
    return {"user_id": str(PLAYER), "username": "challenger", "rating": "1500", "min_rating": "1300",
            "max_rating": "1700", "base_time_ms": "180000", "increment_ms": "2000", "rated": "0", "published_at": "0"}


async def _challenge_left(real_redis) -> bool:
    from src.services.matchmaker import matchmaker

    listed = [p for p in await matchmaker.get_queue_players() if int(p["user_id"]) == PLAYER]
    return bool(listed) or bool(await real_redis.exists(f"queue:prefs:{PLAYER}"))


async def test_a_cancel_inside_the_put_back_leaves_no_challenge(real_redis, monkeypatch):
    from src.services import matchmaker as matchmaker_module
    from src.services.matchmaker import matchmaker

    original = matchmaker_module.hset_if_absent

    async def cancel_then_write(client, key, mapping):
        await matchmaker.withdraw(PLAYER)       # the cancel lands after the put-back checked the mark
        return await original(client, key, mapping)

    monkeypatch.setattr(matchmaker_module, "hset_if_absent", cancel_then_write)
    await matchmaker._restore_challenge(PLAYER, _prefs())
    assert not await _challenge_left(real_redis)


async def test_a_cancel_racing_the_put_back_leaves_no_challenge(real_redis):
    from src.services.matchmaker import _withdrawn_key, matchmaker

    for _ in range(ROUNDS):
        await real_redis.delete(_withdrawn_key(PLAYER))
        await asyncio.gather(matchmaker.withdraw(PLAYER), matchmaker._restore_challenge(PLAYER, _prefs()))
        assert not await _challenge_left(real_redis)


async def test_a_reader_never_sees_a_restored_challenge_half_written(real_redis):
    from src.services.matchmaker import matchmaker

    seen: list[dict[str, str]] = []
    done = asyncio.Event()

    async def read_until_done():
        while True:                                 # one read after the restore at least: `seen` never stays empty
            finished = done.is_set()
            row = await real_redis.hgetall(f"queue:prefs:{PLAYER}")
            if row:
                seen.append(row)
            if finished:
                return
            await asyncio.sleep(0)

    for _ in range(ROUNDS):
        await real_redis.delete(f"queue:prefs:{PLAYER}")
        done.clear()
        reader = asyncio.create_task(read_until_done())
        try:
            await matchmaker._restore_challenge(PLAYER, _prefs())
        finally:                                    # a failed restore stops the reader too, never a hung test
            done.set()
            await reader
    assert seen
    assert all(row == _prefs() for row in seen)


async def test_of_two_writers_racing_for_an_empty_row_one_wins_whole(real_redis):
    from src.db.redis import hset_if_absent

    first = {"user_id": "1", "base_time_ms": "180000", "increment_ms": "2000"}
    second = {"user_id": "1", "base_time_ms": "600000", "increment_ms": "0"}
    for _ in range(ROUNDS):
        await real_redis.delete("queue:prefs:1")
        won = await asyncio.gather(hset_if_absent(real_redis, "queue:prefs:1", first),
                                   hset_if_absent(real_redis, "queue:prefs:1", second))
        assert sorted(won) == [False, True]
        assert await real_redis.hgetall("queue:prefs:1") == (first if won[0] else second)
