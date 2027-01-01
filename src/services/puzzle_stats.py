# --- FILE: src/services/puzzle_stats.py ---
"""
The puzzle catalogue summary (task 54.2): how many puzzles every theme has at every stage, and the showcase of each
theme at each stage - the ids of its most popular puzzles in the showcase order (``showcase_order``).

Why a summary: with the full open puzzle database (6.2 million puzzles, task 54.2) these values cost too much to compute
on a request. Measured on 6.1 million puzzles (27.12.2026): the GROUP BY over puzzle_themes x puzzles took 16 s on every
API process's first request, a theme's showcase up to 1.4 s. The summary is a few hundred rows of the
puzzle_theme_stats table (src/models/puzzle.py), read in a millisecond.

Where it comes from: ``refresh`` derives the whole summary from the puzzles and puzzle_themes tables in one pass and
replaces it in one transaction (readers see either the old or the new summary). On PostgreSQL it takes an exclusive
lock on the summary table before it reads: two refreshes at once (a manual import beside the deploy's) run one after the
other instead of colliding on the primary key, and a writer that marks the summary stale (below) waits for it or is
waited for, so its rows are either counted or leave the mark behind.

Freshness: the puzzle database changes only by import and re-tagging (src/services/puzzle_import.py). Every chunk they
commit also marks the summary stale (``mark_stale``: the marker row STALE_THEME, in the same transaction), and a run
that changed something rebuilds the summary at the end, which drops the mark. Meanwhile the readers keep serving the
previous summary - its counts only lag, and its showcase ids name puzzles that still exist (puzzles are never deleted;
puzzles.demo_puzzles reads them joined with the theme, which a re-tagging may have taken away) - so a load of hours
never sends the puzzle page to the slow live computation. A run that is interrupted, or a deploy that rebuilt the
summary in the middle of a long load, leaves the mark: scripts/import_puzzles.py (every deploy) and
scripts/import_lichess_puzzles.py rebuild a summary that ``needs_refresh`` - marked, or empty (the first deploy after
the migration f1c8a3d6b2e9). A future migration that changes puzzles or their themes must mark it the same way.

The readers (``stage_counts``, ``showcase_ids``) answer None while the summary has no rows - a fresh database, or tests
that add puzzles directly - and their callers (src/services/puzzles.py) then compute the same values live, as before
the summary existed. tests/test_puzzle_stats.py proves that the summary and the live computation agree.
"""

from typing import Any

from sqlalchemy import ColumnElement, delete, exists, func, select, text
from sqlalchemy.dialects.postgresql import insert as postgresql_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.ext.asyncio import AsyncSession

from src.db.dialect import take_lock
from src.models.puzzle import Puzzle, PuzzleTheme, PuzzleThemeStat

# Puzzles kept in a showcase: the most any caller shows (puzzles.demo_puzzles shows 2, a mode card 1); a few spare.
SHOWCASE_SIZE = 4
# The marker row "the summary is stale": a theme code no registry theme has (themes are non-empty codes) at stage 0
# (stages start at 1). The readers never see it.
STALE_THEME = ""
STALE_STAGE = 0


def showcase_order() -> tuple[ColumnElement[Any], ...]:
    """
    The order of a showcase - the puzzles that present a theme or a goal (puzzles.demo_puzzles; the puzzle page's cards,
    src/services/puzzle_previews.py): the easiest stage first, then the most popular and the most played; the id
    settles a tie, so a showcase stays the same until the database changes. The index ix_puzzles_showcase follows it.
    """
    return Puzzle.stage.asc(), Puzzle.popularity.desc(), Puzzle.plays.desc(), Puzzle.id.asc()


async def refresh(db: AsyncSession) -> int:
    """
    Recomputes the whole summary from puzzles and puzzle_themes and commits it; returns the number of (theme, stage)
    rows. One query: the count of each partition and the rank of each puzzle in it come from window functions. The
    rebuilt summary has no stale mark.
    """
    if db.get_bind().dialect.name == "postgresql":
        # Before the read (see the module docstring): a second refresh waits here, and its read and DELETE then see the
        # first one's committed rows; a writer's mark_stale waits for this commit, or this lock for the writer's.
        await take_lock(db, text("LOCK TABLE puzzle_theme_stats IN EXCLUSIVE MODE"))
    partition = (PuzzleTheme.theme, Puzzle.stage)
    ranked = (
        select(
            PuzzleTheme.theme, Puzzle.stage, Puzzle.id,
            func.row_number().over(partition_by=partition, order_by=showcase_order()[1:]).label("rank"),
            func.count().over(partition_by=partition).label("puzzles"),
        )
        .join(Puzzle, Puzzle.id == PuzzleTheme.puzzle_id)
        .subquery()
    )
    rows = await db.execute(
        select(ranked.c.theme, ranked.c.stage, ranked.c.id, ranked.c.puzzles)
        .where(ranked.c.rank <= SHOWCASE_SIZE)
        .order_by(ranked.c.theme, ranked.c.stage, ranked.c.rank)
    )
    summary: dict[tuple[str, int], PuzzleThemeStat] = {}
    for theme, stage, puzzle_id, puzzles in rows:
        stat = summary.get((theme, stage))
        if stat is None:
            stat = summary[(theme, stage)] = PuzzleThemeStat(theme=theme, stage=stage, puzzles=puzzles, showcase=[])
        stat.showcase = [*stat.showcase, puzzle_id]
    await db.execute(delete(PuzzleThemeStat))
    db.add_all(summary.values())
    await db.commit()
    return len(summary)


def _real() -> ColumnElement[bool]:
    """The summary's own rows: everything but the stale mark."""
    return PuzzleThemeStat.stage != STALE_STAGE


async def mark_stale(db: AsyncSession) -> None:
    """
    Marks the summary stale inside the caller's transaction (not committed here): an import or re-tagging calls it with
    every chunk it writes. Idempotent - an existing mark is left as it is (ON CONFLICT DO NOTHING).
    """
    dialect = db.get_bind().dialect.name
    insert_ = postgresql_insert if dialect == "postgresql" else sqlite_insert
    await db.execute(
        insert_(PuzzleThemeStat)
        .values(theme=STALE_THEME, stage=STALE_STAGE, puzzles=0, showcase=[])
        .on_conflict_do_nothing(index_elements=["theme", "stage"])
    )


async def is_empty(db: AsyncSession) -> bool:
    """True while the summary has no rows of its own (a fresh database, or before the first refresh)."""
    return not await db.scalar(select(exists().where(_real())))


async def needs_refresh(db: AsyncSession) -> bool:
    """True when the summary is marked stale or has no rows of its own."""
    marked = await db.scalar(select(exists().where(PuzzleThemeStat.stage == STALE_STAGE)))
    return bool(marked) or await is_empty(db)


async def stage_counts(db: AsyncSession) -> dict[tuple[str, int], int] | None:
    """(theme, stage) -> number of puzzles from the summary; None while the summary has no rows of its own."""
    rows = (await db.execute(
        select(PuzzleThemeStat.theme, PuzzleThemeStat.stage, PuzzleThemeStat.puzzles).where(_real())
    )).all()
    if not rows:
        return None
    return {(theme, stage): puzzles for theme, stage, puzzles in rows}


async def showcase_ids(db: AsyncSession, theme: str) -> list[int] | None:
    """
    The theme's showcase from the summary: the showcases of its stages joined from the easiest, cut to SHOWCASE_SIZE -
    exactly the first puzzles the showcase order gives over all of the theme's puzzles (an easiest stage with a single
    puzzle is followed by the next stage's best). An empty list - the theme has no puzzles; None - the summary is
    empty.
    """
    showcases = (await db.execute(
        select(PuzzleThemeStat.showcase).where(PuzzleThemeStat.theme == theme, _real()).order_by(PuzzleThemeStat.stage)
    )).scalars().all()
    if showcases:
        return [puzzle_id for showcase in showcases for puzzle_id in showcase][:SHOWCASE_SIZE]
    return None if await is_empty(db) else []
