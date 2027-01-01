# --- FILE: src/worker/tasks.py ---
"""
Celery background tasks.

* analyze_game - the engine review of a just-finished game (the result goes to games.analysis_json), personal puzzles
  from the players' mistakes (src/services/personal_puzzles.py) and laying the game out into the position index
  (src/services/position_index.py), and for a game with a historical bot - where the opponent makes mistakes
  (src/services/bots/memory.py, record_rival_errors), and for a rated game the engine match of its review
  (src/services/engine_match.py, task 58.1). analyze_imported_game - review and puzzles for a game from another site.
* simulate_tournament_game - a bot-vs-bot game in a tournament; after it the next games are queued.
* workout_reminders, arena_reminders, arena_rounds, arena_awards, legends_week_start, bot_selfplay, archive_move_telemetry,
  review_cheater_flags, index_missed_positions, evaluate_missed_telemetry, evaluate_missed_engine_match,
  rereview_unreviewed_games (the review again for games it never reached, task 58.1),
  review_win_trading (src/services/rating_abuse.py, task 41.6),
  purge_old_records - scheduled (the schedule is
  src/worker/celery_app.py).
* send_web_push - a system notification to the player's subscribed browsers (task 24.2, src/services/web_push.py),
  queued when a notification is delivered.

Every task runs in its own event loop (_run) and creates its own database connection (asyncpg connections are bound
to the loop they were created in). The shared Redis client (src/db/redis.py) is one object for the whole process, and its
pooled connections are bound to the loop that opened them: _run drops them before its loop closes, so the next task
opens fresh ones (cold audit 10.12, task 39.61 - the second task of a worker process used to fail on Redis with
"Event loop is closed", and a Swiss round could be committed without its games going live).
Tasks with an engine need a free Stockfish process from the pool: if the pool is busy,
the review and the tournament game are postponed by ENGINE_BUSY_RETRY_S seconds and retried - at most five times
(max_retries), after which the task is dropped (the review can then be requested from the game page - a rated game
between two people is also sent again by rereview_unreviewed_games - and the tournament game will be queued again by
opening the tournament page). Self-play with a busy pool simply skips the run.
Tasks are queued by src/services/task_dispatch.py.
"""

import asyncio
import logging
import smtplib
import time
from collections.abc import Coroutine
from typing import Any

import redis
from celery.app.task import Task
from celery.exceptions import SoftTimeLimitExceeded
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from src.core.config import settings
from src.core.types import JsonObject
from src.db.redis import create_sync_redis_client
from src.db.reread_guard import GuardedSession
from src.services import (
    engine_match,
    game_import,
    mailer,
    personal_puzzles,
    position_index,
    rating_abuse,
    tournament_simulation,
)
from src.services.analysis_service import GameGoneError, analysis_service, is_fallback_review
from src.services.bots import memory as bot_memory
from src.services.engine_pool import EngineBusyError, EngineFailedError, engine_work, light_analysis

# The task is bound to our Celery application explicitly. With @shared_task an API process in which celery_app
# was never imported published via the default application - to amqp://localhost:5672
# instead of the Redis broker, and the background analysis never reached the worker.
from src.worker.celery_app import ANALYSIS_QUEUE, celery_app

logger = logging.getLogger(__name__)

ENGINE_BUSY_RETRY_S = 15


# How long the heartbeat outlives its writer: well past the alert's threshold, so a stale value reads as old, not missing.
BEAT_HEARTBEAT_TTL_S = 24 * 3600

def _run[T](work: Coroutine[Any, Any, T]) -> T:
    """
    Runs one task's coroutine in a new event loop. Before the loop closes, the shared Redis client gets a fresh pool -
    the pooled connections and the pool's wait condition belong to this loop, and a later task of the same worker
    process would get "Event loop is closed" or "bound to a different event loop" from them (task 39.61, review of
    #1917; renew_pool_for_next_loop). Every task goes through here (tests/test_celery_signatures.py guards it).
    """
    async def in_own_loop() -> T:
        try:
            return await work
        finally:
            from src.db import redis as redis_module

            await redis_module.renew_pool_for_next_loop(redis_module.redis_client)

    return asyncio.run(in_own_loop())


def _task_connect_args() -> dict[str, object]:
    """
    The session limits of a task's connection (task 43.6): the same settings, a worker's own values (compose); only for
    PostgreSQL (asyncpg) - a test's SQLite address takes none.
    """
    from src.db.session import server_settings
    return {"server_settings": server_settings()} if _task_database_url().startswith("postgresql") else {}


def _task_database_url() -> str:
    """The database address for tasks. A separate function - so that tests can substitute their own database address."""
    return settings.async_database_url


def _task_sessions(engine: AsyncEngine) -> async_sessionmaker[AsyncSession]:
    """
    A task's session factory: autoflush on (unlike the API's), objects readable after a commit, and the re-read guard's
    GuardedSession - a Session.refresh does not flush first even here, so one that drops a change is logged (task
    39.152).
    """
    return async_sessionmaker(engine, expire_on_commit=False, sync_session_class=GuardedSession)


async def _prewarm_game_analysis_async(game_id: int) -> JsonObject:
    """
    Performs the background computation and caching of a full game analysis after it finishes: first lays the game out
    into the position index, then computes the review (saved to games.analysis_json; a ready one is not recomputed) and from
    it - personal puzzles from the players' mistakes and the engine match of a rated game (task 58.1, once per game).
    Returns the review report. When the installed engine did not
    start, the static review is not stored and EngineFailedError is raised before puzzles and rival errors, so the task
    retries like a busy pool (task 39.177).

    Each Celery task runs in its own event loop (_run), and asyncpg connections
    are bound to the loop they were created in. The application's global engine with a connection
    pool cannot be used here: from the second task the worker would get
    "attached to a different loop". So each task gets its own engine without a pool, closed at the end.
    """
    engine = create_async_engine(_task_database_url(), poolclass=NullPool, connect_args=_task_connect_args())
    try:
        session_factory = _task_sessions(engine)
        async with session_factory() as db:
            # The position index (task 16.1) does not depend on the engine - before analysis: a busy engine does not postpone
            # it.
            try:
                await position_index.index_by_id(db, game_id)
            except SoftTimeLimitExceeded:
                raise  # the task's own handler answers "timed_out" (task 39.98): not a step failure to carry on past
            except Exception:
                await db.rollback()
                # Not lost: the hourly sweep (index_missed_positions) indexes it again (task 45.20, F-1).
                logger.exception("Position indexing failed for game %s", game_id)
            report = await analysis_service.analyze_full_game(db, game_id, force=False)
            if is_fallback_review(report):
                raise EngineFailedError(f"The engine did not start for the review of game {game_id}")
            # Puzzles from the player's mistakes (task 13.5) - from the ready review; a failure here does not cancel the
            # review.
            try:
                await personal_puzzles.extract_for_game(db, game_id)
            except (EngineBusyError, SoftTimeLimitExceeded):
                raise
            except Exception:
                # The session is undone before the next step (cold review 08.12, D-15, task 45.18): a failed flush or
                # commit here left it unusable, and the rival-errors step below failed on it too.
                await db.rollback()
                logger.exception("Personal puzzles extraction failed for game %s", game_id)
            # The engine match of a rated game (task 58.1) - from the same review, no second engine pass; a failure does not
            # cancel the review.
            try:
                await engine_match.evaluate_game(db, game_id, report)
            except SoftTimeLimitExceeded:
                raise
            except Exception:
                await db.rollback()
                logger.exception("Engine match evaluation failed for game %s", game_id)
            # Where the opponent of a historical bot makes mistakes (32.2) - from the same review; a failure does not cancel
            # the review.
            try:
                await bot_memory.record_rival_errors(db, game_id)
            except SoftTimeLimitExceeded:
                raise
            except Exception:
                await db.rollback()
                logger.exception("Bot rival errors update failed for game %s", game_id)
            return report
    finally:
        await engine.dispose()


def analysis_queue_length() -> int | None:
    """
    How many tasks wait in the analysis queue; None when Redis cannot say. Read by a short synchronous Redis call (the
    task has no event loop yet) on the shared client settings, closed after the call (task 39.98: it was a new client per
    task, never closed).
    """
    try:
        with create_sync_redis_client() as client:
            return int(client.llen(ANALYSIS_QUEUE))
    except redis.RedisError:
        return None


def analysis_queue_is_long() -> bool:
    """
    The fuse (task 41.13): more than ENGINE_FUSE_QUEUE reviews wait in the analysis queue, so this one runs lighter and
    the queue drains; unknown - not long.
    """
    if settings.ENGINE_FUSE_QUEUE <= 0:
        return False
    length = analysis_queue_length()
    return length is not None and length > settings.ENGINE_FUSE_QUEUE


# TASK_SELF: the bound task's self is annotated as a string - celery's Task is generic only in its stubs, Task[...]
# raises TypeError at run time, and Celery reads the signature when it calls the task (tests/test_celery_signatures.py).

# ignore_result: the result is written to the DB (Game.analysis_json), while the result backend, when publishing,
# subscribes to the reply - with Redis unavailable that is ~64 s of reconnections, after which
# the backend breaks until the process restarts ("The Celery application must be restarted").
@celery_app.task(name="analyze_game", bind=True, max_retries=5, ignore_result=True)
def analyze_game_task(self: "Task[Any, Any]", game_id: int, rereview: bool = False) -> JsonObject:  # noqa: UP037 - see TASK_SELF
    """
    The Celery task "analyze_game": the background review of a finished game (with a human or with a bot). It is queued by
    game_state.finish_game and POST /bots/save-game via src/services/task_dispatch.py, and with rereview by
    rereview_unreviewed_games (task 58.1). Engine time goes into the metric regence_engine_seconds_total with the label
    analysis. Any other failure is only written to the log: the review is optional, it can be requested from the game page.
    A re-review that starts while the fuse is on does no work: run lighter it would store a review that never signals and
    that takes the game out of the engine match sweeps for good; its mark brings it back later.
    """
    light = analysis_queue_is_long()
    if rereview and light:
        logger.info("The re-review of game %s waits: the analysis queue is long", game_id)
        return {"game_id": game_id, "status": "deferred"}
    try:
        with engine_work("analysis"), light_analysis(light):
            return _run(_prewarm_game_analysis_async(game_id))
    except EngineBusyError as exc:
        # All engines are busy - we do not lose the analysis but postpone it: up to five attempts with a pause of
        # ENGINE_BUSY_RETRY_S.
        raise self.retry(exc=exc, countdown=ENGINE_BUSY_RETRY_S) from exc
    except SoftTimeLimitExceeded:
        # Over its time limit (task 43.9): said so, not "failed"; not retried - the game stays without a review, the
        # missed-index sweep and a manual review still cover it.
        logger.warning("Background analysis of game %s ran over its time limit", game_id)
        return {"game_id": game_id, "status": "timed_out"}
    except GameGoneError:
        # Deleted after the review was queued (the load-test cleanup left 460 such errors in Sentry, 01.01.2027):
        # nothing to review, not a failure.
        logger.info("Game %s no longer exists: its background review is dropped", game_id)
        return {"game_id": game_id, "status": "gone"}
    except Exception:
        logger.exception("Background analysis task failed for game %s", game_id)
        return {"game_id": game_id, "status": "error"}


async def _analyze_imported_game_async(imported_id: int) -> int:
    """
    A review of a game from another site (task 24.1) and personal puzzles from it; returns the number of new puzzles.
    When the installed engine did not start, EngineFailedError is raised before the puzzles, so the task retries (task
    39.177).
    """
    from src.models.imported_game import ImportedGame

    engine = create_async_engine(_task_database_url(), poolclass=NullPool, connect_args=_task_connect_args())
    try:
        async with _task_sessions(engine)() as db:
            game = await db.get(ImportedGame, imported_id)
            if game is None:
                return 0
            report = await game_import.analyze(db, game)
            if is_fallback_review(report):
                raise EngineFailedError(f"The engine did not start for the review of imported game {imported_id}")
            return await personal_puzzles.extract_for_imported(db, imported_id)
    finally:
        await engine.dispose()


@celery_app.task(name="analyze_imported_game", bind=True, max_retries=5, ignore_result=True)
def analyze_imported_game_task(self: "Task[Any, Any]", imported_id: int) -> int:  # noqa: UP037 - see TASK_SELF
    """
    The Celery task: a review of an imported game. When the engine pool is busy it is postponed by ENGINE_BUSY_RETRY_S and
    retried.
    """
    try:
        with engine_work("analysis"):
            return _run(_analyze_imported_game_async(imported_id))
    except EngineBusyError as exc:
        raise self.retry(exc=exc, countdown=ENGINE_BUSY_RETRY_S) from exc
    except SoftTimeLimitExceeded:
        logger.warning("Imported game analysis of %s ran over its time limit (task 43.9)", imported_id)
        return 0
    except Exception:
        logger.exception("Imported game analysis failed for %s", imported_id)
        return 0


async def _simulate_tournament_game_async(tournament_game_id: int) -> list[int]:
    engine = create_async_engine(_task_database_url(), poolclass=NullPool, connect_args=_task_connect_args())
    try:
        session_factory = _task_sessions(engine)
        async with session_factory() as db:
            return await tournament_simulation.simulate(db, tournament_game_id)
    finally:
        await engine.dispose()


@celery_app.task(name="simulate_tournament_game", bind=True, max_retries=5, ignore_result=True)
def simulate_tournament_game_task(self: "Task[Any, Any]", tournament_game_id: int) -> None:  # noqa: UP037 - see TASK_SELF
    """A bot-vs-bot game in a tournament (task 15.2); the next games of the round are queued here too."""
    try:
        with engine_work("simulation"):
            follow_up = _run(_simulate_tournament_game_async(tournament_game_id))
    except EngineBusyError as exc:
        raise self.retry(exc=exc, countdown=ENGINE_BUSY_RETRY_S) from exc
    except SoftTimeLimitExceeded:
        # Over its time limit (task 43.9): the game is queued again by the tournament page or the next poll.
        logger.warning("Tournament game simulation %s ran over its time limit", tournament_game_id)
        return
    except Exception:
        logger.exception("Tournament game simulation failed for %s", tournament_game_id)
        return
    for game_id in follow_up:
        simulate_tournament_game_task.apply_async(args=(game_id,), retry=False)


async def _workout_reminders_async() -> int:
    engine = create_async_engine(_task_database_url(), poolclass=NullPool, connect_args=_task_connect_args())
    try:
        async with _task_sessions(engine)() as db:
            from src.services import workout

            return await workout.send_reminders(db, workout.utcnow())
    finally:
        await engine.dispose()


@celery_app.task(name="send_mail", bind=True, max_retries=mailer.MAIL_MAX_RETRIES, ignore_result=True, acks_late=True)
def send_mail_task(self: "Task[Any, Any]", to: str, subject: str, body: str) -> None:  # noqa: UP037 - see TASK_SELF
    """
    The Celery task "send_mail" (task 41.1): delivers a letter queued by mailer.send. A temporary failure (network, a 4xx
    answer) is retried after mailer.retry_delay_s; a permanent refusal (5xx) is logged once and dropped. acks_late: a
    worker that dies mid-delivery leaves the letter in the queue. The body arrives sealed (task 39.24) and is opened only
    here; a body that cannot be opened (SECRET_KEY rotated meanwhile) is dropped with a log line - its link is useless
    to nobody but the reader, and a garbled letter would be worse.
    """
    plain = mailer.open_queued_body(body)
    if plain is None:
        logger.error("Mail to %s dropped: its sealed body cannot be opened", to)  # the log masks the address
        return
    try:
        mailer.deliver(to, subject, plain)
    except (OSError, smtplib.SMTPException) as exc:
        if mailer.is_permanent(exc):
            logger.error("Mail to %s refused for good: %s", to, exc)
            return
        if self.max_retries is not None and self.request.retries >= self.max_retries:  # None would mean no limit
            logger.error("Mail to %s not delivered after %s attempts: %s", to, self.request.retries + 1, exc)
            return
        raise self.retry(exc=exc, countdown=mailer.retry_delay_s(self.request.retries)) from exc


@celery_app.task(name="workout_reminders", ignore_result=True)
def workout_reminders() -> int:
    """Warm-up reminders (task 22.2) - on the celery beat schedule."""
    sent = _run(_workout_reminders_async())
    logger.info("Workout reminders sent: %s", sent)
    return sent


async def _arena_reminders_async() -> int:
    engine = create_async_engine(_task_database_url(), poolclass=NullPool, connect_args=_task_connect_args())
    try:
        async with _task_sessions(engine)() as db:
            from src.services import arena

            return await arena.send_reminders(db)  # commits before it delivers (task 42.8)
    finally:
        await engine.dispose()


@celery_app.task(name="arena_reminders", ignore_result=True)
def arena_reminders() -> int:
    """Arena start reminders (task 33.4) - on the celery beat schedule, once a minute."""
    sent = _run(_arena_reminders_async())
    if sent:
        logger.info("Arena reminders sent: %s", sent)
    return sent


async def _arena_rounds_async() -> int:
    engine = create_async_engine(_task_database_url(), poolclass=NullPool, connect_args=_task_connect_args())
    try:
        async with _task_sessions(engine)() as db:
            from src.services import arena

            return await arena.advance_running_rounds(db)  # each arena under its own lock and commit
    finally:
        await engine.dispose()


@celery_app.task(name="arena_rounds", ignore_result=True)
def arena_rounds() -> int:
    """Swiss and match rounds move on without a page view (task 39.56) - on the celery beat schedule, once a minute."""
    return _run(_arena_rounds_async())


async def _legends_week_start_async() -> int:
    engine = create_async_engine(_task_database_url(), poolclass=NullPool, connect_args=_task_connect_args())
    try:
        async with _task_sessions(engine)() as db:
            from src.services import legends_week

            return await legends_week.send_week_start(db)
    finally:
        await engine.dispose()


@celery_app.task(name="legends_week_start", ignore_result=True)
def legends_week_start() -> int:
    """The "legends week is open" notification (task 26.1) - on the celery beat schedule, Monday morning UTC."""
    sent = _run(_legends_week_start_async())
    logger.info("Legends week start notifications sent: %s", sent)
    return sent


async def _bot_selfplay_async() -> int:
    engine = create_async_engine(_task_database_url(), poolclass=NullPool, connect_args=_task_connect_args())
    try:
        async with _task_sessions(engine)() as db:
            from src.services.bots import selfplay

            return await selfplay.run(db)
    finally:
        await engine.dispose()


@celery_app.task(name="bot_selfplay", ignore_result=True)
def bot_selfplay() -> int:
    """Archetype self-play (task 32.3) - on the celery beat schedule, in the simulation queue (CPU work)."""
    try:
        with engine_work("simulation"):
            played = _run(_bot_selfplay_async())
    except EngineBusyError:
        logger.info("Bot self-play skipped: the engine pool is busy")
        return 0
    logger.info("Bot self-play games: %s", played)
    return played


async def _archive_move_telemetry_async() -> int:
    engine = create_async_engine(_task_database_url(), poolclass=NullPool, connect_args=_task_connect_args())
    try:
        async with _task_sessions(engine)() as db:
            from src.services import telemetry_retention

            return await telemetry_retention.archive_old_moves(db)
    finally:
        await engine.dispose()


@celery_app.task(name="archive_move_telemetry", ignore_result=True)
def archive_move_telemetry() -> int:
    """
    Raw moves rows older than the appeal period - into the game summary and delete (src/services/telemetry_retention.py);
    on the celery beat schedule once a day.
    """
    archived = _run(_archive_move_telemetry_async())
    if archived:
        logger.info("Move telemetry archived for %s games", archived)
    return archived


async def _purge_old_records_async() -> dict[str, int]:
    engine = create_async_engine(_task_database_url(), poolclass=NullPool, connect_args=_task_connect_args())
    try:
        async with _task_sessions(engine)() as db:
            from src.services import data_retention

            return await data_retention.purge_old_records(db)
    finally:
        await engine.dispose()


@celery_app.task(name="purge_old_records", ignore_result=True)
def purge_old_records() -> dict[str, int]:
    """
    Records past their retention (owner decision 15.12.2026): read notifications after 90 days, expired e-mail links,
    puzzle attempts after a year - folded into their totals first (src/services/data_retention.py); on the celery beat
    schedule once a day.
    """
    removed = _run(_purge_old_records_async())
    if any(removed.values()):
        logger.info("Old records purged: %s", removed)
    return removed


async def _index_missed_positions_async() -> tuple[int, int]:
    engine = create_async_engine(_task_database_url(), poolclass=NullPool, connect_args=_task_connect_args())
    try:
        async with _task_sessions(engine)() as db:
            return await position_index.index_missed(db)
    finally:
        await engine.dispose()


@celery_app.task(name="index_missed_positions", ignore_result=True)
def index_missed_positions() -> int:
    """
    Finished games the analysis task did not lay out into the position index (it failed or was lost) - indexed now
    (src/services/position_index.py, index_missed; task 45.20, F-1); on the celery beat schedule once an hour.
    """
    indexed, failed = _run(_index_missed_positions_async())
    if indexed or failed:
        logger.info("Position index sweep: %s games indexed, %s failed", indexed, failed)
    return indexed


async def _evaluate_missed_telemetry_async() -> tuple[int, int]:
    engine = create_async_engine(_task_database_url(), poolclass=NullPool, connect_args=_task_connect_args())
    try:
        async with _task_sessions(engine)() as db:
            from src.services import anticheat

            return await anticheat.evaluate_missed(db)
    finally:
        await engine.dispose()


async def _evaluate_missed_engine_match_async() -> tuple[int, int, int]:
    engine = create_async_engine(_task_database_url(), poolclass=NullPool, connect_args=_task_connect_args())
    try:
        async with _task_sessions(engine)() as db:
            return await engine_match.evaluate_missed(db)
    finally:
        await engine.dispose()


@celery_app.task(name="evaluate_missed_engine_match", ignore_result=True)
def evaluate_missed_engine_match() -> int:
    """
    Reviewed rated games whose engine match was never written (the step failed after the review) - evaluated now from the
    stored review, without an engine pass (src/services/engine_match.py, evaluate_missed; task 58.1); once an hour.
    """
    evaluated, failed, skipped = _run(_evaluate_missed_engine_match_async())
    if evaluated or failed or skipped:
        # Skipped games are logged too: a sweep that only ever skips (reviews lost their depth) is a broken signal.
        logger.info("Engine match sweep: %s games evaluated, %s failed, %s skipped", evaluated, failed, skipped)
    return evaluated


async def _unreviewed_ids_async() -> list[int]:
    engine = create_async_engine(_task_database_url(), poolclass=NullPool, connect_args=_task_connect_args())
    try:
        async with _task_sessions(engine)() as db:
            return await engine_match.unreviewed_ids(db)
    finally:
        await engine.dispose()


def send_rereviews(game_ids: list[int], client: "redis.Redis", limit: int) -> int:  # noqa: UP037 - redis.Redis is generic in stubs only
    """
    Publishes the re-review task for the games without a mark, newest first, at most limit; the mark is set with NX
    before the publish, so two runs at once send a game once. A failed publish takes its mark back and ends the run (the
    broker is down: the next games would fail the same way); Redis failing ends the run too, with what was sent so far.
    A process killed between the mark and the publish leaves the game marked: it waits REREVIEW_SPACING, inside a week's
    window. Returns how many were sent.
    """
    spacing_s = int(engine_match.REREVIEW_SPACING.total_seconds())
    sent = 0
    for game_id in game_ids:
        if sent >= limit:
            break
        key = engine_match.rereview_key(game_id)
        try:
            if not client.set(key, 1, nx=True, ex=spacing_s):
                continue
        except redis.RedisError:
            logger.exception("Re-reviews stopped after %s sent: Redis failed on the mark of game %s", sent, game_id)
            break
        try:
            analyze_game_task.apply_async(args=(game_id,), kwargs={"rereview": True}, retry=False)
        except SoftTimeLimitExceeded:
            raise
        except Exception:
            logger.exception("Could not send game %s for its review again", game_id)
            try:
                client.delete(key)
            except redis.RedisError:
                logger.exception("The re-review mark of game %s stays until its TTL", game_id)
            break
        sent += 1
    return sent


@celery_app.task(name="rereview_unreviewed_games", ignore_result=True)
def rereview_unreviewed_games() -> int:
    """
    Rated games the background review never reached (its task dropped after five busy-engine retries, the broker down at
    the game's end) are sent for their review again, so their engine match is evaluated (task 58.1, step 4;
    src/services/engine_match.py): once an hour, only as many as the analysis queue has room for (engine_match.
    rereview_room: the batch never turns the fuse on for players' own reviews), at most engine_match.REREVIEW_BATCH.
    Returns how many were sent.
    """
    room = engine_match.rereview_room(analysis_queue_length(), settings.ENGINE_FUSE_QUEUE)
    if room == 0:
        logger.info("Re-reviews skipped: no room in the analysis queue")
        return 0
    game_ids = _run(_unreviewed_ids_async())
    if not game_ids:
        return 0
    with create_sync_redis_client() as client:
        sent = send_rereviews(game_ids, client, room)
    logger.info("Re-reviews: %s of %s unreviewed games sent", sent, len(game_ids))
    return sent


async def _review_win_trading_async() -> rating_abuse.SweepResult:
    engine = create_async_engine(_task_database_url(), poolclass=NullPool, connect_args=_task_connect_args())
    try:
        async with _task_sessions(engine)() as db:
            return await rating_abuse.sweep(db)
    finally:
        await engine.dispose()


@celery_app.task(name="review_win_trading", ignore_result=True)
def review_win_trading() -> int:
    """
    Pairs of players whose rated games of the last week look like rating points poured from one into the other - a review
    request to a moderator about the one who gained (src/services/rating_abuse.py, task 41.6); once a day.
    """
    result = _run(_review_win_trading_async())
    # Every run is logged, also an empty one: a sweep that reads no pair at all looks the same as a quiet day otherwise.
    logger.info("Win trading sweep: %s pairs read, %s matched, %s requests opened, %s asked lately or marked, "
                "%s with another open request", result.pairs, result.matched, result.opened, result.skipped,
                result.already_open)
    return result.opened


@celery_app.task(name="evaluate_missed_telemetry", ignore_result=True)
def evaluate_missed_telemetry() -> int:
    """
    Rated games whose telemetry anti-cheat evaluation failed after the game (a deadlock, a lost connection) - evaluated
    now (src/services/anticheat.py, evaluate_missed; task 39.230); on the celery beat schedule once an hour.
    """
    evaluated, failed = _run(_evaluate_missed_telemetry_async())
    if evaluated or failed:
        logger.info("Telemetry anti-cheat sweep: %s games evaluated, %s failed", evaluated, failed)
    return evaluated


async def _review_flags_async() -> int:
    engine = create_async_engine(_task_database_url(), poolclass=NullPool, connect_args=_task_connect_args())
    try:
        async with _task_sessions(engine)() as db:
            from src.services import moderation

            return await moderation.periodic_flag_review(db)
    finally:
        await engine.dispose()


@celery_app.task(name="review_cheater_flags", ignore_result=True)
def review_cheater_flags() -> int:
    """Review of old unfair-play flags (task 26.4, moderation.periodic_flag_review) - once a week."""
    created = _run(_review_flags_async())
    if created:
        logger.info("Periodic cheat-flag reviews queued: %s", created)
    return created


async def _purge_deleted_accounts_async() -> int:
    engine = create_async_engine(_task_database_url(), poolclass=NullPool, connect_args=_task_connect_args())
    try:
        async with _task_sessions(engine)() as db:
            from src.services import account

            return await account.purge_due(db)
    finally:
        await engine.dispose()


@celery_app.task(name="purge_deleted_accounts", ignore_result=True)
def purge_deleted_accounts() -> int:
    """
    Accounts whose deletion grace period has passed are anonymised (task 23.1, account.purge_due) - once a day.
    """
    purged = _run(_purge_deleted_accounts_async())
    if purged:
        logger.info("Deleted accounts anonymised: %s", purged)
    return purged


async def _expire_correspondence_async() -> int:
    engine = create_async_engine(_task_database_url(), poolclass=NullPool, connect_args=_task_connect_args())
    try:
        async with _task_sessions(engine)() as db:
            from src.services import correspondence

            return await correspondence.expire_overdue(db)
    finally:
        await engine.dispose()


@celery_app.task(name="expire_correspondence", ignore_result=True)
def expire_correspondence() -> int:
    """Correspondence games past the deadline end on time (task 17.2, src/services/correspondence.py) - on the schedule."""
    expired = _run(_expire_correspondence_async())
    if expired:
        logger.info("Correspondence games ended on time: %s", expired)
    return expired


async def _remind_correspondence_async() -> int:
    engine = create_async_engine(_task_database_url(), poolclass=NullPool, connect_args=_task_connect_args())
    try:
        async with _task_sessions(engine)() as db:
            from src.services import correspondence

            return await correspondence.remind_due(db)
    finally:
        await engine.dispose()


@celery_app.task(name="remind_correspondence", ignore_result=True)
def remind_correspondence() -> int:
    """The side to move is reminded of a near correspondence deadline (task 35.19, correspondence.remind_due)."""
    reminded = _run(_remind_correspondence_async())
    if reminded:
        logger.info("Correspondence deadline reminders sent: %s", reminded)
    return reminded


async def _arena_awards_async() -> int:
    engine = create_async_engine(_task_database_url(), poolclass=NullPool, connect_args=_task_connect_args())
    try:
        async with _task_sessions(engine)() as db:
            from src.services import arena_awards

            return await arena_awards.award_finished(db)
    finally:
        await engine.dispose()


@celery_app.task(name="arena_awards", ignore_result=True)
def arena_awards() -> int:
    """Prize places of finished arenas (task 33.5, src/services/arena_awards.py) - on the celery beat schedule."""
    awarded = _run(_arena_awards_async())
    if awarded:
        logger.info("Arena awards given: %s", awarded)
    return awarded


async def _import_subscriptions_async() -> JsonObject:
    engine = create_async_engine(_task_database_url(), poolclass=NullPool, connect_args=_task_connect_args())
    try:
        async with _task_sessions(engine)() as db:
            from src.services import game_import_schedule
            from src.services.task_dispatch import schedule_imported_analyses

            result = await game_import_schedule.run_due(db)
        await schedule_imported_analyses(result["added"])
        return result
    finally:
        await engine.dispose()


@celery_app.task(name="import_subscriptions", ignore_result=True)
def import_subscriptions() -> int:
    """
    Daily import from lichess and chess.com for the players who opted in (task 24.1, src/services/game_import_schedule.py)
    - every hour on the celery beat schedule, each subscription once a day; the new games go to the background review.
    """
    result = _run(_import_subscriptions_async())
    if result["runs"]:
        logger.info("Scheduled imports: %s runs, %s games", result["runs"], len(result["added"]))
    return len(result["added"])


async def _send_web_push_async(user_id: int, notification: JsonObject) -> int:
    engine = create_async_engine(_task_database_url(), poolclass=NullPool, connect_args=_task_connect_args())
    try:
        async with _task_sessions(engine)() as db:
            from src.services import web_push

            return await web_push.send(db, user_id, notification)
    finally:
        await engine.dispose()


async def _beat_heartbeat_async(now: float) -> None:
    from src.core.observability import BEAT_HEARTBEAT_KEY
    from src.db import redis as redis_module

    await redis_module.redis_client.set(BEAT_HEARTBEAT_KEY, str(now), ex=BEAT_HEARTBEAT_TTL_S)


@celery_app.task(name="beat_heartbeat", ignore_result=True)
def beat_heartbeat_task() -> None:
    """
    The scheduler's heartbeat (task 43.7): beat sends it every minute and a worker records the moment; /metrics turns it
    into regence_beat_last_tick_age_seconds, and RegenceBeatStopped fires when it grows old (beat or the notify worker
    stopped).
    """
    _run(_beat_heartbeat_async(time.time()))


@celery_app.task(name="send_web_push", ignore_result=True)
def send_web_push_task(user_id: int, notification: JsonObject) -> int:
    """A delivered notification as a system notification on the player's subscribed browsers (task 24.2)."""
    return _run(_send_web_push_async(user_id, notification))
