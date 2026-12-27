"""
Re-tagging on a real PostgreSQL (cold audit 27.12, task 39.197, src/services/puzzle_import.retag_outdated): two passes at
once - the deploy's `puzzles` job beside a hand-run `--retag` - both finish and every puzzle ends re-tagged once, with
its themes written once. Each pass skips the rows the other holds (FOR UPDATE SKIP LOCKED); without it both took the
same batch, the second waited on the first's DELETE, missed its new themes and broke the (puzzle_id, theme) key. SQLite
has no row locks, so this lives here.
"""
import asyncio
import os

import pytest
from sqlalchemy import func, select, update

from src.models.puzzle import Puzzle, PuzzleTheme
from src.services import puzzle_import

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(not os.getenv("TEST_DATABASE_URL"), reason="TEST_DATABASE_URL not set (real PostgreSQL required)"),
]

FEN = "4r1k1/5ppp/8/8/8/8/3R1PPP/3R2K1 b - - 0 1"
PUZZLES = 120


async def _fill(pg) -> None:
    async with pg() as db:
        for i in range(PUZZLES):
            db.add(Puzzle(source="test", source_id=f"rt{i}", fen=FEN, moves="e8e2 d2d8 e2e8 d8e8", rating=1000 + i,
                          source_tags="mateIn2 backRankMate", tag_version=0))
        await db.commit()


async def _retag(pg) -> int:
    async with pg() as db:
        return await puzzle_import.retag_outdated(db, refresh_summary=False)


async def test_two_retag_passes_at_once_both_finish_and_tag_each_puzzle_once(pg, monkeypatch):
    monkeypatch.setattr(puzzle_import, "BATCH", 10)  # many batches, so the passes interleave
    await _fill(pg)
    for _ in range(2):  # the second round re-tags everything again, over existing themes
        done = await asyncio.gather(_retag(pg), _retag(pg), _retag(pg))
        assert sum(done) == PUZZLES  # each puzzle by exactly one pass
        async with pg() as db:
            assert await db.scalar(select(func.count()).select_from(Puzzle).where(
                Puzzle.tag_version < puzzle_import.TAG_VERSION)) == 0
            per_puzzle = (await db.execute(select(PuzzleTheme.puzzle_id, func.count()).group_by(
                PuzzleTheme.puzzle_id))).all()
            assert len(per_puzzle) == PUZZLES and len({count for _, count in per_puzzle}) == 1
            await db.execute(update(Puzzle).values(tag_version=0))
            await db.commit()
