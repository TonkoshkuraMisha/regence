"""
The rating copied into puzzle_themes (task 54.2 b): a pick by theme and rating window walks one index,
ix_puzzle_themes_pick (theme, rating, puzzle_id), instead of probing the theme on every puzzle of the rating band. The
import and re-tagging write the copy with each row; the rows older than the column are filled by
puzzle_import.backfill_theme_ratings in the deploy's puzzles job; until then the windows skip them and only the last,
unbounded, pick reaches them (puzzles.pick_puzzle).
"""
import pytest
from sqlalchemy import func, select, update
from sqlalchemy.exc import DBAPIError

from src.models.puzzle import Puzzle, PuzzleTheme
from src.services import puzzle_import, puzzles
from src.services.puzzle_import import backfill_theme_ratings, import_rows, read_subset, retag_outdated

ROWS = list(read_subset())[:30]


async def _mismatched(db) -> int:
    """Theme rows whose copy is missing or differs from the puzzle's rating."""
    return await db.scalar(select(func.count()).select_from(PuzzleTheme).join(Puzzle, Puzzle.id == PuzzleTheme.puzzle_id)
                           .where((PuzzleTheme.rating.is_(None)) | (PuzzleTheme.rating != Puzzle.rating)))


async def test_the_import_writes_the_rating_with_each_theme_row(db_session):
    await import_rows(db_session, ROWS)
    assert await db_session.scalar(select(func.count()).select_from(PuzzleTheme)) > 0
    assert await _mismatched(db_session) == 0


async def test_re_tagging_writes_the_rating_too(db_session):
    await import_rows(db_session, ROWS)
    await db_session.execute(update(Puzzle).values(tag_version=0))
    await db_session.commit()
    assert await retag_outdated(db_session) == len(ROWS)
    assert await _mismatched(db_session) == 0


async def test_the_backfill_fills_old_rows_span_by_span_and_then_has_nothing_to_do(db_session, monkeypatch):
    await import_rows(db_session, ROWS)
    rows = await db_session.scalar(select(func.count()).select_from(PuzzleTheme))
    await db_session.execute(update(PuzzleTheme).values(rating=None))      # the rows as the migration found them
    await db_session.commit()
    monkeypatch.setattr(puzzle_import, "BACKFILL_SPAN", 3)                # many spans over 30 puzzles
    assert await backfill_theme_ratings(db_session) == rows
    assert await _mismatched(db_session) == 0
    assert await backfill_theme_ratings(db_session) == 0                  # idempotent: the next deploy fills nothing


async def test_a_pick_by_theme_keeps_to_the_rating_window(db_session):
    await import_rows(db_session, ROWS)
    theme, target = (await db_session.execute(
        select(PuzzleTheme.theme, PuzzleTheme.rating).order_by(PuzzleTheme.puzzle_id).limit(1))).one()
    for _ in range(10):
        puzzle = await puzzles.pick_puzzle(db_session, puzzles.Guest("g", puzzle_rating=target), theme=theme)
        assert theme in await db_session.scalars(select(PuzzleTheme.theme).where(PuzzleTheme.puzzle_id == puzzle.id))
        assert abs(puzzle.rating - target) <= puzzles.RATING_WINDOWS[0]


async def test_rows_not_filled_yet_are_still_reached_by_the_unbounded_pick(db_session):
    await import_rows(db_session, ROWS)
    theme = await db_session.scalar(select(PuzzleTheme.theme).order_by(PuzzleTheme.puzzle_id).limit(1))
    await db_session.execute(update(PuzzleTheme).values(rating=None))
    await db_session.commit()
    puzzle = await puzzles.pick_puzzle(db_session, puzzles.Guest("g"), theme=theme)
    assert theme in await db_session.scalars(select(PuzzleTheme.theme).where(PuzzleTheme.puzzle_id == puzzle.id))


async def test_a_pick_by_theme_leaves_out_the_puzzles_solved_recently(db_session, monkeypatch):
    await import_rows(db_session, ROWS)
    theme = await db_session.scalar(select(PuzzleTheme.theme).group_by(PuzzleTheme.theme)
                                    .having(func.count() >= 3).order_by(PuzzleTheme.theme).limit(1))
    ids = list(await db_session.scalars(select(PuzzleTheme.puzzle_id).where(PuzzleTheme.theme == theme)))
    fresh = ids[-1]

    async def solved_all_but_one(db, solver):
        return ids[:-1]

    monkeypatch.setattr(puzzles, "_recent_ids", solved_all_but_one)
    for _ in range(5):
        assert (await puzzles.pick_puzzle(db_session, puzzles.Guest("g"), theme=theme)).id == fresh


class _Deadlock(Exception):
    sqlstate = "40P01"


async def test_a_span_refused_by_a_deadlock_is_tried_again(db_session, monkeypatch):
    await import_rows(db_session, ROWS)
    await db_session.execute(update(PuzzleTheme).values(rating=None))
    await db_session.commit()
    monkeypatch.setattr(puzzle_import, "MARK_STALE_RETRY_S", 0)
    real_execute = db_session.execute
    refusals = [DBAPIError("UPDATE puzzle_themes", {}, _Deadlock())]

    async def refused_once(statement, *args, **kwargs):
        if refusals and statement.is_dml:
            raise refusals.pop()
        return await real_execute(statement, *args, **kwargs)

    monkeypatch.setattr(db_session, "execute", refused_once)
    assert await backfill_theme_ratings(db_session) > 0 and not refusals
    assert await _mismatched(db_session) == 0


async def test_another_database_error_in_the_backfill_is_raised(db_session, monkeypatch):
    await import_rows(db_session, ROWS)
    await db_session.execute(update(PuzzleTheme).values(rating=None))
    await db_session.commit()
    real_execute = db_session.execute

    async def broken(statement, *args, **kwargs):
        if statement.is_dml:
            raise DBAPIError("UPDATE puzzle_themes", {}, Exception("disk full"))
        return await real_execute(statement, *args, **kwargs)

    monkeypatch.setattr(db_session, "execute", broken)
    with pytest.raises(DBAPIError):
        await backfill_theme_ratings(db_session)



async def _section_of_first_theme(db_session) -> tuple[str, list[str]]:
    from src.services.themes import THEMES, THEMES_BY_CODE

    theme = await db_session.scalar(select(PuzzleTheme.theme).where(PuzzleTheme.theme.in_(THEMES_BY_CODE))
                                    .order_by(PuzzleTheme.puzzle_id).limit(1))
    section = THEMES_BY_CODE[theme].section
    return section, [t.code for t in THEMES if t.section == section]


async def test_a_mixed_training_pick_reads_the_rating_window_from_the_copy(db_session):
    """Task 54.2: the mixed selection by section filters the band on puzzle_themes.rating (one index range per theme).
    Every copy but one puzzle's is moved far away: the windowed pick finds only that puzzle."""
    await import_rows(db_session, ROWS)
    section, codes = await _section_of_first_theme(db_session)
    near = await db_session.scalar(select(PuzzleTheme.puzzle_id).where(PuzzleTheme.theme.in_(codes)).limit(1))
    await db_session.execute(update(PuzzleTheme).where(PuzzleTheme.puzzle_id != near).values(rating=9000))
    await db_session.execute(update(PuzzleTheme).where(PuzzleTheme.puzzle_id == near).values(rating=1500))
    await db_session.commit()
    guest = puzzles.Guest("g", puzzle_rating=1500)
    for _ in range(5):
        puzzle, stage = await puzzles.pick_training(db_session, guest, section=section)
        assert (puzzle.id, stage) == (near, None)


async def test_a_mixed_training_pick_reaches_rows_not_filled_yet(db_session):
    await import_rows(db_session, ROWS)
    section, codes = await _section_of_first_theme(db_session)
    await db_session.execute(update(PuzzleTheme).values(rating=None))
    await db_session.commit()
    puzzle, _ = await puzzles.pick_training(db_session, puzzles.Guest("g"), section=section)
    assert set(codes) & set(await db_session.scalars(select(PuzzleTheme.theme).where(PuzzleTheme.puzzle_id == puzzle.id)))
