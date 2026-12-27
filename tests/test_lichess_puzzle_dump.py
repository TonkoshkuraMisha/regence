# --- FILE: tests/test_lichess_puzzle_dump.py ---
"""
Loading the full open puzzle database (task 54.2, step 2): the dump is read as downloaded (.zst, standard library), the
quality floor keeps what it should, the load goes in chunks (present puzzles looked up per chunk, repeats inside a chunk
and across chunks skipped, a second run adds nothing), re-tagging honours its cap, and scripts/import_lichess_puzzles.py
counts, loads and re-tags as its arguments ask.
"""

import csv
import io
import itertools
from compression import zstd

import pytest
from sqlalchemy import Select, func, select, update

from scripts import import_lichess_puzzles, import_puzzles
from src.models.puzzle import Puzzle, PuzzleTheme
from src.services import puzzle_import, puzzle_stats
from src.services.puzzle_import import import_rows, meets_quality, read_subset, retag_outdated

ROWS = list(itertools.islice(read_subset(), 60))
FIELDS = list(ROWS[0])


def _write(path, rows, opener) -> None:
    buffer = io.StringIO(newline="")
    writer = csv.DictWriter(buffer, fieldnames=FIELDS)
    writer.writeheader()
    writer.writerows(rows)
    with opener(path, "wt", encoding="utf-8", newline="") as target:
        target.write(buffer.getvalue())


def _plain(path, mode, **kwargs):
    return open(path, mode.replace("t", ""), **kwargs)


def test_the_dump_is_read_as_downloaded_and_plain_csv_too(tmp_path):
    _write(tmp_path / "dump.csv.zst", ROWS[:5], zstd.open)
    _write(tmp_path / "dump.csv", ROWS[:5], _plain)
    assert list(read_subset(tmp_path / "dump.csv.zst")) == ROWS[:5]
    assert list(read_subset(tmp_path / "dump.csv")) == ROWS[:5]


@pytest.mark.parametrize(("field", "value", "passes"), [
    ("RatingDeviation", str(puzzle_import.MAX_RATING_DEVIATION), True),
    ("RatingDeviation", str(puzzle_import.MAX_RATING_DEVIATION + 1), False),
    ("Popularity", str(puzzle_import.MIN_POPULARITY), True),
    ("Popularity", str(puzzle_import.MIN_POPULARITY - 1), False),
    ("NbPlays", str(puzzle_import.MIN_PLAYS), True),
    ("NbPlays", str(puzzle_import.MIN_PLAYS - 1), False),
])
def test_the_quality_floor_is_inclusive_at_each_bound(field, value, passes):
    row = {**ROWS[0], "RatingDeviation": "75", "Popularity": "90", "NbPlays": "500", field: value}
    assert meets_quality(row) is passes


async def test_the_load_goes_in_chunks_and_skips_repeats_and_present_puzzles(db_session, monkeypatch):
    monkeypatch.setattr(puzzle_import, "BATCH", 3)
    # Chunks of 3: [R0, R1, R0] repeats inside one chunk, [R2, R3, R1] across chunks, then [R4, R5, R6].
    rows = [ROWS[0], ROWS[1], ROWS[0], ROWS[2], ROWS[3], ROWS[1], *ROWS[4:7]]
    assert await import_rows(db_session, rows) == (7, 2)
    assert await import_rows(db_session, [*ROWS[:7], *ROWS[7:10]]) == (3, 7)
    assert await db_session.scalar(select(func.count()).select_from(Puzzle)) == 10
    assert await puzzle_stats.stage_counts(db_session)  # rebuilt after the load


class _LockTimeout(Exception):
    """A driver error as asyncpg raises it for lock_timeout (SQLSTATE 55P03)."""

    sqlstate = "55P03"


@pytest.mark.parametrize("refusals, loads", [(3, True), (puzzle_import.MARK_STALE_ATTEMPTS, False)])
async def test_a_load_waits_out_a_summary_rebuild(db_session, monkeypatch, refusals, loads):
    """27.12 (task 39.219): a deploy rebuilt the summary under its table lock, a chunk's stale mark gave up at
    lock_timeout, and the whole load died at 5.8 of 6.2 million rows. The mark is retried, with nothing of the chunk
    lost; past MARK_STALE_ATTEMPTS the refusal is raised."""
    from sqlalchemy.exc import DBAPIError

    real_mark = puzzle_stats.mark_stale
    calls = [0]

    async def rebuild_in_progress(db):
        calls[0] += 1
        if calls[0] <= refusals:
            raise DBAPIError("INSERT INTO puzzle_theme_stats", {}, _LockTimeout())
        await real_mark(db)

    monkeypatch.setattr(puzzle_stats, "mark_stale", rebuild_in_progress)
    monkeypatch.setattr(puzzle_import, "MARK_STALE_RETRY_S", 0)
    if loads:
        assert await import_rows(db_session, ROWS[:5], refresh_summary=False) == (5, 0)
        assert await db_session.scalar(select(func.count(Puzzle.id))) == 5
    else:
        with pytest.raises(DBAPIError):
            await import_rows(db_session, ROWS[:5], refresh_summary=False)


async def test_a_load_does_not_keep_the_added_puzzles_in_the_session(db_session):
    await import_rows(db_session, ROWS[:20])
    assert not any(isinstance(obj, Puzzle) for obj in db_session.identity_map.values())


async def test_retagging_stops_at_its_cap_and_the_next_run_continues(db_session, monkeypatch):
    monkeypatch.setattr(puzzle_import, "BATCH", 5)
    await import_rows(db_session, ROWS[:12])
    await db_session.execute(update(Puzzle).values(tag_version=0))
    await db_session.commit()
    assert await retag_outdated(db_session, limit=5) == 5
    assert await retag_outdated(db_session, limit=5) == 5
    assert await retag_outdated(db_session) == 2
    assert await retag_outdated(db_session) == 0


async def test_the_deploy_caps_its_retagging(db_session, monkeypatch):
    seen = {}

    async def retag(db, **kwargs):
        seen.update(kwargs)
        return 0

    async def no_rows(db, rows, *args, **kwargs):
        return 0, 0

    async def no_drills(db, rows):
        return {"added": 0}

    monkeypatch.setattr(import_puzzles, "retag_outdated", retag)
    monkeypatch.setattr(import_puzzles, "import_rows", no_rows)
    monkeypatch.setattr(import_puzzles, "import_drills", no_drills)
    monkeypatch.setattr(import_puzzles, "AsyncSessionLocal", lambda: _Same(db_session))
    monkeypatch.setattr("sys.argv", ["import_puzzles"])
    await import_puzzles.main()
    assert seen["limit"] == import_puzzles.RETAG_AT_DEPLOY


class _Same:
    """An async context manager that yields the test's session in place of the script's own."""

    def __init__(self, db):
        self.db = db

    async def __aenter__(self):
        return self.db

    async def __aexit__(self, *exc):
        return False


async def test_the_dump_script_counts_loads_and_retags(db_session, monkeypatch, tmp_path):
    rows = [dict(row) for row in ROWS[:10]]
    for row in rows[:4]:
        row["Popularity"] = str(puzzle_import.MIN_POPULARITY - 1)  # below the floor
    dump = tmp_path / "lichess_db_puzzle.csv.zst"
    _write(dump, rows, zstd.open)
    monkeypatch.setattr(import_lichess_puzzles, "AsyncSessionLocal", lambda: _Same(db_session))

    counted = await import_lichess_puzzles.run(dump, limit=None, count_only=True, retag=False)
    assert counted == {"read": 10, "passed": 6}
    assert await db_session.scalar(select(func.count()).select_from(Puzzle)) == 0

    loaded = await import_lichess_puzzles.run(dump, limit=4, count_only=False, retag=False)
    assert loaded["added"] == 4 and loaded["summary_rows"] > 0
    again = await import_lichess_puzzles.run(dump, limit=None, count_only=False, retag=False)
    assert (again["added"], again["skipped"]) == (2, 4)

    await db_session.execute(update(Puzzle).values(tag_version=0))
    await db_session.commit()
    retagged = await import_lichess_puzzles.run(None, limit=None, count_only=False, retag=True)
    assert retagged["retagged"] == 6 and retagged["summary_rows"] > 0
    assert await puzzle_stats.stage_counts(db_session)


@pytest.mark.parametrize("argv", [
    ["--count", "--retag", "dump.csv.zst"],
    ["--count"],
    ["--limit", "0", "dump.csv.zst"],
    [],
])
async def test_the_dump_script_refuses_arguments_it_would_misread(argv, monkeypatch):
    monkeypatch.setattr("sys.argv", ["import_lichess_puzzles", *argv])
    with pytest.raises(SystemExit) as refused:
        await import_lichess_puzzles.main()
    assert refused.value.code == 2


async def test_the_dump_script_rebuilds_after_a_load_even_when_a_deploy_rebuilt_midway(db_session, monkeypatch, tmp_path):
    dump = tmp_path / "lichess_db_puzzle.csv.zst"
    _write(dump, ROWS[:10], zstd.open)
    monkeypatch.setattr(import_lichess_puzzles, "AsyncSessionLocal", lambda: _Same(db_session))
    real_import = import_lichess_puzzles.import_rows

    async def import_with_a_deploy_midway(db, rows, **kwargs):
        result = await real_import(db, rows, **kwargs)
        await puzzle_stats.refresh(db)  # stands for a deploy that rebuilt the summary before the load ended
        await real_import(db, ROWS[10:15], **kwargs)  # ...and the load went on
        return result[0] + 5, result[1]

    monkeypatch.setattr(import_lichess_puzzles, "import_rows", import_with_a_deploy_midway)
    loaded = await import_lichess_puzzles.run(dump, limit=None, count_only=False, retag=False)
    assert loaded["summary_rows"] > 0
    assert not await puzzle_stats.needs_refresh(db_session)
    assert sum((await puzzle_stats.stage_counts(db_session)).values()) == await db_session.scalar(
        select(func.count()).select_from(PuzzleTheme))


async def test_each_retag_batch_starts_after_the_last_one(db_session, monkeypatch):
    """
    Cold audit 27.12 (task 39.197): without a cursor every batch walked again past every puzzle already re-tagged - a
    full --retag of millions read billions of rows. Each batch's query now starts after the previous batch's last id.
    """
    monkeypatch.setattr(puzzle_import, "BATCH", 5)
    await import_rows(db_session, ROWS[:12])
    await db_session.execute(update(Puzzle).values(tag_version=0))
    await db_session.commit()
    ids = list((await db_session.execute(select(Puzzle.id).order_by(Puzzle.id))).scalars())
    bounds: list[str] = []
    original = db_session.execute

    async def recording(statement, *args, **kwargs):
        text = str(statement.compile(compile_kwargs={"literal_binds": True})) if isinstance(statement, Select) else ""
        if "puzzles.tag_version <" in text:
            bounds.append(text.split("puzzles.id >")[1].split()[0])
        return await original(statement, *args, **kwargs)

    monkeypatch.setattr(db_session, "execute", recording)
    assert await retag_outdated(db_session) == 12
    assert bounds == ["0", str(ids[4]), str(ids[9]), str(ids[11])]
