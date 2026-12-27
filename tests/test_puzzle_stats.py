# --- FILE: tests/test_puzzle_stats.py ---
"""
The puzzle catalogue summary (task 54.2, src/services/puzzle_stats.py): it agrees with the live computation it replaces
(counts per theme and stage, every theme's showcase), it is refreshed by an import and a re-tagging that changed
something, the readers fall back to the live values while it is empty, and the puzzle of the day picked along the
primary key is suitable, the same all day and varies by day.
"""

import datetime as dt
import itertools

from sqlalchemy import delete, func, select, update

from src.models.puzzle import Puzzle, PuzzleTheme, PuzzleThemeStat
from src.services import puzzle_stats
from src.services import puzzles as service
from src.services.puzzle_import import import_rows, read_subset, retag_outdated
from src.services.puzzle_stats import SHOWCASE_SIZE, showcase_order
from src.services.themes import THEMES

API = "/api/v1/puzzles"
# A slice of the shipped subset: enough puzzles for many themes at several stages, quick to tag.
SAMPLE = list(itertools.islice(read_subset(), 400))


async def _live_counts(db) -> dict[tuple[str, int], int]:
    rows = await db.execute(
        select(PuzzleTheme.theme, Puzzle.stage, func.count()).join(Puzzle, Puzzle.id == PuzzleTheme.puzzle_id)
        .group_by(PuzzleTheme.theme, Puzzle.stage)
    )
    return {(theme, stage): count for theme, stage, count in rows}


async def _live_showcase(db, theme: str) -> list[int]:
    rows = await db.execute(
        select(Puzzle.id).join(PuzzleTheme).where(PuzzleTheme.theme == theme).order_by(*showcase_order())
        .limit(SHOWCASE_SIZE)
    )
    return list(rows.scalars())


async def test_the_summary_agrees_with_the_live_computation(db_session):
    added, _ = await import_rows(db_session, SAMPLE)
    assert added == len(SAMPLE)
    live = await _live_counts(db_session)
    assert await puzzle_stats.stage_counts(db_session) == live
    themed = {theme for theme, _ in live}
    assert len(themed) >= 20  # the sample really exercises many themes
    for theme in THEMES:
        showcase = await puzzle_stats.showcase_ids(db_session, theme.code)
        live_showcase = await _live_showcase(db_session, theme.code)
        assert showcase == live_showcase, theme.code
        assert (showcase == []) == (theme.code not in themed), theme.code


async def test_the_readers_answer_none_while_the_summary_is_empty(db_session):
    assert await puzzle_stats.stage_counts(db_session) is None
    assert await puzzle_stats.showcase_ids(db_session, "fork") is None
    await import_rows(db_session, SAMPLE[:50])
    await db_session.execute(delete(PuzzleThemeStat))
    await db_session.commit()
    assert await puzzle_stats.is_empty(db_session)
    assert await puzzle_stats.showcase_ids(db_session, "fork") is None


async def test_a_theme_without_puzzles_has_an_empty_showcase_once_the_summary_exists(db_session):
    await import_rows(db_session, SAMPLE[:50])
    counts = await puzzle_stats.stage_counts(db_session)
    assert counts
    empty = next(t.code for t in THEMES if all(theme != t.code for theme, _ in counts))
    assert await puzzle_stats.showcase_ids(db_session, empty) == []


async def test_the_service_gives_the_same_answers_from_the_summary_and_live(db_session):
    await import_rows(db_session, SAMPLE)
    from_summary_demo = {t.code: await service.demo_puzzles(db_session, t.code) for t in THEMES}
    service.reset_stage_counts()
    from_summary_counts = await service.stage_counts(db_session)
    await db_session.execute(delete(PuzzleThemeStat))
    await db_session.commit()
    live_demo = {t.code: await service.demo_puzzles(db_session, t.code) for t in THEMES}
    service.reset_stage_counts()
    live_counts = await service.stage_counts(db_session)
    service.reset_stage_counts()
    assert from_summary_demo == live_demo
    assert from_summary_counts == live_counts


async def test_an_import_that_adds_nothing_leaves_the_summary_and_one_that_adds_refreshes_it(db_session):
    await import_rows(db_session, SAMPLE[:100])
    before = await puzzle_stats.stage_counts(db_session)
    await import_rows(db_session, SAMPLE[:100])  # all present: nothing added
    assert await puzzle_stats.stage_counts(db_session) == before
    await import_rows(db_session, SAMPLE[100:200])
    after = await puzzle_stats.stage_counts(db_session)
    assert after != before and after == await _live_counts(db_session)


async def test_a_retagging_refreshes_the_summary(db_session):
    await import_rows(db_session, SAMPLE[:100])
    await db_session.execute(delete(PuzzleThemeStat))
    await db_session.execute(update(Puzzle).values(tag_version=0))
    await db_session.commit()
    assert await retag_outdated(db_session) == 100
    assert await puzzle_stats.stage_counts(db_session) == await _live_counts(db_session)


async def test_the_demo_route_serves_the_summary_showcase(client, db_session):
    await import_rows(db_session, SAMPLE)
    showcase = await puzzle_stats.showcase_ids(db_session, "fork")
    assert showcase
    first = await db_session.get(Puzzle, showcase[0])
    assert first is not None
    response = client.get(f"{API}/demo", params={"theme": "fork"})
    assert response.status_code == 200, response.text
    assert response.json()["examples"][0]["fen"] == first.fen


async def test_the_puzzle_of_the_day_is_suitable_stable_and_varies_by_day(db_session):
    await import_rows(db_session, SAMPLE)
    day = dt.date(2026, 12, 27)
    chosen = await service.daily_puzzle(db_session, day)
    assert chosen.popularity >= service.DAILY_POPULARITY
    assert service.DAILY_RATING[0] <= chosen.rating <= service.DAILY_RATING[1]
    assert (await service.daily_puzzle(db_session, day)).id == chosen.id
    days = {(await service.daily_puzzle(db_session, day + dt.timedelta(days=d))).id for d in range(30)}
    assert len(days) >= 10


async def test_the_puzzle_of_the_day_falls_back_to_any_puzzle(db_session):
    await import_rows(db_session, SAMPLE[:20])
    await db_session.execute(update(Puzzle).values(popularity=0))
    await db_session.commit()
    chosen = await service.daily_puzzle(db_session, dt.date(2026, 12, 27))
    assert chosen.popularity == 0
