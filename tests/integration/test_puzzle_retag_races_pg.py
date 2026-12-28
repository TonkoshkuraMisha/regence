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
from sqlalchemy import func, select, text, update

from src.models.puzzle import Puzzle, PuzzleAttempt, PuzzleTheme
from src.models.user import User
from src.services import puzzle_import, puzzle_stats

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


async def test_a_player_answering_a_puzzle_of_the_batch_is_not_kept_waiting(pg, monkeypatch):
    """
    The independent review of 39.197: a player's attempt row takes FOR KEY SHARE on its puzzle through the foreign key;
    a FOR UPDATE batch lock would hold the answer for the whole batch (seconds of tagging). The batch is held open here
    while a second connection records an attempt with a short lock timeout.
    """
    await _fill(pg)
    async with pg() as db:
        solver = User(username="retag_solver", hashed_password="pw")
        db.add(solver)
        await db.commit()
        solver_id = solver.id
        first_puzzle = await db.scalar(select(func.min(Puzzle.id)))
    batch_open, answered = asyncio.Event(), asyncio.Event()
    real_mark = puzzle_stats.mark_stale

    async def held(db):
        batch_open.set()
        await answered.wait()  # the batch's rows are locked until this pass commits
        await real_mark(db)

    monkeypatch.setattr(puzzle_stats, "mark_stale", held)

    async def answer() -> None:
        await batch_open.wait()
        try:
            async with pg() as db:
                await db.execute(text("SET LOCAL lock_timeout = '2s'"))
                db.add(PuzzleAttempt(user_id=solver_id, puzzle_id=first_puzzle, solved=True, rating_before=1500,
                                     rating_after=1510))
                await db.commit()
        finally:
            answered.set()

    retagged, _ = await asyncio.gather(_retag(pg), answer())
    assert retagged == PUZZLES
    async with pg() as db:
        assert await db.scalar(select(func.count()).select_from(PuzzleAttempt)) == 1


async def test_the_rating_backfill_beside_a_retag_pass_fills_every_theme_row(pg, monkeypatch):
    """Task 54.2 b: the deploy's backfill of puzzle_themes.rating (one correlated UPDATE per span, here on PostgreSQL)
    beside a hand-run --retag that deletes and rewrites the same puzzles' theme rows. Both finish - a span refused by a
    lock is rolled back and tried again - and every theme row ends with its puzzle's rating."""
    await _fill(pg)
    async with pg() as db:
        ids = (await db.scalars(select(Puzzle.id))).all()
        db.add_all(PuzzleTheme(puzzle_id=pid, theme=theme) for pid in ids for theme in ("mate_in_2", "back_rank"))
        await db.commit()                                     # rows as the migration found them: no rating
    monkeypatch.setattr(puzzle_import, "BACKFILL_SPAN", 7)
    monkeypatch.setattr(puzzle_import, "MARK_STALE_RETRY_S", 0.05)

    async def backfill() -> int:
        async with pg() as db:
            return await puzzle_import.backfill_theme_ratings(db)

    filled, retagged = await asyncio.gather(backfill(), _retag(pg))
    assert retagged == PUZZLES and filled >= 0
    async with pg() as db:
        assert await puzzle_import.backfill_theme_ratings(db) == 0
        wrong = await db.scalar(select(func.count()).select_from(PuzzleTheme).join(Puzzle, Puzzle.id == PuzzleTheme.puzzle_id)
                                .where((PuzzleTheme.rating.is_(None)) | (PuzzleTheme.rating != Puzzle.rating)))
        assert wrong == 0
