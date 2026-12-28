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
from src.services import puzzle_import as puzzle_import_module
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


def _puzzle(source_id: str, stage: int, popularity: int = 90, plays: int = 500, theme: str = "fork") -> Puzzle:
    puzzle = Puzzle(source="test", source_id=source_id, fen=SAMPLE[0]["FEN"], moves=SAMPLE[0]["Moves"], rating=1500,
                    popularity=popularity, plays=plays, stage=stage, tag_version=0)
    puzzle.themes = [PuzzleTheme(theme=theme, rating=puzzle.rating)]
    return puzzle


async def test_ties_and_a_short_easiest_stage_give_the_live_showcase(db_session):
    # Stage 2 rows go in first, so insertion order is not the showcase order; stage 1 has a single puzzle, so the
    # showcase continues into stage 2, where popularity and plays tie and only the id decides.
    db_session.add_all(_puzzle(f"S2-{i}", stage=2) for i in range(5))
    db_session.add(_puzzle("S1", stage=1, popularity=10))
    db_session.add(_puzzle("S3", stage=3, popularity=100))
    await db_session.commit()
    await puzzle_stats.refresh(db_session)
    showcase = await puzzle_stats.showcase_ids(db_session, "fork")
    live = await _live_showcase(db_session, "fork")
    assert showcase == live
    stages = {p.id: p.stage for p in (await db_session.execute(select(Puzzle))).scalars()}
    assert [stages[i] for i in showcase] == [1, 2, 2, 2]
    assert showcase[1:] == sorted(showcase[1:])
    assert await puzzle_stats.stage_counts(db_session) == {("fork", 1): 1, ("fork", 2): 5, ("fork", 3): 1}


async def test_an_interrupted_import_keeps_serving_the_old_summary_marked_stale(db_session, monkeypatch):
    await import_rows(db_session, SAMPLE[:50])
    assert not await puzzle_stats.needs_refresh(db_session)
    before = await puzzle_stats.stage_counts(db_session)

    async def killed(db):  # the process dies after the last batch was committed, before the rebuild
        raise RuntimeError("killed")

    monkeypatch.setattr(puzzle_stats, "refresh", killed)
    try:
        await import_rows(db_session, SAMPLE[50:100])
    except RuntimeError:
        pass
    # The page keeps the previous summary (no slow live computation), and the next deploy sees the mark.
    assert await puzzle_stats.stage_counts(db_session) == before
    assert await puzzle_stats.needs_refresh(db_session)
    monkeypatch.undo()
    await puzzle_stats.refresh(db_session)
    assert not await puzzle_stats.needs_refresh(db_session)
    assert await puzzle_stats.stage_counts(db_session) == await _live_counts(db_session)


async def test_an_interrupted_retagging_leaves_the_summary_marked_stale(db_session, monkeypatch):
    await import_rows(db_session, SAMPLE[:50])
    await db_session.execute(update(Puzzle).values(tag_version=0))
    await db_session.commit()

    async def killed(db):
        raise RuntimeError("killed")

    monkeypatch.setattr(puzzle_stats, "refresh", killed)
    try:
        await retag_outdated(db_session)
    except RuntimeError:
        pass
    assert await puzzle_stats.needs_refresh(db_session) and not await puzzle_stats.is_empty(db_session)


async def test_a_rebuild_in_the_middle_of_a_long_load_does_not_end_it_short(db_session, monkeypatch):
    # A deploy rebuilds the summary while a long load runs; the load's later chunks mark it again, so its own end (or
    # the next deploy, if it dies) brings the summary up to the full table.
    monkeypatch.setattr(puzzle_import_module, "BATCH", 10)
    added, _ = await import_rows(db_session, SAMPLE[:20], refresh_summary=False)
    await puzzle_stats.refresh(db_session)  # the deploy's rebuild in the middle
    assert not await puzzle_stats.needs_refresh(db_session)
    added += (await import_rows(db_session, SAMPLE[20:40], refresh_summary=False))[0]
    assert added == 40
    assert await puzzle_stats.needs_refresh(db_session)  # the rest of the load marked it again
    await puzzle_stats.refresh(db_session)
    assert await puzzle_stats.stage_counts(db_session) == await _live_counts(db_session)


async def test_the_stale_mark_is_never_a_theme_to_the_readers(db_session):
    await import_rows(db_session, SAMPLE[:30])
    await puzzle_stats.mark_stale(db_session)
    await puzzle_stats.mark_stale(db_session)  # idempotent
    await db_session.commit()
    counts = await puzzle_stats.stage_counts(db_session)
    assert counts and all(theme and stage > 0 for theme, stage in counts)
    assert await puzzle_stats.showcase_ids(db_session, puzzle_stats.STALE_THEME) == []


async def test_the_deploy_script_rebuilds_the_summary_once_after_all_steps(db_session, monkeypatch):
    from scripts import import_puzzles

    calls = []
    real_refresh = puzzle_stats.refresh

    async def counted(db):
        calls.append(1)
        return await real_refresh(db)

    monkeypatch.setattr(puzzle_stats, "refresh", counted)
    monkeypatch.setattr(import_puzzles, "AsyncSessionLocal", lambda: _Same(db_session))
    monkeypatch.setattr(import_puzzles, "import_drills", _no_drills)
    monkeypatch.setattr("sys.argv", ["import_puzzles", "--limit", "30"])
    await import_puzzles.main()
    assert calls == [1]
    assert await puzzle_stats.stage_counts(db_session) == await _live_counts(db_session)
    await import_puzzles.main()  # nothing new: the summary stays, no rebuild
    assert calls == [1]


class _Same:
    """An async context manager that yields the test's session (the script opens its own otherwise)."""

    def __init__(self, db):
        self.db = db

    async def __aenter__(self):
        return self.db

    async def __aexit__(self, *exc):
        return False


async def _no_drills(db, rows):
    return {"added": 0}


async def test_the_puzzle_of_the_day_handles_gaps_in_the_ids(db_session):
    # Suitable puzzles far apart in the id range, unsuitable ones between: every day lands on a suitable one, and a
    # pivot past the last unsuitable run reaches the highest suitable id.
    suitable = dict(popularity=service.DAILY_POPULARITY, plays=500)
    rows = [_puzzle("A", 1, **suitable)] + [_puzzle(f"U{i}", 1, popularity=0) for i in range(40)] + [
        _puzzle("B", 1, **suitable)]
    for puzzle in rows:
        puzzle.rating = 1500
    db_session.add_all(rows)
    await db_session.commit()
    ids = {p.source_id: p.id for p in rows}
    chosen = {(await service.daily_puzzle(db_session, dt.date(2026, 1, 1) + dt.timedelta(days=d))).id for d in range(60)}
    assert chosen == {ids["A"], ids["B"]}
