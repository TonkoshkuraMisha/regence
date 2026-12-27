# --- FILE: tests/integration/test_join_queue_races.py ---
"""
Task 39.206 (external review 27.12) on real PostgreSQL and Redis: two players who ask for the same time control at the
same moment each read the lobby before the other's challenge is in it, and both published a challenge of their own -
they waited on each other until a third player came. join_queue now looks at the lobby again after publishing, so the
two meet: one game, both get it, the lobby is empty.
"""

import asyncio
import os

import pytest

from src.services.matchmaker import matchmaker

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(not (os.getenv("TEST_REDIS_URL") and os.getenv("TEST_DATABASE_URL")),
                       reason="TEST_REDIS_URL and TEST_DATABASE_URL required (real Redis and PostgreSQL)"),
]


async def test_two_players_joining_at_once_meet_in_one_game(pg, real_redis, monkeypatch):
    from src.models.user import User

    async with pg() as db:
        first, second = User(username="race_a", hashed_password="pw"), User(username="race_b", hashed_password="pw")
        db.add_all([first, second])
        await db.commit()
        ids = (first.id, second.id)

    # Both read the lobby before either has published: the first read of each waits for the other's.
    real_zrange = real_redis.zrange
    both_read = asyncio.Barrier(2)
    first_reads: set[int] = set()

    async def zrange_side_by_side(name, *args, **kwargs):
        rows = await real_zrange(name, *args, **kwargs)
        task = id(asyncio.current_task())
        if task not in first_reads and len(first_reads) < 2:
            first_reads.add(task)
            await both_read.wait()
        return rows

    monkeypatch.setattr(real_redis, "zrange", zrange_side_by_side)

    async def join(uid: int, name: str) -> int | None:
        async with pg() as db:
            return await matchmaker.join_queue(uid, name, 1500, 180_000, 0, db=db)

    games = await asyncio.wait_for(asyncio.gather(join(ids[0], "race_a"), join(ids[1], "race_b")), 20)
    monkeypatch.setattr(real_redis, "zrange", real_zrange)

    assert games[0] is not None and games[0] == games[1]               # they met: one game for both
    assert await matchmaker.get_queue_players() == []                  # and no challenge left in the lobby
