# --- FILE: tests/integration/test_arena_schedule_races.py ---
"""
Task 43.14 (P2-16) on a real PostgreSQL: ensure_schedule removes a future arena that left the schedule only if nobody
joined it, and it used to decide that without a lock. A join landing in between was deleted with the arena (ON DELETE
CASCADE), or failed on the foreign key when the arena was already gone. Now the removal takes the arena row lock that
join takes: a join in progress keeps the arena, and a join after the removal is refused with arena_not_found.
"""

import asyncio
import os
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select

from src.core.errors import DomainError
from src.models.arena import Arena, ArenaPlayer
from src.models.user import User
from src.services import arena as arena_service

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(not os.getenv("TEST_DATABASE_URL"), reason="TEST_DATABASE_URL not set (real PostgreSQL required)"),
]

# Long enough for a blocked statement to show that it waits, short enough for the suite.
BLOCKED_PROBE_S = 0.5


async def _stale_arena(pg) -> tuple[int, int]:
    """A future arena whose schedule slot no longer exists, and a player who may join it."""
    now = datetime.now(UTC)
    async with pg() as db:
        user = User(username="late_joiner", hashed_password="pw")
        arena = Arena(schedule_key="slot-that-left-the-schedule", base_time_ms=180_000, increment_ms=2_000,
                      starts_at=now + timedelta(hours=1), ends_at=now + timedelta(hours=2), format="arena")
        db.add_all([user, arena])
        await db.commit()
        return arena.id, user.id


async def _arena_and_players(pg, arena_id: int) -> tuple[bool, list[int]]:
    async with pg() as db:
        exists = await db.get(Arena, arena_id) is not None
        players = list((await db.execute(select(ArenaPlayer.user_id).where(ArenaPlayer.arena_id == arena_id))).scalars())
        return exists, players


async def test_a_join_in_progress_keeps_the_arena(pg):
    arena_id, user_id = await _stale_arena(pg)
    async with pg() as joining:
        # What join does under its lock: the arena row locked, the entry written, the commit still to come.
        await joining.execute(select(Arena.id).where(Arena.id == arena_id).with_for_update())
        joining.add(ArenaPlayer(arena_id=arena_id, user_id=user_id, rating=1500))
        await joining.flush()

        async def schedule() -> None:
            async with pg() as db:
                await arena_service.ensure_schedule(db)

        pass_ = asyncio.create_task(schedule())
        await asyncio.sleep(BLOCKED_PROBE_S)
        assert not pass_.done()                 # the schedule pass waits for the join instead of judging it empty
        await joining.commit()
        await pass_
    assert await _arena_and_players(pg, arena_id) == (True, [user_id])


async def test_a_join_after_the_removal_is_refused_cleanly(pg):
    arena_id, user_id = await _stale_arena(pg)
    async with pg() as db:
        arena = await db.get(Arena, arena_id)       # the page loaded the arena before the schedule pass
        user = await db.get(User, user_id)
        async with pg() as other:
            await arena_service.ensure_schedule(other)
        with pytest.raises(DomainError) as refused:
            await arena_service.join(db, arena, user)
        assert refused.value.payload["code"] == "arena_not_found"
    assert await _arena_and_players(pg, arena_id) == (False, [])
