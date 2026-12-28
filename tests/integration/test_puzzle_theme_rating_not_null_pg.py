"""
The migration that makes puzzle_themes.rating NOT NULL (task 54.2, revision a7d2c4e6f8b1), on a real PostgreSQL: its
steps (fill, CHECK NOT VALID, VALIDATE, SET NOT NULL, drop the CHECK) run each in its own transaction, as the
migration's autocommit block runs them. A table of the old shape with unfilled rows ends filled and NOT NULL with no
CHECK left; a second run changes nothing and fails nothing; a row written without a rating after the fill fails the
run at VALIDATE (no NOT NULL is set on unproved data), and the repeated run fills it; picks and writes are not blocked
while the CHECK is validated (SHARE UPDATE EXCLUSIVE).
"""

import asyncio
import importlib.util
import os
from pathlib import Path
from types import ModuleType

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import create_async_engine
from sqlalchemy.pool import NullPool

from src.models.puzzle import Puzzle, PuzzleTheme

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(not os.getenv("TEST_DATABASE_URL"), reason="TEST_DATABASE_URL not set (real PostgreSQL required)"),
]

VERSIONS = Path(__file__).resolve().parents[2] / "migrations" / "versions"


def _migration() -> ModuleType:
    spec = importlib.util.spec_from_file_location("theme_rating_not_null", next(VERSIONS.glob("a7d2c4e6f8b1_*.py")))
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


STEPS: tuple[str, ...] = _migration().STEPS


def _engine():
    return create_async_engine(os.environ["TEST_DATABASE_URL"], poolclass=NullPool)


async def _run(steps=STEPS) -> None:
    """The steps one transaction each, as the autocommit block runs them."""
    engine = _engine()
    try:
        async with engine.connect() as conn:
            conn = await conn.execution_options(isolation_level="AUTOCOMMIT")
            for step in steps:
                await conn.execute(text(step))
    finally:
        await engine.dispose()


async def _old_shape_with_unfilled_rows(pg) -> list[int]:
    """The column as d5f1b3a7c9e2 left it (nullable), three puzzles: one row filled, three not."""
    async with pg() as db:
        await db.execute(text("ALTER TABLE puzzle_themes ALTER COLUMN rating DROP NOT NULL"))
        rated = [Puzzle(source="lichess", source_id=f"nn{i}", fen="8/8/8/8/8/8/8/K6k w - - 0 1", moves="a1a2",
                        rating=1000 + 100 * i, rating_deviation=75, popularity=90, plays=100, stage=1) for i in range(3)]
        db.add_all(rated)
        await db.flush()
        db.add(PuzzleTheme(puzzle_id=rated[0].id, theme="fork", rating=rated[0].rating))
        await db.commit()
        for puzzle, theme in ((rated[0], "pin"), (rated[1], "fork"), (rated[2], "skewer")):
            await db.execute(text("INSERT INTO puzzle_themes (puzzle_id, theme) VALUES (:p, :t)"),
                             {"p": puzzle.id, "t": theme})
        await db.commit()
        return [p.id for p in rated]


async def _shape(pg) -> tuple[str, int, int, list[str]]:
    """(is_nullable, rows without a rating, rows whose copy differs from the puzzle, CHECKs left on the table)."""
    async with pg() as db:
        nullable = await db.scalar(text("SELECT is_nullable FROM information_schema.columns "
                                        "WHERE table_name = 'puzzle_themes' AND column_name = 'rating'"))
        empty = await db.scalar(text("SELECT count(*) FROM puzzle_themes WHERE rating IS NULL"))
        differ = await db.scalar(text("SELECT count(*) FROM puzzle_themes t JOIN puzzles p ON p.id = t.puzzle_id "
                                      "WHERE t.rating <> p.rating"))
        checks = list((await db.execute(text(
            "SELECT conname FROM pg_constraint WHERE conrelid = 'puzzle_themes'::regclass AND contype = 'c'"))).scalars())
    return nullable, empty, differ, checks


async def test_unfilled_rows_are_filled_and_the_column_becomes_not_null(pg):
    await _old_shape_with_unfilled_rows(pg)
    assert (await _shape(pg))[:2] == ("YES", 3)
    await _run()
    assert await _shape(pg) == ("NO", 0, 0, [])
    await _run()                                        # a repeated run (the migrate loop) changes nothing
    assert await _shape(pg) == ("NO", 0, 0, [])


async def test_a_row_without_a_rating_after_the_fill_fails_the_run_and_the_next_run_fills_it(pg):
    ids = await _old_shape_with_unfilled_rows(pg)
    await _run(STEPS[:1])                               # the fill
    async with pg() as db:                              # a writer that left the rating out, before the CHECK
        await db.execute(text("INSERT INTO puzzle_themes (puzzle_id, theme) VALUES (:p, 'mate_in_1')"), {"p": ids[1]})
        await db.commit()
    with pytest.raises(DBAPIError, match="check constraint"):
        await _run(STEPS[1:])                           # VALIDATE refuses: no NOT NULL on unproved data
    assert (await _shape(pg))[:2] == ("YES", 1)
    await _run()
    assert await _shape(pg) == ("NO", 0, 0, [])


async def test_a_write_and_a_pick_go_on_while_the_check_is_validated(pg):
    """VALIDATE holds SHARE UPDATE EXCLUSIVE: a pick and an insert in another transaction are not queued behind it."""
    ids = await _old_shape_with_unfilled_rows(pg)
    await _run(STEPS[:3])                               # filled, CHECK added NOT VALID
    engine = _engine()
    try:
        async with engine.connect() as holder:
            await holder.execute(text("SET lock_timeout = '2s'"))
            await holder.execute(text(STEPS[3]))        # VALIDATE inside an open transaction: its lock stays held
            async with engine.connect() as other:
                await other.execute(text("SET lock_timeout = '1s'"))
                picked = await asyncio.wait_for(other.scalar(text(
                    "SELECT puzzle_id FROM puzzle_themes WHERE theme = 'fork' AND rating BETWEEN 0 AND 3000 LIMIT 1")), 5)
                await asyncio.wait_for(other.execute(text(
                    "INSERT INTO puzzle_themes (puzzle_id, theme, rating) VALUES (:p, 'deflection', 1200)"),
                    {"p": ids[2]}), 5)
                await other.commit()
            await holder.commit()
    finally:
        await engine.dispose()
    assert picked in ids
    await _run()
    assert await _shape(pg) == ("NO", 0, 0, [])
