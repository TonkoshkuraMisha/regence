"""
The Celery application: queues and the schedule of background tasks. The broker and the result store are Redis (databases 0 and
1).

There are three queues, so that nothing a player waits for waits behind optional work: analysis (the default - game review,
the position index, workout reminders), simulation (bot-vs-bot games, self-play) and notify (letters and Web Push, arena
rounds and reminders, correspondence deadlines, task 39.22: a
password-reset link or a guardian's consent must not wait behind hundreds of Stockfish reviews after a big arena). In
production each is listened to by its own worker (docker-compose.prod.yml), in development by one. The schedule
(beat_schedule) is run by a separate celery beat process - there must be only one for the whole installation. The tasks
themselves are in src/worker/tasks.py; the list with the schedule is DEPLOY.md, 8c.

A task missed while beat was down is caught up (review 2, F-15): beat keeps the last run of every entry in its schedule
file, which lives on a volume (docker-compose.prod.yml, beat_state) instead of the container's /tmp, so a recreated beat
still knows them; a cron entry whose time passed meanwhile runs once at the start (beat_cron_starting_deadline None).
The file is written after every task sent (beat_sync_every 1), so a beat stopped right after a nightly task does not run
it a second time.

Publishing tasks from the API must not delay a game, so the broker connection timeouts are short and there are no publish
retries (see src/services/task_dispatch.py).

The worker's Prometheus metrics (engine time in reviews and simulations) are served by the main process on WORKER_METRICS_PORT
-
the signals below, the rules - src/core/observability.start_worker_metrics_server.
"""

import logging
from collections.abc import Sequence
from contextvars import Token
from typing import Any

from celery import Celery
from celery.app.task import Task
from celery.schedules import crontab
from celery.signals import setup_logging, task_failure, task_postrun, task_prerun, worker_init, worker_process_shutdown

from src.core.config import settings
from src.core.logging_setup import end_log_context, start_log_context
from src.core.logging_setup import setup_logging as configure_logging
from src.core.observability import forget_worker_process, init_sentry, start_worker_metrics_server

init_sentry("worker")


# Tokens of log contexts by task ids: prerun opens a context, postrun closes it (src/core/logging_setup.py).
_task_log_tokens: dict[str | None, Token[dict[str, Any] | None]] = {}
_task_logger = logging.getLogger("regence.task")


@setup_logging.connect
def _configure_worker_logging(**_: Any) -> None:
    """A single worker log format (json/text, file) instead of Celery's own configuration."""
    configure_logging("worker")


# Celery's Task is generic only in its type stubs: at run time Task[...] raises TypeError, and Celery and inspect read
# these signatures, so the annotation stays a string (tests/test_celery_signatures.py).
@task_prerun.connect
def _bind_task_context(task_id: str | None = None,
                       task: "Task[Any, Any] | None" = None,  # noqa: UP037 - a string on purpose, see above
                       args: Sequence[Any] | None = None,
                       **_: Any) -> None:
    """Every log line inside a task carries its name and id; the first numeric argument is the game id (game_id)."""
    game_id = args[0] if args and isinstance(args[0], int) else None
    _task_log_tokens[task_id] = start_log_context(task=getattr(task, "name", None), task_id=task_id, game_id=game_id)
    _task_logger.info("task_started")


@task_postrun.connect
def _release_task_context(task_id: str | None = None, state: str | None = None, **_: Any) -> None:
    """Closes the task context; the outcome (state) is written as a task_finished line."""
    _task_logger.info("task_finished", extra={"state": state})
    token = _task_log_tokens.pop(task_id, None)
    if token is not None:
        end_log_context(token)


@task_failure.connect
def _log_task_failure(task_id: str | None = None, exception: BaseException | None = None, einfo: Any = None,
                      **_: Any) -> None:
    """A task failure - with a stack: without it the worker would write only a Celery line without context."""
    _task_logger.error("task_failed", exc_info=(type(exception), exception, getattr(einfo, "tb", None)) if exception else None)


@worker_init.connect
def _serve_worker_metrics(**_: Any) -> None:
    """The worker main process (before the children are started): /metrics on WORKER_METRICS_PORT, if it is set."""
    start_worker_metrics_server(settings.WORKER_METRICS_PORT)


@worker_process_shutdown.connect
def _forget_worker_process(pid: int | None = None, **_: Any) -> None:
    """A child process ends - its "live" indicators are no longer summed."""
    if pid:
        forget_worker_process(pid)

ANALYSIS_QUEUE = "analysis"
SIMULATION_QUEUE = "simulation"
# Letters and Web Push (task 39.22) and the minute-sharp arena tasks (39.66): short work with no engine, on their own
# light worker.
NOTIFY_QUEUE = "notify"
# Every queue a task can be routed to: each needs a worker in production and in development (tests/test_celery_queues.py),
# and each is measured (regence_celery_queue_length) and shown by scripts/site_switches.py status.
QUEUES = (ANALYSIS_QUEUE, SIMULATION_QUEUE, NOTIFY_QUEUE)

celery_app = Celery(
    "regence_worker",
    broker=f"redis://{settings.REDIS_HOST}:{settings.REDIS_PORT}/0",
    backend=f"redis://{settings.REDIS_HOST}:{settings.REDIS_PORT}/1",
    include=["src.worker.tasks"]
)

# Tasks that legitimately run long (task 43.9): their (soft, hard) limits in seconds, instead of the default
# CELERY_TASK_SOFT_TIME_LIMIT_S / CELERY_TASK_TIME_LIMIT_S - self-play plays many games, a tournament game of two bots is a
# whole game of engine moves, the daily batches walk large tables or remote services.
LONG_TASK_LIMITS: dict[str, tuple[int, int]] = {
    "bot_selfplay": (3300, 3600),
    "simulate_tournament_game": (1500, 1800),
    "import_subscriptions": (1500, 1800),
    "archive_move_telemetry": (1500, 1800),
    "index_missed_positions": (1500, 1800),
    "purge_deleted_accounts": (1500, 1800),
    "purge_old_records": (1500, 1800),
}

# Tasks a second run cannot harm (task 43.9): their message is acknowledged after the run, not before it, so a worker
# that is lost (its container killed, the server rebooted) or shut down mid-task hands the task to the next worker
# instead of losing it. Each is guarded against a repeat - an atomic claim and a locked result (simulation), the cached
# review (analysis), "only rows not done yet" (telemetry, indexing, purge; the anti-cheat retry claims each game's mark
# atomically), a unique open review (cheater flags). Not
# listed: what the next beat tick repeats anyway (arena rounds and reminders, correspondence), what would double a
# message (pushes; letters have their own acks_late), the heartbeat (a late copy would hide a stopped beat), self-play
# (its hour-long limit reaches the broker's visibility timeout) and the scheduled import, import_subscriptions (its
# dispatch of reviews is not repeatable; the reviews themselves, analyze_imported_game, are listed). An import that dies
# between saving the games and dispatching their reviews loses no game: the import list shows them "not reviewed" and the
# player starts the review from the game page - the same path as a broker outage (task_dispatch.schedule_imported_analyses).
# A child process killed alone (its time limit, the OOM killer) is still acknowledged and its task lost
# (task_reject_on_worker_lost stays off): a task that kills its worker must not loop.
ACKS_LATE_TASKS = (
    "simulate_tournament_game", "analyze_game", "analyze_imported_game", "archive_move_telemetry",
    "index_missed_positions", "evaluate_missed_telemetry", "evaluate_missed_engine_match", "purge_deleted_accounts",
    "review_cheater_flags", "purge_old_records", "review_win_trading",
)
# How long Redis waits for an unacknowledged message before handing it to another worker. A message is unacknowledged
# while an acks_late task runs and while a retry waits for its countdown (a letter's pause reaches
# mailer.MAIL_RETRY_MAX_S, an hour) - Celery's default of an hour handed such a letter to a second worker, and it went
# twice (task 39.72). Two hours: above every acks_late task's hard limit and a letter's longest pause plus its own limit
# (tests/test_celery_queues.py holds both). The cost: a task lost with its whole worker returns after up to two hours.
# Celery's Redis docs ask for the value in all three settings - the broker's and the result backend's transport options
# and visibility_timeout itself - and it is one value for the whole broker: apps sharing a Redis take the shortest, so a
# per-queue timeout (P2-30) would need a broker per queue. One value above the longest limit serves every queue instead.
BROKER_VISIBILITY_TIMEOUT_S = 7200


def _annotations() -> dict[str, dict[str, object]]:
    """Per-task options: the long tasks' time limits and acks_late for the tasks a repeat cannot harm."""
    notes: dict[str, dict[str, object]] = {name: {"soft_time_limit": soft, "time_limit": hard}
                                           for name, (soft, hard) in LONG_TASK_LIMITS.items()}
    for name in ACKS_LATE_TASKS:
        notes.setdefault(name, {})["acks_late"] = True
    return notes


celery_app.conf.update(
    # Every task has a time limit (task 43.9): a hung one - an engine, a network call, a lock - no longer holds a worker
    # child for ever; the soft limit lets the task log and clean up, the hard one replaces the child.
    task_soft_time_limit=settings.CELERY_TASK_SOFT_TIME_LIMIT_S,
    task_time_limit=settings.CELERY_TASK_TIME_LIMIT_S,
    task_annotations=_annotations(),
    task_serializer="json",
    accept_content=["json"],
    result_serializer="json",
    timezone="UTC",
    enable_utc=True,
    # Catch-up of missed scheduled tasks (F-15, the module docstring): no look-back limit, and the schedule file is
    # written after every task beat sends, not every 3 minutes.
    beat_cron_starting_deadline=None,
    beat_sync_every=1,
    # Publishing from the API process must not hang long on an unavailable broker
    # (by default kombu waits for the connection for ~4 s and retries).
    broker_connection_timeout=settings.CELERY_BROKER_CONNECT_TIMEOUT_S,
    broker_transport_options={
        "socket_connect_timeout": settings.CELERY_BROKER_CONNECT_TIMEOUT_S,
        "socket_timeout": settings.CELERY_PUBLISH_TIMEOUT_S,
        "visibility_timeout": BROKER_VISIBILITY_TIMEOUT_S,
    },
    result_backend_transport_options={"visibility_timeout": BROKER_VISIBILITY_TIMEOUT_S},
    visibility_timeout=BROKER_VISIBILITY_TIMEOUT_S,
    task_publish_retry=False,
    # The worker at start still waits for the broker (that is a separate setting).
    broker_connection_retry_on_startup=True,
    # Separate queues (task A.4, task 39.22): the review of a just-played player game does not wait until the bot games
    # are finished in a tournament (in an 8-participant round-robin - 28 games, 21 of them bots play among themselves),
    # and a letter or a push does not wait behind either.
    # In production they are listened to by different workers (docker-compose.prod.yml), in development by one
    # (start_dev.ps1, -Q analysis,simulation,notify).
    task_default_queue=ANALYSIS_QUEUE,
    task_routes={
        "analyze_game": {"queue": ANALYSIS_QUEUE},
        "analyze_imported_game": {"queue": ANALYSIS_QUEUE},
        "simulate_tournament_game": {"queue": SIMULATION_QUEUE},
        "workout_reminders": {"queue": ANALYSIS_QUEUE},
        # Minute-sharp arena work (task 39.66, cold audit 10.12): a round that starts or a reminder before the start
        # must not wait behind Stockfish reviews in the analysis queue.
        "arena_reminders": {"queue": NOTIFY_QUEUE},
        "archive_move_telemetry": {"queue": ANALYSIS_QUEUE},
        "purge_old_records": {"queue": ANALYSIS_QUEUE},
        "index_missed_positions": {"queue": ANALYSIS_QUEUE},
        "evaluate_missed_telemetry": {"queue": ANALYSIS_QUEUE},
        "evaluate_missed_engine_match": {"queue": ANALYSIS_QUEUE},
        "rereview_unreviewed_games": {"queue": ANALYSIS_QUEUE},
        "purge_deleted_accounts": {"queue": ANALYSIS_QUEUE},
        "arena_awards": {"queue": ANALYSIS_QUEUE},
        "arena_rounds": {"queue": NOTIFY_QUEUE},
        "import_subscriptions": {"queue": ANALYSIS_QUEUE},
        # Task 39.22: what a player waits for does not queue behind engine work.
        "send_web_push": {"queue": NOTIFY_QUEUE},
        "beat_heartbeat": {"queue": NOTIFY_QUEUE},
        "send_mail": {"queue": NOTIFY_QUEUE},
        "bot_selfplay": {"queue": SIMULATION_QUEUE},
        # Task 39.72: a correspondence deadline and its reminder are due at a minute; they must not queue behind engine
        # reviews in the analysis queue. The legends week notice is a notification like the others.
        "expire_correspondence": {"queue": NOTIFY_QUEUE},
        "remind_correspondence": {"queue": NOTIFY_QUEUE},
        "legends_week_start": {"queue": NOTIFY_QUEUE},
        # A weekly batch of database reads: the analysis queue, named so every scheduled task has a route.
        "review_cheater_flags": {"queue": ANALYSIS_QUEUE},
        "review_win_trading": {"queue": ANALYSIS_QUEUE},
    },
    # Scheduled tasks (the celery beat process, the beat service in docker-compose.prod.yml; the list - DEPLOY.md, section 8c).
    # The warm-up reminder 22.2 - once a day, at 16:00 UTC: evening in Europe.
    beat_schedule={
        "workout-reminders": {"task": "workout_reminders", "schedule": crontab(hour=16, minute=0)},
        # Archetype self-play (task 32.3): every 6 hours, at minute 17 - not together with other scheduled tasks.
        "bot-selfplay": {"task": "bot_selfplay", "schedule": crontab(hour="*/6", minute=17)},
        # Arena start reminders (task 33.4): every minute - the notification goes out five minutes before the start
        # (arena.REMIND_BEFORE).
        "arena-reminders": {"task": "arena_reminders", "schedule": crontab()},
        # Swiss and match rounds (task 39.56): every minute - a round held back by a restart or with no game to finish
        # moves on even when nobody has the arena page open.
        "arena-rounds": {"task": "arena_rounds", "schedule": crontab()},
        # Move telemetry retention (task 9 of the 18.11 plan): once a day at night UTC, at minute 41 - not together with
        # others.
        "archive-move-telemetry": {"task": "archive_move_telemetry", "schedule": crontab(hour=3, minute=41)},
        # Retention of read notifications and expired e-mail links (owner decision 15.12.2026): once a day, at 04:13 UTC.
        "purge-old-records": {"task": "purge_old_records", "schedule": crontab(hour=4, minute=13)},
        # Games the analysis task did not index (task 45.20, F-1): every hour, at minute 47 - not with the others.
        "index-missed-positions": {"task": "index_missed_positions", "schedule": crontab(minute=47)},
        # Rated games whose anti-cheat evaluation failed (task 39.230): every hour, at minute 29 - not with the others.
        "evaluate-missed-telemetry": {"task": "evaluate_missed_telemetry", "schedule": crontab(minute=29)},
        # Reviewed games whose engine match was never written (task 58.1): every hour, at minute 37 - not with the others.
        "evaluate-missed-engine-match": {"task": "evaluate_missed_engine_match", "schedule": crontab(minute=37)},
        # Rated games the review never reached, sent for it again (task 58.1, step 4): every hour, at minute 53 - not
        # with the others.
        "rereview-unreviewed-games": {"task": "rereview_unreviewed_games", "schedule": crontab(minute=53)},
        # Arena awards (task 33.5): every 5 minutes - winners get their places soon after the results are final.
        "arena-awards": {"task": "arena_awards", "schedule": crontab(minute="*/5")},
        # Correspondence deadlines (task 17.2): every 10 minutes - a missed day ends the game soon after it passes.
        "expire-correspondence": {"task": "expire_correspondence", "schedule": crontab(minute="3-59/10")},
        # Correspondence deadline reminders (task 35.19): every 10 minutes, five minutes after the expiry pass.
        "remind-correspondence": {"task": "remind_correspondence", "schedule": crontab(minute="8-59/10")},
        # The scheduler's heartbeat (task 43.7): every minute, on the light notify queue - RegenceBeatStopped watches it.
        "beat-heartbeat": {"task": "beat_heartbeat", "schedule": crontab()},
        # Review of old unfair-play flags (task 26.4): on Monday mornings UTC.
        "review-cheater-flags": {"task": "review_cheater_flags", "schedule": crontab(day_of_week=1, hour=6, minute=7)},
        # Win trading (task 41.6): the last week's rated pairs, once a day at a quiet hour.
        "review-win-trading": {"task": "review_win_trading", "schedule": crontab(hour=5, minute=19)},
        # Accounts past the deletion grace period are anonymised (task 23.1): once a day, at 04:23 UTC.
        "purge-deleted-accounts": {"task": "purge_deleted_accounts", "schedule": crontab(hour=4, minute=23)},
        # The new legends week is open (task 26.1): Monday morning UTC, at minute 11 - not together with other scheduled tasks.
        "legends-week-start": {"task": "legends_week_start", "schedule": crontab(day_of_week=1, hour=8, minute=11)},
        # Daily import from lichess and chess.com (task 24.1): every hour at minute 29, each subscription once a day
        # (game_import_schedule.IMPORT_INTERVAL), at most RUN_BATCH per run.
        "import-subscriptions": {"task": "import_subscriptions", "schedule": crontab(minute=29)},
    },
    # Do not prefetch long simulation games: otherwise one worker takes a queue and holds it.
    worker_prefetch_multiplier=1,
)
