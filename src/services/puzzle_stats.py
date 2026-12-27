# --- FILE: src/services/puzzle_stats.py ---
"""
The puzzle catalogue summary (task 54.2): how many puzzles every theme has at every stage, and the showcase of each
theme at each stage - the ids of its most popular puzzles in the showcase order (``showcase_order``).

Why a summary: with the full open puzzle database (6.2 million puzzles, task 54.2) these values cost too much to compute
on a request. Measured on 6.1 million puzzles (27.12.2026): the GROUP BY over puzzle_themes x puzzles took 16 s on every
API process's first request, a theme's showcase up to 1.4 s. The summary is a few hundred rows of the
puzzle_theme_stats table (src/models/puzzle.py), read in a millisecond.

Where it comes from: ``refresh`` derives the whole summary from the puzzles and puzzle_themes tables in one pass and
replaces it in one transaction (readers see either the old or the new summary); on PostgreSQL it first takes an
exclusive lock on the summary table, so two refreshes at once (a manual import beside the deploy's) run one after the
other instead of colliding on the primary key. The puzzle database changes only by import and re-tagging
(src/services/puzzle_import.py): the first write of either empties the summary in the same transaction (``clear``) and
a run that changed something rebuilds it, so an interrupted run leaves an empty summary, never a stale one;
scripts/import_puzzles.py rebuilds a summary that is still empty (the first deploy after the migration f1c8a3d6b2e9, or
after an interrupted run). A future migration that changes puzzles or their themes must empty it the same way.

The readers (``stage_counts``, ``showcase_ids``) answer None while the summary is empty - a fresh database, or tests
that add puzzles directly - and their callers (src/services/puzzles.py) then compute the same values live, as before
the summary existed. tests/test_puzzle_stats.py proves that the summary and the live computation agree.
"""

from typing import Any

from sqlalchemy import ColumnElement, delete, exists, func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from src.models.puzzle import Puzzle, PuzzleTheme, PuzzleThemeStat

# Puzzles kept in a showcase: the most any caller shows (puzzles.demo_puzzles shows 2, a mode card 1); a few spare.
SHOWCASE_SIZE = 4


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
    rows. One query: the count of each partition and the rank of each puzzle in it come from window functions.
    """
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
    if db.get_bind().dialect.name == "postgresql":
        # Serialises refreshes: a second one waits here, and its DELETE then sees the first one's committed rows.
        await db.execute(text("LOCK TABLE puzzle_theme_stats IN EXCLUSIVE MODE"))
    await db.execute(delete(PuzzleThemeStat))
    db.add_all(summary.values())
    await db.commit()
    return len(summary)


async def clear(db: AsyncSession) -> None:
    """
    Empties the summary inside the caller's transaction (not committed here): an import or re-tagging calls it with its
    first write, so the summary is never older than the puzzles it describes.
    """
    await db.execute(delete(PuzzleThemeStat))


async def is_empty(db: AsyncSession) -> bool:
    """True while the summary has no rows (a fresh database, or before the first refresh after the migration)."""
    return not await db.scalar(select(exists().select_from(PuzzleThemeStat)))


async def stage_counts(db: AsyncSession) -> dict[tuple[str, int], int] | None:
    """(theme, stage) -> number of puzzles from the summary; None while the summary is empty."""
    rows = (await db.execute(select(PuzzleThemeStat.theme, PuzzleThemeStat.stage, PuzzleThemeStat.puzzles))).all()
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
        select(PuzzleThemeStat.showcase).where(PuzzleThemeStat.theme == theme).order_by(PuzzleThemeStat.stage)
    )).scalars().all()
    if showcases:
        return [puzzle_id for showcase in showcases for puzzle_id in showcase][:SHOWCASE_SIZE]
    return None if await is_empty(db) else []
