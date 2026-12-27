"""
A puzzle load running through a summary rebuild, on a real PostgreSQL (task 39.219, CLAUDE.md 5.3): the rebuild holds
puzzle_theme_stats under LOCK TABLE ... IN EXCLUSIVE MODE, and a chunk's stale mark used to give up at lock_timeout - the
whole load died. SQLite has no table locks, so only this test proves the load waits it out.
"""

import asyncio
import itertools
import os

import pytest
from sqlalchemy import func, select, text

from src.models.puzzle import Puzzle
from src.services import puzzle_import, puzzle_stats
from src.services.puzzle_import import import_rows, read_subset

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(not os.getenv("TEST_DATABASE_URL"), reason="TEST_DATABASE_URL not set (real PostgreSQL required)"),
]

# How long the stand-in rebuild holds the table: several lock timeouts of the load's session.
REBUILD_HOLD_S = 1.0


async def test_a_load_waits_out_a_rebuild_holding_the_summary_table(pg, monkeypatch):
    monkeypatch.setattr(puzzle_import, "MARK_STALE_RETRY_S", 0.1)
    rows = list(itertools.islice(read_subset(), 5))
    locked = asyncio.Event()

    async def rebuild() -> None:
        async with pg() as db:
            await db.execute(text("LOCK TABLE puzzle_theme_stats IN EXCLUSIVE MODE"))
            locked.set()
            await asyncio.sleep(REBUILD_HOLD_S)
            await db.commit()

    real_mark = puzzle_stats.mark_stale
    attempts = [0]

    async def mark_under_the_session_limit(db) -> None:
        # The production lock_timeout, shortened, in the mark's own transaction (the test pool opens a new connection
        # per transaction, so a session-wide SET would not reach it).
        attempts[0] += 1
        await db.execute(text("SET LOCAL lock_timeout = '200ms'"))
        await real_mark(db)

    monkeypatch.setattr(puzzle_stats, "mark_stale", mark_under_the_session_limit)

    async def load() -> tuple[int, int]:
        await locked.wait()
        async with pg() as db:
            return await import_rows(db, rows, refresh_summary=False)

    _, loaded = await asyncio.gather(rebuild(), load())

    assert loaded == (5, 0) and attempts[0] > 1                   # refused by the lock at least once, then loaded
    async with pg() as db:
        assert await db.scalar(select(func.count(Puzzle.id))) == 5
