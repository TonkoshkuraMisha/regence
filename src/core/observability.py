"""
Observability: error collection in Sentry and Prometheus metrics.

Sentry is enabled only when SENTRY_DSN is set (without it - fully off). Personal
data (cookies, authorization headers, IP) is not sent. The FastAPI, Celery, SQLAlchemy integrations
and logging are connected automatically: everything logged via logger.exception/error (failures
of WS actions, the timeout loop, game analysis) becomes a Sentry event.

Metrics are served at GET /metrics of the API itself - nginx does not proxy this path outside, it is read by
Prometheus from inside the compose network (api:8000/metrics). The API runs in several uvicorn processes
(WEB_CONCURRENCY), so in production the multiprocess mode of prometheus_client is on: each
process writes values to files in PROMETHEUS_MULTIPROC_DIR, and /metrics sums them over all
processes. The variable must be set before importing prometheus_client: it is set by the api service in
docker-compose.prod.yml (the directory /tmp/prometheus on tmpfs, cleared at container start). In development
there is no variable - metrics are taken from the memory of the single process.

Celery workers (background review, tournament simulations) serve their own metrics - start_worker_metrics_server on the port
WORKER_METRICS_PORT; this way regence_engine_seconds_total counts background engine work too.

Where the values come from: WebSocket counters are increased by src/api/websockets.py, HTTP - by http_metrics_middleware below,
finished games and clock loop failures - src/services/game_state.py, engine time - src/services/engine_pool.py,
the number of players per day - Redis (key active_players:<UTC date>, the mark is set by src/api/deps.get_current_user).
Task 35.17: rejected moves by reason, the lag refund of every accepted move and failed result-and-rating records -
src/services/game_state.py; active games - the Redis set active_games, read on every /metrics request; the event-loop
lag of each API process - watch_event_loop_lag, started by src/main.py; whether WAL archiving fails - PostgreSQL's
pg_stat_archiver, read on every /metrics request (task 43.7); the rated games the anti-cheat sweep cannot evaluate for
want of a stored review - src/services/engine_match.count_unreviewed, read on every /metrics request (task 58.1). Every
alert in ops/prometheus/alerts.yml links to its runbook (DEPLOY.md, section "Runbooks").
"""

import asyncio
import logging
import os
import re
import time
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from typing import TYPE_CHECKING, cast

from prometheus_client import (
    CONTENT_TYPE_LATEST,
    REGISTRY,
    CollectorRegistry,
    Counter,
    Gauge,
    Histogram,
    generate_latest,
    multiprocess,
)
from starlette.requests import Request
from starlette.responses import Response
from starlette.types import Scope

from src.core.config import settings

if TYPE_CHECKING:
    from sentry_sdk.types import Event, Hint
    from sqlalchemy import Engine
    from sqlalchemy.ext.asyncio import AsyncEngine

logger = logging.getLogger(__name__)

# --- Metrics ------------------------------------------------------------------------------------
# Labels come only from finite sets (an action name from the registry, a route template, an outcome), never
# user or game ids: otherwise the number of time series grows without bound.

WS_CONNECTIONS = Gauge(
    "regence_ws_connections", "Open WebSocket connections", multiprocess_mode="livesum",
)
WS_ACTIONS = Counter(
    "regence_ws_actions_total", "Processed WebSocket actions", ["action", "outcome"],
)
WS_ACTION_SECONDS = Histogram(
    "regence_ws_action_seconds", "WebSocket action processing time (make_move = move latency)", ["action"],
    buckets=(0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0),
)
HTTP_REQUESTS = Counter(
    "regence_http_requests_total", "HTTP requests", ["method", "route", "status"],
)
HTTP_REQUEST_SECONDS = Histogram(
    "regence_http_request_seconds", "HTTP request processing time", ["method", "route"],
)
DB_POOL_CHECKED_OUT = Gauge(
    "regence_db_pool_checked_out", "Database connections currently checked out of the pool",
    multiprocess_mode="livesum",
)
# Only games between people (game_state.finish_game); games with bots (/bots/save-game) are not included.
GAMES_FINISHED = Counter(
    "regence_games_finished_total", "Games finished and recorded in the database", ["termination"],
)
TIMEOUT_CHECK_FAILURES = Counter(
    "regence_timeout_check_failures_total", "Failed timeout checks of individual games",
)
# Task 35.1: a move is durable in Redis, the games-table copy can lag after a failed write. The gauge is the number of
# such games waiting for the catch-up (game_state.sync_pending_games); the counter - failed copies right after a move.
DB_SYNC_PENDING = Gauge(
    "regence_db_sync_pending_games", "Games whose database copy lags behind Redis after a failed write",
    multiprocess_mode="mostrecent",
)
DB_SYNC_FAILURES = Counter(
    "regence_db_sync_failures_total", "Failed copies of a game's state to the database after a move",
)
# Task 40.7 (load test of 01.01.2027): the copy after a move is written behind the move (game_state.queue_db_copy). The
# histogram is the time from queuing a copy to its write - the batch window (game_state.DB_COPY_BATCH_WINDOW_S) and the
# wait for a database connection included, so the next load test shows whether copies queue up; the counter - copies
# skipped because a newer one of the same game replaced them while they waited (the newer one carries everything they
# held).
DB_COPY_SECONDS = Histogram(
    "regence_db_copy_seconds", "Time from queuing a game's database copy after a move to its write",
    buckets=(0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0, 10.0),
)
DB_COPIES_SUPERSEDED = Counter(
    "regence_db_copies_superseded_total", "Database copies after a move skipped for a newer copy of the same game",
)
# Task 40.7 (load run 6 of 01.01.2027): under load the API's event loop idled 73 % of the time while a game's start and
# finish took a second - they wait, they do not compute. The histogram is the time a request takes to get a database
# connection (src/db/session.TimedQueuePool.connect: the wait for a free one, opening a new one beyond DB_POOL_SIZE, the
# pre-ping, and the event loop's lag at each await inside); the counter - connections opened (instrument_engine, the
# pool's "connect" event): under load its growth shows overflow connections opened and closed again, though a reconnect
# after a failed pre-ping or an invalidation counts too.
DB_POOL_GET_SECONDS = Histogram(
    "regence_db_pool_get_seconds", "Time to get a database connection from the pool (wait, new connection, pre-ping)",
    # Up to DB_POOL_TIMEOUT_S (30 s): a wait that ends in the pool's timeout still lands in a bucket of its own.
    buckets=(0.001, 0.0025, 0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0, 10.0, 30.0),
)
DB_CONNECTIONS_OPENED = Counter(
    "regence_db_connections_opened_total", "Database connections the pool opened",
)
# The same task: how long each step of recording a game's result takes (game_state._record_finish), so the next load
# test names the step a slow finish waits in. Phases from the finite set game_state.FINISH_PHASES, described there.
GAME_FINISH_PHASE_SECONDS = Histogram(
    "regence_game_finish_phase_seconds", "Time of each step of recording a game's result", ["phase"],
    buckets=(0.001, 0.0025, 0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0),
)
# The same for a game's start (matchmaker.start_pvp_game, accept_challenge, start_game_from_invite): load run 11 of
# 01.01.2027 left the slow moves in the seconds 200 games start at once, with accept_invite at 0.38 s and no split of it.
# Phases from the finite set matchmaker.START_PHASES, described there.
GAME_START_PHASE_SECONDS = Histogram(
    "regence_game_start_phase_seconds", "Time of each step of starting a game", ["phase"],
    buckets=(0.001, 0.0025, 0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0),
)
# The engine budget (task 23.3): "CPU per active player per day" =
#   increase(regence_engine_seconds_total[1d]) / regence_active_players_today (at the end of a UTC day).
# Engine time is counted by the pool itself (src/services/engine_pool.py), players per day - by a HyperLogLog in Redis.
ACTIVE_PLAYERS_TODAY = Gauge(
    "regence_active_players_today", "Distinct logged-in players seen today (UTC)", multiprocess_mode="mostrecent",
)
# Celery queues (task 23.2, alerts): the length is LLEN of the queue list in the Redis broker; computed on every /metrics
# request.
# A growing analysis queue means the worker cannot keep up with game review; simulation - with bot games in tournaments.
CELERY_QUEUE_LENGTH = Gauge(
    "regence_celery_queue_length", "Messages waiting in a Celery queue (not yet taken by a worker)", ["queue"],
    multiprocess_mode="mostrecent",
)
# Task 35.17. A move refused by the game state (game_state.process_atomic_move): reason is from a finite set
# (version_mismatch, ply_mismatch, not_your_turn, illegal_move, game_inactive).
MOVES_REJECTED = Counter(
    "regence_moves_rejected_total", "Moves refused by the game state", ["reason"],
)
# Lag refunded on every accepted move (game_state.lag_credit_ms), in milliseconds: shows whether players hit the quota
# (LAG_PER_MOVE_MS = 300) and whether the measured round trip caps it (ADR-003 in docs/STANDARD.md).
LAG_REFUND_MS = Histogram(
    "regence_lag_refund_ms", "Lag refunded to the mover per accepted move, ms",
    buckets=(0, 10, 25, 50, 100, 200, 300, 500, 1000, 2000),
)
# A failed attempt to record a game's result with its rating (game_state.finish_game; the transaction rolls back and
# the reconciliation retries). kind: constraint - a database constraint refused it (for example the rating ledger refusing
# a second application, UNIQUE(game_id, user_id, kind)); error - anything else. Both series exist at 0 from the start, so
# the increase() of RegenceGameRecordFailing sees the very first failure (a series born at 1 has nothing to rise from).
GAME_RECORD_FAILURE_KINDS = ("constraint", "error")
GAME_RECORD_FAILURES = Counter(
    "regence_game_record_failures_total", "Failed records of a game result and its rating", ["kind"],
)
for _kind in GAME_RECORD_FAILURE_KINDS:
    GAME_RECORD_FAILURES.labels(_kind)
# The scheduler is alive (task 43.7): seconds since the beat_heartbeat task last ran (beat schedules it every minute on
# the notify queue, it writes BEAT_HEARTBEAT_KEY). A stopped beat means no reminders, rounds or nightly jobs - silently.
BEAT_HEARTBEAT_KEY = "beat:last_tick"
BEAT_LAST_TICK_AGE = Gauge(
    "regence_beat_last_tick_age_seconds", "Seconds since the scheduler's heartbeat task last ran",
    multiprocess_mode="mostrecent",
)
# Redis memory (task 43.7): used_memory from INFO - game states, the Celery queues and the caches live there, and the
# container has a memory cap (REDIS_MEM_LIMIT); near it Redis is killed and restarted.
REDIS_USED_MEMORY = Gauge(
    "regence_redis_used_memory_bytes", "Memory used by Redis (INFO used_memory)", multiprocess_mode="mostrecent",
)
# Redis's own cap (INFO maxmemory; REDIS_MAXMEMORY, review of 11.12.2026): at it writes are refused (noeviction).
# Commands that found every pooled Redis connection busy and waited (src/db/redis.WaitingConnectionPool, review of
# #1917): past REDIS_MAX_CONNECTIONS a command waits instead of failing, so without this a saturated pool is silent.
REDIS_POOL_WAITS = Counter(
    "regence_redis_pool_waits_total", "Redis commands that waited for a pooled connection (all were in use)",
)
REDIS_MAX_MEMORY = Gauge(
    "regence_redis_maxmemory_bytes", "Redis memory cap (INFO maxmemory; 0 - none)", multiprocess_mode="mostrecent",
)
# The WAL archive (task 43.7): 1 while PostgreSQL's archiving fails - pg_stat_archiver's last failure is newer than its
# last success. Then point-in-time recovery stops at the last archived segment, and pg_wal grows until the disk fills.
WAL_ARCHIVE_FAILING = Gauge(
    "regence_wal_archive_failing", "1 while PostgreSQL's WAL archiving fails (its last attempt failed)",
    multiprocess_mode="mostrecent",
)
# Rated games between people the background review never reached in the anti-cheat sweep's window (task 58.1, step 3):
# the engine-match sweep cannot evaluate them (it makes no engine pass), so they are counted instead of lost silently.
# Read from the database on every /metrics request (engine_match.count_unreviewed).
ENGINE_MATCH_UNREVIEWED = Gauge(
    "regence_engine_match_unreviewed_games",
    "Rated games between people finished 30 min - 7 days ago with no stored review (no engine-match check possible)",
    multiprocess_mode="mostrecent",
)
# Games between people running now: SCARD of the Redis set active_games, read on every /metrics request.
ACTIVE_GAMES = Gauge(
    "regence_active_games", "Games between people in progress", multiprocess_mode="mostrecent",
)
# How late the event loop of an API process wakes up after a short sleep: every coroutine (moves, clocks, sockets)
# waits at least this long. The standard's scaling trigger is a steady lag above 20 ms.
EVENT_LOOP_LAG_SECONDS = Histogram(
    "regence_event_loop_lag_seconds", "Event-loop wake-up delay of an API process",
    buckets=(0.001, 0.005, 0.01, 0.02, 0.05, 0.1, 0.25, 0.5, 1.0),
)
# How often the event-loop lag is sampled.
EVENT_LOOP_LAG_INTERVAL_S = 0.5

# The daily player counter is kept in Redis for three days - with a margin, so that yesterday's value can still be read.
ACTIVE_PLAYERS_TTL_S = 3 * 86400

# Outcomes of a WS action.
OUTCOME_OK = "ok"
OUTCOME_IGNORED = "ignored"
OUTCOME_REJECTED = "rejected"  # MatchmakingError: a regular refusal with an explanation to the client
OUTCOME_ERROR = "error"
OUTCOME_RATE_LIMITED = "rate_limited"


_LABEL_RE = re.compile(r"^[a-z_]{1,40}$")


def bounded_label(value: object) -> str:
    """A label value from a finite set: anything that does not look like a short identifier is "other"."""
    text = str(value or "").lower()
    return text if _LABEL_RE.match(text) else "other"


def _active_players_key(now: datetime | None = None) -> str:
    return f"active_players:{(now or datetime.now(UTC)).strftime('%Y-%m-%d')}"


async def note_active_player(user_id: int) -> None:
    """
    Marks the player as active today (HyperLogLog: ~12 KB per day for any number of players). The mark and the key's
    lifetime go in one MULTI (task 39.216): the lifetime used to be a second call made only when the count grew, so one
    lost after the day's last new player left the key forever.
    """
    from src.db import redis as redis_module

    key = _active_players_key()
    try:
        async with redis_module.redis_client.pipeline(transaction=True) as pipe:
            pipe.pfadd(key, user_id)
            pipe.expire(key, ACTIVE_PLAYERS_TTL_S)
            await pipe.execute()
    except Exception as exc:  # a metric must not bring down a request
        logger.debug("Active player mark failed: %s", exc)


async def refresh_active_players() -> None:
    """Before serving /metrics: the number of players today from Redis."""
    from src.db import redis as redis_module

    try:
        ACTIVE_PLAYERS_TODAY.set(await redis_module.redis_client.pfcount(_active_players_key()))
    except Exception as exc:
        logger.debug("Active players count failed: %s", exc)


async def refresh_queue_lengths() -> None:
    """Before serving /metrics: how many messages wait in each Celery queue (the broker is the same Redis, db 0)."""
    from src.db import redis as redis_module

    # Imported here, not at the top: celery_app itself imports this module.
    from src.worker.celery_app import QUEUES

    for queue in QUEUES:
        try:
            CELERY_QUEUE_LENGTH.labels(queue=queue).set(await redis_module.redis_client.llen(queue))
        except Exception as exc:  # a metric must not bring down /metrics
            logger.debug("Queue length failed for %s: %s", queue, exc)


async def refresh_scheduler_and_redis(now: float | None = None) -> None:
    """
    Before serving /metrics (task 43.7): the age of the scheduler's last heartbeat (no heartbeat at all reads as a very
    old one), Redis's used memory and its cap.
    """
    from src.db import redis as redis_module

    now = time.time() if now is None else now
    try:
        last = await redis_module.redis_client.get(BEAT_HEARTBEAT_KEY)
        BEAT_LAST_TICK_AGE.set(max(0.0, now - float(last)) if last else now)
        memory = await redis_module.redis_client.info("memory")
        REDIS_USED_MEMORY.set(float(memory.get("used_memory", 0)))
        REDIS_MAX_MEMORY.set(float(memory.get("maxmemory", 0)))
    except Exception as exc:  # a metric must not bring down /metrics
        logger.debug("Scheduler or Redis memory metric failed: %s", exc)


def archive_failing(last_archived: datetime | None, last_failed: datetime | None) -> bool:
    """Whether WAL archiving is failing now: it failed at some point and has not succeeded since."""
    return last_failed is not None and (last_archived is None or last_failed > last_archived)


async def _archiver_times() -> tuple[datetime | None, datetime | None]:
    """(last_archived_time, last_failed_time) of pg_stat_archiver - a statistics view any role may read."""
    from sqlalchemy import text

    from src.db.session import AsyncSessionLocal

    async with AsyncSessionLocal() as db:
        row = (await db.execute(text("SELECT last_archived_time, last_failed_time FROM pg_stat_archiver"))).one()
    return row[0], row[1]


async def refresh_wal_archive() -> None:
    """
    Before serving /metrics (task 43.7): whether WAL archiving is failing (one short read of pg_stat_archiver). A status
    that cannot be read counts as failing (cold audit 16.12): keeping the last value meant a read that kept failing
    could never alert. The alert's `for: 10m` absorbs a short database blip.
    """
    try:
        WAL_ARCHIVE_FAILING.set(1.0 if archive_failing(*await _archiver_times()) else 0.0)
    except Exception as exc:  # a metric must not bring down /metrics
        WAL_ARCHIVE_FAILING.set(1.0)
        logger.warning("WAL archive status unreadable, counted as failing: %s", exc)


async def refresh_engine_match_unreviewed() -> None:
    """Before serving /metrics: how many games of the anti-cheat sweep's window have no stored review (task 58.1). A count
    that cannot be read keeps the last value and is logged: it is a backlog figure, not an alert of its own."""
    from src.db.session import AsyncSessionLocal
    from src.services import engine_match

    try:
        async with AsyncSessionLocal() as db:
            ENGINE_MATCH_UNREVIEWED.set(await engine_match.count_unreviewed(db))
    except Exception as exc:  # a metric must not bring down /metrics
        logger.warning("Unreviewed games count failed: %s", exc)


async def refresh_active_games() -> None:
    """Before serving /metrics: the number of games between people in progress (the Redis set active_games)."""
    from src.db import redis as redis_module

    try:
        ACTIVE_GAMES.set(await redis_module.redis_client.scard("active_games"))
    except Exception as exc:  # a metric must not bring down /metrics
        logger.debug("Active games count failed: %s", exc)


async def watch_event_loop_lag(interval_s: float = EVENT_LOOP_LAG_INTERVAL_S) -> None:
    """
    Runs for the life of an API process: sleeps interval_s and records how much later than that the loop woke up.
    A blocking call anywhere in the process (a synchronous engine or database call, a heavy loop) shows up here.
    """
    while True:
        started = time.perf_counter()
        await asyncio.sleep(interval_s)
        EVENT_LOOP_LAG_SECONDS.observe(max(0.0, time.perf_counter() - started - interval_s))


def metrics_response() -> Response:
    """
    The body of the /metrics response in Prometheus format. If PROMETHEUS_MULTIPROC_DIR is set, the values are summed from the
    files
    of all uvicorn processes; otherwise the registry of the current process is taken.
    """
    return Response(generate_latest(_collect_registry()), media_type=CONTENT_TYPE_LATEST)


def _collect_registry() -> CollectorRegistry:
    """The registry for serving metrics: the sum of the files of all processes (multiprocess) or the registry of the current
    process."""
    if os.environ.get("PROMETHEUS_MULTIPROC_DIR"):
        registry = CollectorRegistry()
        multiprocess.MultiProcessCollector(registry)  # type: ignore[no-untyped-call]  # prometheus_client leaves it untyped
        return registry
    return REGISTRY


def start_worker_metrics_server(port: int) -> bool:
    """
    Serves the /metrics of a Celery worker on port (a thread in the worker's main process; called by the worker_init signal in
    src/worker/celery_app.py). Tasks are executed by child processes, so the worker and worker-simulation services,
    like api, have PROMETHEUS_MULTIPROC_DIR set - each container has its own tmpfs: a directory shared with api is not
    possible, process
    numbers in different containers coincide, and metric files would overwrite each other. Prometheus polls
    worker:9101 and worker-simulation:9101 together with api:8000 (DEPLOY.md, section 6) and sums them itself. port 0 - off.
    """
    if port <= 0:
        return False
    from prometheus_client import start_http_server

    start_http_server(port, registry=_collect_registry())
    logger.info("Worker metrics on port %s", port)
    return True


def forget_worker_process(pid: int) -> None:
    """
    A worker child process has ended: its "live" indicator files (Gauge livesum/liveall) are deleted so that
    the sum does not include the dead process. Counters (engine time) stay - their sum must not decrease.
    """
    if os.environ.get("PROMETHEUS_MULTIPROC_DIR"):
        multiprocess.mark_process_dead(pid)  # type: ignore[no-untyped-call]  # prometheus_client leaves it untyped


def route_template(scope: Scope) -> str:
    """
    The route template (/api/v1/profile/{username}), not the actual path - a finite set of labels.

    Since FastAPI 0.14x the route of an included router keeps the path without the include_router prefix
    (/profile/{username}), so the prefix is taken from the actual path: as many last
    segments as there are in the template - that is the substituted template.
    """
    route = scope.get("route")
    template: str | None = getattr(route, "path_format", None) or getattr(route, "path", None)
    if not template:
        return "unmatched"
    if ":path}" in template:  # a parameter may contain "/", the segments cannot be matched
        return template
    path_segments: list[str] = scope.get("path", "").strip("/").split("/")
    template_segments = template.strip("/").split("/")
    prefix_len = len(path_segments) - len(template_segments)
    if prefix_len <= 0:
        return template
    return "/" + "/".join(path_segments[:prefix_len]) + template


async def http_metrics_middleware(
        request: Request, call_next: Callable[[Request], Awaitable[Response]],
) -> Response:
    """
    Counts HTTP requests and their duration by route template and response code; the metrics request itself (/metrics) is not
    counted.
    """
    start = time.perf_counter()
    status = 500
    try:
        response = await call_next(request)
        status = response.status_code
        return response
    finally:
        route_label = route_template(request.scope)
        if route_label != "/metrics":
            HTTP_REQUESTS.labels(request.method, route_label, str(status)).inc()
            HTTP_REQUEST_SECONDS.labels(request.method, route_label).observe(time.perf_counter() - start)


def instrument_engine(engine: AsyncEngine | Engine) -> None:
    """The counter of busy pool connections by the checkout/checkin events of the SQLAlchemy engine, and the counter of
    connections the pool opens by its connect event (task 40.7)."""
    from sqlalchemy import event

    sync_engine = getattr(engine, "sync_engine", engine)
    event.listen(sync_engine, "checkout", lambda *_: DB_POOL_CHECKED_OUT.inc())
    event.listen(sync_engine, "checkin", lambda *_: DB_POOL_CHECKED_OUT.dec())
    event.listen(sync_engine, "connect", lambda *_: DB_CONNECTIONS_OPENED.inc())


class PhaseTimer:
    """
    Times consecutive steps of one piece of work into a histogram labelled by phase (task 40.7): each lap notes the time
    since the previous lap (or since the timer was made), and report() observes the noted laps - so work that turns out
    to do nothing (a finish already recorded) reports none. The caller names the phases from a finite set.
    """

    def __init__(self, histogram: Histogram) -> None:
        self._histogram = histogram
        self._last = time.perf_counter()
        self._laps: list[tuple[str, float]] = []
        self.closed = False

    def close(self) -> None:
        """Ends the timer: later laps are ignored (a task that outlived the timed work holds it through its context)."""
        self.closed = True
        self._laps.clear()

    def lap(self, phase: str) -> None:
        """Notes the time since the last lap under this phase and starts the next one; nothing once closed."""
        if self.closed:
            return
        now = time.perf_counter()
        self._laps.append((phase, now - self._last))
        self._last = now

    def report(self) -> None:
        """Observes every noted lap in the histogram, once."""
        for phase, seconds in self._laps:
            self._histogram.labels(phase).observe(seconds)
        self._laps.clear()


# --- Sentry -------------------------------------------------------------------------------------

def _scrubbed(event: Event, hint: Hint) -> Event | None:
    """Sentry's before_send hook: the event with personal data removed (src/core/privacy_scrub.py, task 41.12)."""
    from src.core.privacy_scrub import scrub_event

    return cast("Event", scrub_event(dict(event), hint))


def init_sentry(component: str) -> bool:
    """
    Connects Sentry if SENTRY_DSN is set; returns whether it is connected. component is "api" (called in src/main.py) or
    "worker" (src/worker/celery_app.py), it goes into the event tag. The release is regence@VERSION, personal data is not
    sent (send_default_pii=False), and every event and transaction passes src/core/privacy_scrub.scrub_event (task 41.12):
    no request body, cookies or auth headers, the user only as a numeric id, e-mails, IPs and tokens masked in all text.

    A sample rate of 0 turns tracing off altogether (task 40.7): traces_sample_rate=None, and the Redis, asyncpg and
    SQLAlchemy integrations are left out. Their wrappers build a span and a breadcrumb for every Redis command and SQL
    query whatever the rate - about 65 us of CPU each, measured on real Redis and PostgreSQL - and load run 10 of
    01.01.2027 found Sentry at 6-10 % of the API's event loop. Errors are reported either way, with their stack and log
    breadcrumbs; only the list of the last Redis commands and SQL queries before an error is gone. With a real rate the
    integrations stay: their spans are then what is sampled.
    """
    if not settings.SENTRY_DSN:
        return False

    import sentry_sdk
    from sentry_sdk.integrations.asyncpg import AsyncPGIntegration
    from sentry_sdk.integrations.redis import RedisIntegration
    from sentry_sdk.integrations.sqlalchemy import SqlalchemyIntegration

    tracing = bool(settings.SENTRY_TRACES_SAMPLE_RATE)
    sentry_sdk.init(
        dsn=settings.SENTRY_DSN,
        environment=settings.ENVIRONMENT,
        release=f"regence@{settings.VERSION}",
        traces_sample_rate=settings.SENTRY_TRACES_SAMPLE_RATE if tracing else None,
        disabled_integrations=[] if tracing else [RedisIntegration(), AsyncPGIntegration(), SqlalchemyIntegration()],
        send_default_pii=False,
        before_send=_scrubbed,
        before_send_transaction=_scrubbed,
    )
    sentry_sdk.set_tag("component", component)
    logger.info("Sentry enabled for %s (%s)", component, settings.ENVIRONMENT)
    return True
