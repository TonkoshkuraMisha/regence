"""
Two retention runs folding the same year-old puzzle attempts at once, on a real PostgreSQL (owner decision 15.12.2026,
src/services/data_retention.fold_old_attempts): both select the same ids, then both delete them. DELETE ... RETURNING
gives each row to the run that deleted it - the second waits on the first's row locks and gets nothing back - so every
attempt is counted into puzzle_attempt_totals once. Counting from the SELECT instead would have doubled them. A gate
before the DELETE makes the overlap certain.
"""

import asyncio
import os
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select
from sqlalchemy.sql.dml import Delete

from src.models.puzzle import ALL_THEMES, Puzzle, PuzzleAttempt, PuzzleAttemptTotal, PuzzleTheme
from src.models.user import User
from src.services import data_retention

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(not os.getenv("TEST_DATABASE_URL"), reason="TEST_DATABASE_URL not set (real PostgreSQL required)"),
]

GATE_S = 1.0
ATTEMPTS = 7


async def test_two_folds_at_once_count_each_attempt_once(pg):
    now = datetime.now(UTC)
    async with pg() as db:
        user = User(username="fold_racer", hashed_password="pw")
        puzzle = Puzzle(source="lichess", source_id="fold1", fen="8/8/8/8/8/8/8/K6k w - - 0 1", moves="a1a2", rating=1500)
        db.add_all([user, puzzle])
        await db.flush()
        db.add(PuzzleTheme(puzzle_id=puzzle.id, theme="fork", rating=puzzle.rating))
        old = now - timedelta(days=data_retention.ATTEMPT_DAYS + 5)
        db.add_all(
            [
                PuzzleAttempt(
                    user_id=user.id,
                    puzzle_id=puzzle.id,
                    solved=index % 2 == 0,
                    rating_before=1500,
                    rating_after=1500,
                    created_at=old,
                )
                for index in range(ATTEMPTS)
            ]
        )
        await db.commit()
        user_id = user.id

    arrived: list[int] = []
    both = asyncio.Event()

    async def one() -> int:
        async with pg() as db:
            real_execute = db.execute

            async def gated(statement, *args, **kwargs):
                # Past the SELECT of ids, each run waits for the other before deleting: both hold the same ids.
                if isinstance(statement, Delete):
                    arrived.append(1)
                    if len(arrived) >= 2:
                        both.set()
                    try:
                        await asyncio.wait_for(both.wait(), GATE_S)
                    except TimeoutError:
                        pass
                return await real_execute(statement, *args, **kwargs)

            db.execute = gated  # type: ignore[method-assign]
            return await data_retention.fold_old_attempts(db, now)

    assert sorted(await asyncio.gather(one(), one())) == [0, ATTEMPTS]
    assert len(arrived) >= 2  # the gate was reached by both: the overlap happened
    async with pg() as db:
        totals = {
            row.theme: (row.attempts, row.solved)
            for row in (await db.scalars(select(PuzzleAttemptTotal).where(PuzzleAttemptTotal.user_id == user_id))).all()
        }
        assert totals == {ALL_THEMES: (ATTEMPTS, 4), "fork": (ATTEMPTS, 4)}
        assert (await db.scalars(select(PuzzleAttempt.id).where(PuzzleAttempt.user_id == user_id))).all() == []
