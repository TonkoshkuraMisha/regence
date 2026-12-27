"""
The migration that gave four endgame exercises their own progress records (task 39.175, revision e4b9c2d7a1f6), on a
real PostgreSQL: it relies on the "player - lesson" unique key (ON CONFLICT DO NOTHING), which SQLite does not enforce
the same way. A completed shared record is copied to the exercise's own identifier with its completion time and the
shared one stays the lesson's; an incomplete one is not copied; a record already under the new identifier keeps its own
time; other records are untouched; a second run and two runs at once add nothing more and fail nothing.
"""

import asyncio
import datetime as dt
import importlib.util
import os
from pathlib import Path
from types import ModuleType, SimpleNamespace

import pytest
from sqlalchemy import select

from src.models.lesson import LessonProgress
from src.models.user import User

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(not os.getenv("TEST_DATABASE_URL"), reason="TEST_DATABASE_URL not set (real PostgreSQL required)"),
]

VERSIONS = Path(__file__).resolve().parents[2] / "migrations" / "versions"
T0 = dt.datetime(2026, 12, 1, 10, 0, tzinfo=dt.UTC)
T1 = dt.datetime(2026, 12, 10, 10, 0, tzinfo=dt.UTC)
T2 = dt.datetime(2026, 12, 20, 10, 0, tzinfo=dt.UTC)


def _migration() -> ModuleType:
    spec = importlib.util.spec_from_file_location("endgame_progress_split", next(VERSIONS.glob("e4b9c2d7a1f6_*.py")))
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


async def _upgrade(pg) -> None:
    """The migration's own upgrade, in a transaction of its own as alembic runs it."""
    migration = _migration()
    async with pg() as db:
        def run(session) -> None:
            migration.op = SimpleNamespace(get_bind=session.connection)
            migration.upgrade()
        await db.run_sync(run)
        await db.commit()


async def _records(pg) -> dict[tuple[str, str], tuple[int, int, dt.datetime | None, int | None]]:
    async with pg() as db:
        rows = (await db.execute(select(User.username, LessonProgress).join(User, User.id == LessonProgress.user_id))).all()
    return {(name, p.lesson_id): (p.step, p.steps_total, p.completed_at, p.exam_score) for name, p in rows}


async def _seed(pg) -> None:
    async with pg() as db:
        names = ("split_anna", "split_boris", "split_clara")
        anna, boris, clara = (User(username=name, hashed_password="pw") for name in names)
        db.add_all([anna, boris, clara])
        await db.flush()
        db.add_all([
            # The trainer wrote it last (step 0 of 1): copied.
            LessonProgress(user_id=anna.id, lesson_id="endgame-lucena", step=0, steps_total=1, completed_at=T1),
            # The lesson half-way: not copied.
            LessonProgress(user_id=anna.id, lesson_id="endgame-wrong-bishop", step=3, steps_total=9),
            # The lesson passed with its quiz: copied as the trainer's record, the lesson's stays with its quiz.
            LessonProgress(user_id=boris.id, lesson_id="endgame-rook-vs-pawn", step=8, steps_total=9, completed_at=T2,
                           exam_score=4, exam_total=5),
            # A record already under the new identifier keeps its own time.
            LessonProgress(user_id=boris.id, lesson_id="endgame-exercise-bishop-vs-knight", step=0, steps_total=1,
                           completed_at=T0),
            LessonProgress(user_id=boris.id, lesson_id="endgame-bishop-vs-knight", step=0, steps_total=1, completed_at=T2),
            # Records of other lessons and exercises are not the migration's.
            LessonProgress(user_id=clara.id, lesson_id="endgame-philidor", step=0, steps_total=1, completed_at=T1),
            LessonProgress(user_id=clara.id, lesson_id="tactics-pin", step=4, steps_total=5, completed_at=T1),
        ])
        await db.commit()


async def test_a_completed_shared_record_is_copied_to_the_exercise_and_nothing_else_moves(pg):
    await _seed(pg)
    before = await _records(pg)

    await _upgrade(pg)

    after = await _records(pg)
    added = {key: value for key, value in after.items() if key not in before}
    assert added == {
        ("split_anna", "endgame-exercise-lucena"): (0, 1, T1, None),
        ("split_boris", "endgame-exercise-rook-vs-pawn"): (0, 1, T2, None),
    }
    assert {key: after[key] for key in before} == before  # the shared records stay the lessons'


async def test_a_second_run_and_two_runs_at_once_add_nothing_more(pg):
    await _seed(pg)
    await asyncio.gather(_upgrade(pg), _upgrade(pg))
    once = await _records(pg)

    await _upgrade(pg)

    assert await _records(pg) == once
    assert ("split_anna", "endgame-exercise-lucena") in once
