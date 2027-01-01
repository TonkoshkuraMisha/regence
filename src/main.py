# --- FILE: src/main.py ---
"""
The API entry point: assembles the FastAPI application and connects all routes.

* create_app - the list of routes by section (`src/api/*.py`), CORS from settings.allowed_origins, HTTP metrics collection,
  a single format of request validation errors (without echoing submitted values - a password, for example, would end up in the
  response).
  The API description (/docs) is published only outside production.
* lifespan - at startup runs the game clock check loop (flags, no-shows, abandoned games -
  game_state.check_timeouts_loop; of several processes one leader runs it) and the event-loop lag metric
  (observability.watch_event_loop_lag, every process), with HOUSE_BOTS the house bots of the conference arenas
  (house_bots.HouseBotRunner, one leader plays them, task 41.36); at shutdown closes the Stockfish engines
  and the Redis connection.
* /health/live - the process answers (no dependencies): a restart is needed only when this fails.
* /health/ready (and its old name /health) - whether PostgreSQL and Redis respond (503 if not): Docker and the
  balancer use it to decide whether the instance can be loaded. It also reports the engine binary and the drain
  (task 35.10) without failing on them: a drain keeps serving the running games, and the engine is needed only by
  bots and analysis. /metrics - Prometheus metrics, not published outside through nginx.
* Shutdown (SIGTERM): the process refuses new connections at once (src/serve.py, task 39.138) and waits up to
  timeout_graceful_shutdown for the open requests; the WebSockets are closed with 1012 "service restart" so the clients
  reconnect to the new process within 0.6 s (frontend/src/services/gameSocket.ts, task 39.131). The deploy steps with
  the drain - DEPLOY.md.
"""

import asyncio
import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import uvicorn
from fastapi import FastAPI, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from src.api import (
    account,
    arenas,
    beta,
    bots,
    chess960,
    client_errors,
    clubs,
    conferences,
    correspondence,
    events,
    exam,
    feed,
    game_import,
    guess,
    ladder,
    learn,
    library,
    mail,
    messages,
    mini_game_rooms,
    mini_games,
    moderation,
    oauth,
    personalities,
    public,
    push,
    puzzles,
    repertoire,
    simuls,
    site_status,
    sitemap,
    skills,
    social,
    study,
    support,
    teams,
    themes,
    tournaments,
    trainers,
    two_factor,
    watch,
    workout,
)
from src.api.analysis import router as analysis_router
from src.api.auth import router as auth_router
from src.api.profile import lobby_router
from src.api.profile import router as profile_router
from src.api.websockets import router as ws_router
from src.core.config import settings
from src.core.errors import error_payload, validation_error_items
from src.core.logging_setup import REQUEST_ID_HEADER, request_log_middleware, setup_logging
from src.core.observability import (
    http_metrics_middleware,
    init_sentry,
    metrics_response,
    refresh_active_games,
    refresh_active_players,
    refresh_engine_match_unreviewed,
    refresh_queue_lengths,
    refresh_scheduler_and_redis,
    refresh_wal_archive,
    watch_event_loop_lag,
)
from src.core.security import PasswordHasherBusyError
from src.core.types import JsonObject
from src.db import redis as redis_module
from src.db.session import AsyncSessionLocal, connects_as_schema_owner, db_busy
from src.services import drain, password_policy
from src.services.bots.base import resolve_stockfish_path
from src.services.connection_manager import manager
from src.services.engine_pool import ENGINE_BUSY_RETRY_AFTER_S, EngineBusyError, close_all_engine_pools
from src.services.game_state import DB_COPY_TASK_PREFIX, state_manager
from src.services.house_bots import HouseBotRunner
from src.services.ladder import FairSessionBusyError

setup_logging("api")  # the format, file and record context - src/core/logging_setup.py
logger = logging.getLogger(__name__)

init_sentry("api")

# How long /health waits for PostgreSQL and Redis (each separately) before considering the service unavailable.
HEALTH_CHECK_TIMEOUT_S = 2.0
# How long a shutdown waits for the events still queued for spectators (task 39.40), s.
SPECTATOR_SETTLE_S = 2.0


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    """
    Start and stop of the API process. At start the common-password list is loaded (task 41.30) and the background game
    clock loop runs (flags, no-shows, abandoned
    games - state_manager.check_timeouts_loop; the loop exists in every uvicorn process, but the work is done by one leader -
    the Redis key timeouts:leader) and, after the start-up outage check, the heartbeat (state_manager.heartbeat_loop, every
    process, task 39.39); with HOUSE_BOTS - the house bots' loop (task 41.36). At stop the loops are cancelled first (task
    39.105), then the spectator events and the post-game work are awaited, the sockets, the Stockfish processes and the
    Redis connection are closed.
    """
    logger.info("Starting up %s (%s)...", settings.PROJECT_NAME, settings.ENVIRONMENT)
    # The common-password list (task 41.30) is read here, once: a request never pays for the read, and an image without
    # data/security fails at start instead of answering 500 to every registration.
    password_policy.common_passwords()
    await state_manager.check_redis_durability()
    await state_manager.check_redis_memory_cap()
    # The API must not hold the right to alter or drop tables (task 39.204): the application role, not the owner.
    if settings.is_production and await connects_as_schema_owner():
        logger.error("The API connects to PostgreSQL as the owner of the tables: set POSTGRES_APP_USER and "
                     "POSTGRES_APP_PASSWORD in .env (DEPLOY.md, database roles)")
    if problem := settings.public_base_url_problem:
        logger.error("PUBLIC_BASE_URL %r is wrong for production (%s): set the public https address of the site in .env",
                     settings.PUBLIC_BASE_URL, problem)
    # Before any move is served: a downtime since the last heartbeat must not be charged to anyone's clock (task 35.2).
    try:
        await state_manager.compensate_outage(notifier=manager)
    except Exception:
        logger.exception("Outage compensation at startup failed; the heartbeat loop will retry")
    # The heartbeat and the timeout pass start only now: a beat before the start-up check would hide the downtime it has
    # to compensate.
    background = [asyncio.create_task(loop) for loop in state_manager.clock_loops(manager)]
    background.append(asyncio.create_task(watch_event_loop_lag()))  # the event-loop lag metric (task 35.17)
    if settings.HOUSE_BOTS:
        # Bots in the conference arenas (task 41.36): every process runs the loop, one leader plays the bots.
        background.append(asyncio.create_task(HouseBotRunner().run()))

    yield

    # The loops stop first (task 39.105): a timeout pass starts game_over sends and rounds in the background, so a pass
    # still running after the settle below would start work that nobody awaits.
    for task in background:
        task.cancel()
    try:
        await asyncio.gather(*background, return_exceptions=True)
    except asyncio.CancelledError:
        pass
    # The events still queued for spectators go out first, for a moment at most (task 39.40).
    try:
        await asyncio.wait_for(manager.settle_spectators(), timeout=SPECTATOR_SETTLE_S)
    except TimeoutError:
        logger.warning("Spectator events still queued at shutdown were dropped")
    # The post-game follow-ups still running (task 43.13): the anti-cheat, the next round, the analysis queue - the
    # game_over sends of the timeout pass before them (task 39.105) - and the games-row copies after moves (task 40.7).
    running = list(state_manager._followups)
    try:
        await asyncio.wait_for(state_manager.settle_followups(), timeout=SPECTATOR_SETTLE_S)
    except TimeoutError:
        cancelled = sorted(task.get_name() for task in running if task.cancelled())
        # A cancelled copy is not lost: its game went to the catch-up (game_state._write_queued_db_copies).
        copies = [name for name in cancelled if name.startswith(DB_COPY_TASK_PREFIX)]
        if copies:
            logger.info("Games-row copies queued for the catch-up at shutdown: %s", copies)
        # Named, so a lost anti-cheat evaluation can be redone by hand; the next round (arena_rounds) and the analysis
        # (index_missed_positions) are redone by the scheduled tasks.
        dropped = [name for name in cancelled if not name.startswith(DB_COPY_TASK_PREFIX)]
        if dropped:
            logger.warning("Post-game follow-ups dropped at shutdown: %s", dropped)
    # Clients reconnect to the new process within 0.6 s (task 39.131) instead of waiting for a dead socket (task 35.10).
    await manager.close_all_local()

    logger.info("Shutting down %s...", settings.PROJECT_NAME)
    await asyncio.to_thread(close_all_engine_pools)
    await redis_module.redis_client.aclose()


def create_app() -> FastAPI:
    """
    Assembles the application: CORS, HTTP metrics, a single format of request validation errors and the routes of all sections.
    All routes live under the /api/v1 prefix (settings.API_V1_STR); outside it - only /health, /metrics and the
    /sitemap.xml of search engines (task 48.25).
    """
    # The API documentation is not published in production: it reveals all endpoints and schemas.
    docs_enabled = not settings.is_production
    app = FastAPI(
        title=settings.PROJECT_NAME,
        version=settings.VERSION,
        lifespan=lifespan,
        docs_url="/docs" if docs_enabled else None,
        redoc_url="/redoc" if docs_enabled else None,
        openapi_url=f"{settings.API_V1_STR}/openapi.json" if docs_enabled else None,
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.allowed_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
        # The request id is visible to the client from another origin too (Vite :3000 -> API :8000): it goes into the error
        # report.
        expose_headers=[REQUEST_ID_HEADER],
    )

    app.middleware("http")(http_metrics_middleware)
    app.middleware("http")(request_log_middleware)  # last - it is outermost: everything below has a request id

    @app.exception_handler(RequestValidationError)
    async def _validation_error(_request: Request, exc: RequestValidationError) -> JSONResponse:
        # Without echoing submitted values (a password, for example, would end up in the response) and with the check
        # parameters from which the client assembles the text in the player's language.
        return JSONResponse(status_code=422, content={"detail": validation_error_items(exc.errors())})

    @app.exception_handler(PasswordHasherBusyError)
    async def _hashing_busy(_request: Request, _exc: PasswordHasherBusyError) -> JSONResponse:
        # Every route that checks or sets a password gets the same refusal (src/core/security.py, review 2, N-12).
        return JSONResponse(status_code=503, content={"detail": error_payload("password_hashing_busy")},
                            headers={"Retry-After": "2"})

    @app.exception_handler(EngineBusyError)
    async def _engine_busy(_request: Request, _exc: EngineBusyError) -> JSONResponse:
        # Every route that needs an engine gets the same refusal when the pool stays busy (task 45.8): a bot move, a draw
        # offer, a game import's analysis - never a 500 and never a weaker answer computed without the engine.
        return JSONResponse(status_code=503, content={"detail": error_payload("engine_busy")},
                            headers={"Retry-After": str(ENGINE_BUSY_RETRY_AFTER_S)})

    @app.exception_handler(DBAPIError)
    async def _db_busy(_request: Request, exc: DBAPIError) -> JSONResponse:
        # A refusal by the session limits (task 43.6: a lock waited for too long, a statement over its time) is "busy,
        # retry", not a 500; any other database error goes on to the 500 of the logging middleware.
        if not db_busy(exc):
            raise exc
        return JSONResponse(status_code=503, content={"detail": error_payload("db_busy")}, headers={"Retry-After": "2"})

    @app.exception_handler(FairSessionBusyError)
    async def _fair_session_busy(_request: Request, _exc: FairSessionBusyError) -> JSONResponse:
        # A ladder or tournament session change that kept losing the race (task 39.54): the analysis or bot move is
        # refused, never served without its "with a hint" mark.
        return JSONResponse(status_code=503, content={"detail": error_payload("game_session_busy")},
                            headers={"Retry-After": "1"})

    app.include_router(auth_router, prefix=settings.API_V1_STR)
    app.include_router(two_factor.router, prefix=settings.API_V1_STR)
    app.include_router(ws_router, prefix=settings.API_V1_STR)
    app.include_router(lobby_router, prefix=settings.API_V1_STR)   # its own limit (task 43.12); before the profile routes
    app.include_router(profile_router, prefix=settings.API_V1_STR)
    app.include_router(analysis_router, prefix=settings.API_V1_STR)
    app.include_router(bots.router, prefix="/api/v1/bots", tags=["bots"])
    app.include_router(personalities.router, prefix="/api/v1/bots/personalities", tags=["bots"])
    app.include_router(ladder.router, prefix="/api/v1/bots/ladder", tags=["bots"])
    app.include_router(themes.router, prefix="/api/v1/themes", tags=["training"])
    app.include_router(puzzles.router, prefix="/api/v1/puzzles", tags=["training"])
    app.include_router(learn.router, prefix="/api/v1/learn", tags=["training"])
    app.include_router(guess.router, prefix="/api/v1/guess", tags=["training"])
    app.include_router(tournaments.router, prefix="/api/v1/tournaments", tags=["tournaments"])
    # The top boards poll has its own limit (task 48.34); before the arena routes.
    app.include_router(arenas.boards_router, prefix="/api/v1/arenas", tags=["tournaments"])
    app.include_router(arenas.router, prefix="/api/v1/arenas", tags=["tournaments"])
    app.include_router(correspondence.router, prefix="/api/v1/correspondence", tags=["tournaments"])
    app.include_router(simuls.router, prefix="/api/v1/simuls", tags=["tournaments"])
    app.include_router(conferences.router, prefix="/api/v1/conferences", tags=["tournaments"])
    app.include_router(teams.router, prefix="/api/v1/teams", tags=["social"])
    app.include_router(study.router, prefix="/api/v1/study", tags=["social"])
    app.include_router(clubs.router, prefix="/api/v1/clubs", tags=["social"])
    app.include_router(events.router, prefix="/api/v1/events", tags=["events"])
    app.include_router(push.router, prefix="/api/v1/push", tags=["social"])
    app.include_router(oauth.router, prefix="/api/v1")
    app.include_router(watch.router, prefix="/api/v1/watch", tags=["watch"])
    app.include_router(trainers.router, prefix="/api/v1/trainers", tags=["training"])
    app.include_router(social.router, prefix="/api/v1/social", tags=["social"])
    app.include_router(messages.router, prefix="/api/v1/messages", tags=["social"])
    app.include_router(messages.blocks_router, prefix="/api/v1/messages", tags=["social"])
    app.include_router(feed.router, prefix="/api/v1/feed", tags=["social"])
    app.include_router(moderation.router, prefix="/api/v1/moderation", tags=["social"])
    app.include_router(mini_games.router, prefix="/api/v1/mini-games", tags=["trainers"])
    app.include_router(mini_game_rooms.router, prefix="/api/v1/mini-game-rooms", tags=["trainers"])
    app.include_router(chess960.router, prefix="/api/v1/chess960", tags=["bots"])
    app.include_router(repertoire.router, prefix="/api/v1/repertoires", tags=["repertoire"])
    app.include_router(library.router, prefix="/api/v1/library", tags=["library"])
    app.include_router(game_import.router, prefix="/api/v1/imports", tags=["library"])
    app.include_router(public.router, prefix="/api/v1/public", tags=["public"])
    app.include_router(site_status.router, prefix="/api/v1/site-status", tags=["public"])
    app.include_router(beta.router, prefix="/api/v1/beta", tags=["beta"])
    app.include_router(support.router, prefix="/api/v1/support", tags=["beta"])
    app.include_router(mail.router, prefix="/api/v1/mail", tags=["mail"])
    app.include_router(skills.router, prefix="/api/v1/skills", tags=["training"])
    app.include_router(workout.router, prefix="/api/v1/workout", tags=["training"])
    app.include_router(exam.router, prefix="/api/v1/exam", tags=["training"])
    app.include_router(account.router, prefix=settings.API_V1_STR)
    app.include_router(client_errors.router, prefix=settings.API_V1_STR)
    app.include_router(sitemap.router)   # /sitemap.xml at the site root (task 48.25)

    return app


app = create_app()


async def _check_database() -> None:
    async with AsyncSessionLocal() as db:
        await db.execute(text("SELECT 1"))


async def _check_redis() -> None:
    await redis_module.redis_client.ping()


async def _drain_state() -> str:
    """The drain for the readiness report: "draining", "off" or "unknown" (Redis did not answer)."""
    try:
        return "draining" if await asyncio.wait_for(drain.is_draining(), timeout=HEALTH_CHECK_TIMEOUT_S) else "off"
    except Exception as exc:
        logger.warning("Drain state unavailable for the health report: %s", exc)
        return "unknown"


@app.get("/health/live", response_model=None)
async def health_live() -> JsonObject:
    """Liveness: the process and its event loop answer. No dependencies - a database outage must not restart the API."""
    return {"status": "alive", "version": settings.VERSION}


@app.get("/health")
@app.get("/health/ready")
async def health_check() -> JSONResponse:
    """
    Readiness: whether PostgreSQL and Redis respond. 503 if anything is unavailable - by this code Docker and the
    balancer understand that the instance must not be loaded. The engine binary and the drain are reported for the
    operator but do not fail readiness (the module description says why).
    """
    names = ("database", "redis")
    # Both at once (review 03.12.2026): the answer takes at most HEALTH_CHECK_TIMEOUT_S, not the sum of the timeouts.
    outcomes = await asyncio.gather(
        *(asyncio.wait_for(check(), timeout=HEALTH_CHECK_TIMEOUT_S) for check in (_check_database, _check_redis)),
        return_exceptions=True,
    )
    checks: dict[str, str] = {}
    for name, outcome in zip(names, outcomes, strict=True):
        if isinstance(outcome, BaseException):
            logger.warning("Health check '%s' failed: %s", name, outcome)
            checks[name] = "unavailable"
        else:
            checks[name] = "ok"

    healthy = all(status == "ok" for status in checks.values())
    # The drain flag lives in Redis: with Redis down it is not asked again (another timeout) - it is simply unknown.
    drain_state = await _drain_state() if checks["redis"] == "ok" else "unknown"
    info = {"engine": "ok" if resolve_stockfish_path() else "missing", "drain": drain_state}
    return JSONResponse(
        status_code=200 if healthy else 503,
        content={"status": "healthy" if healthy else "degraded", "version": settings.VERSION, "checks": checks,
                 "info": info},
    )

@app.get("/metrics", include_in_schema=False)
async def metrics() -> Response:
    """
    Prometheus metrics (src/core/observability.py). Not published outside through nginx - only inside the compose network.
    Before serving, the number of players today (a counter in Redis), the games in progress, the Celery queue lengths,
    whether WAL archiving fails (pg_stat_archiver) and the games the anti-cheat sweep cannot evaluate are refreshed.
    """
    # The refreshes read Redis; a stuck Redis must not hang the scrape - the gauges keep their last values then.
    try:
        await asyncio.wait_for(asyncio.gather(refresh_active_players(), refresh_active_games(), refresh_queue_lengths(),
                                              refresh_scheduler_and_redis(), refresh_wal_archive(),
                                              refresh_engine_match_unreviewed()),
                               timeout=HEALTH_CHECK_TIMEOUT_S)
    except TimeoutError:
        logger.warning("Metric refresh from Redis or the database timed out; serving the last values")
    return metrics_response()


if __name__ == "__main__":
    uvicorn.run("src.main:app", host="127.0.0.1", port=8000, reload=True)
