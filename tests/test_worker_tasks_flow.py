"""
Celery tasks (src/worker/tasks.py) without Stockfish: services are replaced, the call order is checked,
retry when the engine pool is busy, behavior on failures and queueing of the tournament's next games.
Tasks are called directly (as functions) - each runs its own asyncio.run, as in a live worker;
the database is a file-based sqlite in the test's temp folder.
"""

import asyncio
import logging

import pytest
import redis
from celery.exceptions import Retry
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from src.models.base import Base
from src.models.imported_game import ImportedGame
from src.models.user import User
from src.services.engine_pool import EngineBusyError
from src.worker import tasks


@pytest.fixture(autouse=True)
def task_db(tmp_path, monkeypatch):
    """Each task gets a file-based sqlite database with the tables created."""
    url = f"sqlite+aiosqlite:///{(tmp_path / 'flow.db').as_posix()}"

    async def create():
        engine = create_async_engine(url)
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        await engine.dispose()

    asyncio.run(create())
    monkeypatch.setattr(tasks, "_task_database_url", lambda: url)
    return url


def _recorder(calls: list, name: str, result=None, error: Exception | None = None):
    async def fake(*args, **kwargs):
        calls.append(name)
        if error:
            raise error
        return result

    return fake


def _patch_analysis(monkeypatch, calls, *, index_error=None, puzzles_error=None, rival_error=None, match_error=None,
                    report=None):
    monkeypatch.setattr(tasks.position_index, "index_by_id", _recorder(calls, "index", error=index_error))
    monkeypatch.setattr(
        tasks.analysis_service, "analyze_full_game", _recorder(calls, "analyze", result=report or {"moves": []})
    )
    monkeypatch.setattr(tasks.personal_puzzles, "extract_for_game", _recorder(calls, "puzzles", error=puzzles_error))
    monkeypatch.setattr(tasks.engine_match, "evaluate_game", _recorder(calls, "match", error=match_error))
    monkeypatch.setattr(tasks.bot_memory, "record_rival_errors", _recorder(calls, "rival", error=rival_error))


def test_analyze_game_runs_all_steps_in_order(monkeypatch):
    calls: list[str] = []
    _patch_analysis(monkeypatch, calls, report={"moves": [1]})
    assert tasks.analyze_game_task(5) == {"moves": [1]}
    assert calls == ["index", "analyze", "puzzles", "match", "rival"]


def test_analyze_game_survives_side_step_failures(monkeypatch, caplog):
    calls: list[str] = []
    _patch_analysis(
        monkeypatch, calls, index_error=RuntimeError("i"), puzzles_error=RuntimeError("p"), rival_error=RuntimeError("r"),
        match_error=RuntimeError("m"),
    )
    with caplog.at_level(logging.ERROR):
        assert tasks.analyze_game_task(5) == {"moves": []}
    assert calls == ["index", "analyze", "puzzles", "match", "rival"]
    assert "Engine match evaluation failed" in caplog.text
    assert "Position indexing failed" in caplog.text
    assert "Personal puzzles extraction failed" in caplog.text
    assert "Bot rival errors update failed" in caplog.text


def test_analyze_game_returns_error_status_when_analysis_fails(monkeypatch):
    monkeypatch.setattr(tasks.position_index, "index_by_id", _recorder([], "index"))
    monkeypatch.setattr(tasks.analysis_service, "analyze_full_game", _recorder([], "a", error=RuntimeError("boom")))
    assert tasks.analyze_game_task(9) == {"game_id": 9, "status": "error"}


def test_analyze_game_retries_when_engine_busy_in_puzzles(monkeypatch):
    calls: list[str] = []
    _patch_analysis(monkeypatch, calls, puzzles_error=EngineBusyError("busy"))
    with pytest.raises((Retry, EngineBusyError)):
        tasks.analyze_game_task(5)


def test_analyze_imported_game_missing_row_gives_zero():
    assert tasks.analyze_imported_game_task(404) == 0


def test_analyze_imported_game_analyzes_and_extracts(monkeypatch, task_db):
    async def seed() -> int:
        engine = create_async_engine(task_db)
        async with async_sessionmaker(engine, expire_on_commit=False)() as db:
            user = User(username="imp_user", hashed_password="x")
            db.add(user)
            await db.flush()
            row = ImportedGame(user_id=user.id, source="pgn", external_id="x1", color="white", pgn="1. e4 *")
            db.add(row)
            await db.commit()
            row_id = row.id
        await engine.dispose()
        return row_id

    row_id = asyncio.run(seed())
    calls: list[str] = []
    monkeypatch.setattr(tasks.game_import, "analyze", _recorder(calls, "analyze"))
    monkeypatch.setattr(tasks.personal_puzzles, "extract_for_imported", _recorder(calls, "extract", result=3))
    assert tasks.analyze_imported_game_task(row_id) == 3
    assert calls == ["analyze", "extract"]


def test_analyze_imported_game_failure_gives_zero(monkeypatch):
    async def boom(_id):
        raise RuntimeError("x")

    monkeypatch.setattr(tasks, "_analyze_imported_game_async", boom)
    assert tasks.analyze_imported_game_task(1) == 0


def test_analyze_imported_game_retries_when_engine_busy(monkeypatch):
    async def busy(_id):
        raise EngineBusyError("busy")

    monkeypatch.setattr(tasks, "_analyze_imported_game_async", busy)
    with pytest.raises((Retry, EngineBusyError)):
        tasks.analyze_imported_game_task(1)


def test_simulate_tournament_game_queues_follow_ups(monkeypatch):
    monkeypatch.setattr(tasks.tournament_simulation, "simulate", _recorder([], "sim", result=[11, 12]))
    published: list[tuple] = []
    monkeypatch.setattr(
        tasks.simulate_tournament_game_task, "apply_async", lambda args=None, **kw: published.append((args, kw))
    )
    tasks.simulate_tournament_game_task(10)
    assert published == [((11,), {"retry": False}), ((12,), {"retry": False})]


def test_simulate_tournament_game_failure_is_logged_not_raised(monkeypatch, caplog):
    monkeypatch.setattr(tasks.tournament_simulation, "simulate", _recorder([], "sim", error=RuntimeError("x")))
    with caplog.at_level(logging.ERROR):
        assert tasks.simulate_tournament_game_task(10) is None
    assert "simulation failed" in caplog.text


def test_simulate_tournament_game_retries_when_engine_busy(monkeypatch):
    monkeypatch.setattr(tasks.tournament_simulation, "simulate", _recorder([], "sim", error=EngineBusyError("b")))
    with pytest.raises((Retry, EngineBusyError)):
        tasks.simulate_tournament_game_task(10)


def test_workout_reminders_returns_sent_count(monkeypatch, caplog):
    from src.services import workout

    monkeypatch.setattr(workout, "send_reminders", _recorder([], "w", result=4))
    with caplog.at_level(logging.INFO):
        assert tasks.workout_reminders() == 4
    assert "Workout reminders sent: 4" in caplog.text


@pytest.mark.parametrize("sent", [0, 2])
def test_arena_reminders(monkeypatch, sent):
    from src.services import arena

    monkeypatch.setattr(arena, "send_reminders", _recorder([], "a", result=sent))
    assert tasks.arena_reminders() == sent


def test_legends_week_start_returns_sent_count(monkeypatch, caplog):
    from src.services import legends_week

    monkeypatch.setattr(legends_week, "send_week_start", _recorder([], "l", result=3))
    with caplog.at_level(logging.INFO):
        assert tasks.legends_week_start() == 3
    assert "Legends week start notifications sent: 3" in caplog.text


def test_legends_week_start_is_scheduled_on_mondays():
    from src.worker.celery_app import celery_app

    entry = celery_app.conf.beat_schedule["legends-week-start"]
    assert entry["task"] == "legends_week_start" and "legends_week_start" in celery_app.tasks


def test_bot_selfplay_counts_games(monkeypatch):
    from src.services.bots import selfplay

    monkeypatch.setattr(selfplay, "run", _recorder([], "s", result=3))
    assert tasks.bot_selfplay() == 3


def test_bot_selfplay_skips_when_engine_busy(monkeypatch):
    from src.services.bots import selfplay

    monkeypatch.setattr(selfplay, "run", _recorder([], "s", error=EngineBusyError("b")))
    assert tasks.bot_selfplay() == 0


@pytest.mark.parametrize("count", [0, 5])
def test_archive_move_telemetry(monkeypatch, count):
    from src.services import telemetry_retention

    monkeypatch.setattr(telemetry_retention, "archive_old_moves", _recorder([], "t", result=count))
    assert tasks.archive_move_telemetry() == count


@pytest.mark.parametrize("result", [(0, 0), (3, 1)])
def test_index_missed_positions(monkeypatch, result):
    from src.services import position_index

    monkeypatch.setattr(position_index, "index_missed", _recorder([], "i", result=result))
    assert tasks.index_missed_positions() == result[0]


@pytest.mark.parametrize("result", [(0, 0), (4, 1)])
def test_evaluate_missed_telemetry(monkeypatch, result):
    from src.services import anticheat

    monkeypatch.setattr(anticheat, "evaluate_missed", _recorder([], "a", result=result))
    assert tasks.evaluate_missed_telemetry() == result[0]


@pytest.mark.parametrize("result", [(0, 0, 0), (3, 1, 2), (0, 0, 5)])
def test_evaluate_missed_engine_match(monkeypatch, result, caplog):
    monkeypatch.setattr(tasks.engine_match, "evaluate_missed", _recorder([], "m", result=result))
    with caplog.at_level(logging.INFO):
        assert tasks.evaluate_missed_engine_match() == result[0]
    # A sweep that only skips is logged too: it would mean the signal is dead.
    assert ("Engine match sweep" in caplog.text) == any(result)


class _Marks:
    """A stand-in for the Redis client of send_rereviews: SET NX EX and DELETE on a dict (the race is proved on a real
    Redis, tests/integration/test_engine_match_races.py)."""

    def __init__(self, marked=()):
        self.keys = {tasks.engine_match.rereview_key(game_id): 1 for game_id in marked}
        self.ttls = {}

    def set(self, key, value, nx=False, ex=None):
        if nx and key in self.keys:
            return None
        self.keys[key], self.ttls[key] = value, ex
        return True

    def delete(self, key):
        self.keys.pop(key, None)


def _published(monkeypatch, fail_on=None):
    sent = []

    def apply_async(args, retry):
        if args[0] == fail_on:
            raise ConnectionError("broker down")
        sent.append(args[0])

    monkeypatch.setattr(tasks.analyze_game_task, "apply_async", apply_async)
    return sent


def test_rereviews_skip_marked_games_and_stop_at_the_batch(monkeypatch):
    sent = _published(monkeypatch)
    marks = _Marks(marked=[2])
    ids = list(range(1, 30))

    assert tasks.send_rereviews(ids, marks) == tasks.engine_match.REREVIEW_BATCH
    assert sent == [1] + list(range(3, 3 + tasks.engine_match.REREVIEW_BATCH - 1))
    spacing_s = int(tasks.engine_match.REREVIEW_SPACING.total_seconds())
    assert all(marks.ttls[tasks.engine_match.rereview_key(game_id)] == spacing_s for game_id in sent)


def test_a_failed_publish_takes_its_mark_back_and_ends_the_run(monkeypatch, caplog):
    sent = _published(monkeypatch, fail_on=2)
    marks = _Marks()

    assert tasks.send_rereviews([1, 2, 3], marks) == 1
    assert sent == [1]
    assert tasks.engine_match.rereview_key(2) not in marks.keys   # the next run sends it
    assert tasks.engine_match.rereview_key(3) not in marks.keys   # never tried: the broker is down
    assert "Could not send game 2" in caplog.text


def test_no_rereviews_while_the_analysis_queue_is_long(monkeypatch):
    monkeypatch.setattr(tasks, "analysis_queue_is_long", lambda: True)
    monkeypatch.setattr(tasks.engine_match, "unreviewed_ids", _recorder(read := [], "ids", result=[1]))
    assert tasks.rereview_unreviewed_games() == 0
    assert read == []                                            # not even the read


def test_rereviews_read_the_games_and_send_them(monkeypatch):
    monkeypatch.setattr(tasks, "analysis_queue_is_long", lambda: False)
    monkeypatch.setattr(tasks.engine_match, "unreviewed_ids", _recorder([], "ids", result=[5, 4]))
    sent = _published(monkeypatch)
    marks = _Marks()

    class _Client:
        def __enter__(self):
            return marks

        def __exit__(self, *exc):
            return False

    monkeypatch.setattr(tasks, "create_sync_redis_client", _Client)
    assert tasks.rereview_unreviewed_games() == 2
    assert sent == [5, 4]


def test_rereviews_without_redis_send_nothing(monkeypatch, caplog):
    monkeypatch.setattr(tasks, "analysis_queue_is_long", lambda: False)
    monkeypatch.setattr(tasks.engine_match, "unreviewed_ids", _recorder([], "ids", result=[5]))
    sent = _published(monkeypatch)

    def down():
        raise redis.ConnectionError("down")

    monkeypatch.setattr(tasks, "create_sync_redis_client", down)
    assert tasks.rereview_unreviewed_games() == 0
    assert sent == [] and "Redis is unavailable" in caplog.text


@pytest.mark.parametrize("count", [0, 2])
def test_review_cheater_flags(monkeypatch, count):
    from src.services import moderation

    monkeypatch.setattr(moderation, "periodic_flag_review", _recorder([], "m", result=count))
    assert tasks.review_cheater_flags() == count


@pytest.mark.parametrize("count", [0, 3])
def test_purge_deleted_accounts(monkeypatch, count):
    from src.services import account
    from src.worker.celery_app import celery_app

    monkeypatch.setattr(account, "purge_due", _recorder([], "p", result=count))
    assert tasks.purge_deleted_accounts() == count
    assert celery_app.conf.beat_schedule["purge-deleted-accounts"]["task"] == "purge_deleted_accounts"
    assert celery_app.conf.task_routes["purge_deleted_accounts"] == {"queue": "analysis"}


@pytest.mark.parametrize("removed", [{"notifications": 0, "email_links": 0}, {"notifications": 3, "email_links": 1}])
def test_purge_old_records(monkeypatch, removed):
    from src.services import data_retention
    from src.worker.celery_app import celery_app

    monkeypatch.setattr(data_retention, "purge_old_records", _recorder([], "r", result=removed))
    assert tasks.purge_old_records() == removed
    assert celery_app.conf.beat_schedule["purge-old-records"]["task"] == "purge_old_records"
    assert celery_app.conf.task_routes["purge_old_records"] == {"queue": "analysis"}


@pytest.mark.parametrize("count", [0, 1])
def test_arena_awards(monkeypatch, count):
    from src.services import arena_awards

    monkeypatch.setattr(arena_awards, "award_finished", _recorder([], "w", result=count))
    assert tasks.arena_awards() == count


def test_task_database_url_comes_from_settings(monkeypatch):
    monkeypatch.undo()
    assert tasks._task_database_url() == tasks.settings.async_database_url


def test_a_failed_puzzle_extraction_leaves_a_usable_session(monkeypatch, task_db):
    """
    D-15 (cold review 08.12, task 45.18): a flush that failed in the puzzle step left the session waiting for a rollback,
    and the next step (the rival errors of a historical bot) failed on it too. The task undoes it before going on.
    """
    from sqlalchemy import select

    from src.models.puzzle import PersonalPuzzle

    reached: list[str] = []

    async def failing_puzzles(db, game_id):
        db.add(PersonalPuzzle())           # no required fields: the flush fails as a lost race or a bad row would
        await db.flush()

    async def rivals(db, game_id):
        await db.execute(select(1))        # PendingRollbackError here before the fix
        reached.append("rival")

    monkeypatch.setattr(tasks.position_index, "index_by_id", _recorder([], "index"))
    monkeypatch.setattr(tasks.analysis_service, "analyze_full_game", _recorder([], "analyze", result={"moves": []}))
    monkeypatch.setattr(tasks.personal_puzzles, "extract_for_game", failing_puzzles)
    monkeypatch.setattr(tasks.bot_memory, "record_rival_errors", rivals)
    assert tasks.analyze_game_task(5) == {"moves": []}
    assert reached == ["rival"]


@pytest.mark.parametrize("opened", [0, 2])
def test_review_win_trading(monkeypatch, opened, caplog):
    from src.services import rating_abuse

    result = rating_abuse.SweepResult(pairs=5, matched=3, opened=opened)
    monkeypatch.setattr(rating_abuse, "sweep", _recorder([], "w", result=result))
    with caplog.at_level(logging.INFO):
        assert tasks.review_win_trading() == opened
    # Every run is logged, an empty one too: a sweep that reads nothing must not look like a quiet day.
    assert f"Win trading sweep: 5 pairs read, 3 matched, {opened} requests opened" in caplog.text
