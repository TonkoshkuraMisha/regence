"""
The puzzle catalogue summary on a real PostgreSQL (task 54.2, src/services/puzzle_stats.py): two refreshes at once - a
manual import beside the deploy's - both succeed and leave one complete summary (the table lock serialises them; without
it the second insert collides on the primary key), and a reader during a refresh sees the whole old summary or the whole
new one, never an empty or partial one. SQLite has neither the lock nor PostgreSQL's snapshots, so this lives here.
"""
import asyncio
import os

import pytest
from sqlalchemy import func, select

from src.models.puzzle import Puzzle, PuzzleTheme, PuzzleThemeStat
from src.services import puzzle_stats

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(not os.getenv("TEST_DATABASE_URL"), reason="TEST_DATABASE_URL not set (real PostgreSQL required)"),
]

FEN = "r2q2k1/ppp3pp/8/4N3/8/8/PPP2PPP/R2QK2R b KQ - 0 1"
THEMES = ("fork", "pin", "skewer", "back_rank_mate")


async def _fill(pg, per_theme: int) -> None:
    async with pg() as db:
        for theme in THEMES:
            for i in range(per_theme):
                puzzle = Puzzle(source="test", source_id=f"{theme[:8]}{i}", fen=FEN, moves="g8h8 e5f7", rating=1500,
                                popularity=i % 7, plays=i, stage=1 + i % 4)
                puzzle.themes = [PuzzleTheme(theme=theme)]
                db.add(puzzle)
        await db.commit()


async def _refresh(pg) -> int:
    async with pg() as db:
        return await puzzle_stats.refresh(db)


async def test_two_refreshes_at_once_both_succeed_and_leave_one_summary(pg):
    await _fill(pg, 40)
    for _ in range(3):  # the empty-table case first, then over an existing summary
        results = await asyncio.gather(_refresh(pg), _refresh(pg), _refresh(pg))
        assert results == [len(THEMES) * 4] * 3
        async with pg() as db:
            assert await db.scalar(select(func.count()).select_from(PuzzleThemeStat)) == len(THEMES) * 4
            counts = await puzzle_stats.stage_counts(db)
        assert counts is not None and sum(counts.values()) == len(THEMES) * 40


async def test_a_reader_during_a_refresh_sees_a_whole_summary(pg):
    await _fill(pg, 40)
    await _refresh(pg)
    expected = len(THEMES) * 4
    seen: list[int] = []

    async def read_many() -> None:
        for _ in range(30):
            async with pg() as db:
                seen.append(await db.scalar(select(func.count()).select_from(PuzzleThemeStat)) or 0)
            await asyncio.sleep(0)

    await asyncio.gather(read_many(), *(_refresh(pg) for _ in range(5)))
    assert seen and set(seen) == {expected}
