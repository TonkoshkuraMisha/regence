"""
Task 53.2 on a real PostgreSQL: two finished attempts at one endgame trainer exercise at the same moment (two tabs) are
applied one after the other (src/services/endgame_reviews.py). An attempt waits for the row's lock held by another one
and then works on the row as that one left it, so a miss is never overwritten by a solve computed from the old copy; two
first attempts at a new exercise make one row and both answer. The wait is seen through tests/lock_probe.py.
"""

import asyncio
import datetime as dt
import os

import pytest
from sqlalchemy import func, select, update

from src.models.endgame_review import EndgameReview
from src.models.user import User
from src.services import endgame_reviews
from tests.lock_probe import another_waits_on_a_lock

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(not os.getenv("TEST_DATABASE_URL"), reason="TEST_DATABASE_URL not set (real PostgreSQL required)"),
]

NOW = dt.datetime(2026, 12, 25, 18, 0, tzinfo=dt.UTC)
# Where any miss leaves an exercise: the first interval, back the next day.
MISSED = (0, NOW + dt.timedelta(days=1))


@pytest.fixture(autouse=True)
def clock(monkeypatch):
    monkeypatch.setattr(endgame_reviews, "_now", lambda: NOW)


async def _player(pg, lucena_due: bool) -> int:
    """A player; with lucena_due, "lucena" is on their schedule at the second interval, due since an hour ago."""
    async with pg() as db:
        player = User(username="endgame_player", hashed_password="pw")
        db.add(player)
        await db.flush()
        if lucena_due:
            db.add(EndgameReview(user_id=player.id, exercise_id="lucena", interval_index=1,
                                 due_at=NOW - dt.timedelta(hours=1)))
        await db.commit()
        return player.id


async def _record(pg, player_id: int, solved: bool, exercise: str = "lucena") -> dict:
    async with pg() as db:
        return await endgame_reviews.record(db, player_id, exercise, solved)


async def _state(pg, player_id: int, exercise: str = "lucena") -> tuple[int, dt.datetime]:
    async with pg() as db:
        row = (await db.execute(select(EndgameReview).where(
            EndgameReview.user_id == player_id, EndgameReview.exercise_id == exercise))).scalar_one()
        return row.interval_index, row.due_at


async def test_an_attempt_waits_for_a_held_row_and_works_on_it_as_the_other_left_it(pg):
    player_id = await _player(pg, lucena_due=True)
    async with pg() as holder:
        # Another attempt holds the row: a miss, not committed yet.
        await holder.execute(update(EndgameReview).where(EndgameReview.user_id == player_id)
                             .values(interval_index=MISSED[0], due_at=MISSED[1]))
        solve = asyncio.create_task(_record(pg, player_id, solved=True))
        waited = await another_waits_on_a_lock(pg)
        assert waited and not solve.done()          # the solve waits for the miss's transaction
        await holder.commit()
    answer = await solve
    # Read after the miss, the exercise is not due before tomorrow, so the solve changes nothing. Computed from the old
    # copy (the second interval, due) it would have moved the exercise to a month and erased the miss.
    assert (answer["interval_days"], answer["due"]) == (1, False)
    assert await _state(pg, player_id) == MISSED


async def test_a_solve_and_a_miss_at_once_never_lose_the_miss(pg):
    player_id = await _player(pg, lucena_due=True)
    await asyncio.gather(_record(pg, player_id, solved=True), _record(pg, player_id, solved=False))
    # Either order ends where the miss leaves it: the miss first (then the solve is early and changes nothing), or the
    # solve first (then the miss resets it).
    assert await _state(pg, player_id) == MISSED


async def test_two_first_attempts_at_a_new_exercise_make_one_row_and_both_answer(pg):
    player_id = await _player(pg, lucena_due=False)
    answers = await asyncio.gather(_record(pg, player_id, True, "philidor"), _record(pg, player_id, False, "philidor"))
    assert [answer["interval_days"] for answer in answers] == [1, 1]
    async with pg() as db:
        assert await db.scalar(select(func.count()).select_from(EndgameReview)) == 1
    assert await _state(pg, player_id, "philidor") == MISSED
