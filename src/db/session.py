"""
The PostgreSQL connection: the asynchronous SQLAlchemy engine and the session factory.

The database address is assembled from the POSTGRES_* settings (settings.async_database_url), the pool size - DB_POOL_SIZE and
DB_MAX_OVERFLOW per API process, and every connection gets the session limits of server_settings (task 43.6). The pool
(TimedQueuePool) times every checkout for the regence_db_pool_get_seconds metric (task 40.7). Two ways to get a session:

* get_db - a FastAPI dependency for an HTTP request: the session lives until the end of the request;
* get_session_factory - a factory for long-lived connections (WebSocket): the handler opens a short session per
  action, otherwise a pool connection would be busy all the time the player's tab is open.

Celery background tasks create their own engine for each task (src/worker/tasks.py). end_reads frees a request's
connection before slow work that needs no database. make_session_factory holds the session options; the tests build their
sessions with it, and a listener logs every re-read that drops an unflushed change (task 39.150). connects_as_schema_owner
tells the API at start whether it runs as the owner of the tables instead of the application role (task 39.204).
"""

import asyncio
import logging
import time
from collections.abc import AsyncIterator, Iterator

from sqlalchemy import event, text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import AsyncAdaptedQueuePool, PoolProxiedConnection

from src.core.config import settings
from src.core.observability import DB_POOL_GET_SECONDS, instrument_engine
from src.db.reread_guard import GuardedSession, log_dropped_changes
from src.models.base import Base

logger = logging.getLogger(__name__)

# Whether the connection's role may alter the tables (task 39.204): it owns them - the role the migrations run as - or
# it is a superuser.
OWNER_CHECK_SQL = ("SELECT EXISTS (SELECT 1 FROM pg_tables WHERE schemaname = 'public' AND tableowner = current_user)"
                   " OR (SELECT rolsuper FROM pg_roles WHERE rolname = current_user)")
# How long the start waits for that answer: a database that does not answer yet must not hold the start (the health
# check reports it).
OWNER_CHECK_TIMEOUT_S = 5.0


def server_settings() -> dict[str, str]:
    """
    The session limits every connection gets (task 43.6, settings DB_*_TIMEOUT_MS): statement, lock wait and idle
    transaction timeouts, in milliseconds as PostgreSQL takes them; 0 - none.
    """
    return {"statement_timeout": str(settings.DB_STATEMENT_TIMEOUT_MS),
            "lock_timeout": str(settings.DB_LOCK_TIMEOUT_MS),
            "idle_in_transaction_session_timeout": str(settings.DB_IDLE_TX_TIMEOUT_MS)}


# PostgreSQL's codes of a refusal by the session limits (task 43.6): lock_not_available (lock_timeout) and query_canceled
# (statement_timeout). They mean "busy right now", not a broken request.
BUSY_SQLSTATES = frozenset({"55P03", "57014"})


def _driver_errors(exc: BaseException) -> Iterator[BaseException]:
    """The error and the driver errors it wraps (SQLAlchemy's orig, the adapter's __cause__), each once."""
    seen: set[int] = set()
    current: BaseException | None = exc
    while current is not None and id(current) not in seen:
        seen.add(id(current))
        yield current
        current = getattr(current, "orig", None) or current.__cause__


def _sqlstate_in(exc: BaseException, codes: frozenset[str]) -> bool:
    """Whether a database error carries one of these SQLSTATE codes, looking through the wrapped driver errors."""
    return any((getattr(e, "sqlstate", None) or getattr(e, "pgcode", None)) in codes for e in _driver_errors(exc))


def db_key_broken(exc: BaseException, name: str) -> bool:
    """
    Whether a database error is PostgreSQL refusing a write by this unique key or index (asyncpg's constraint_name),
    looking through the wrapped driver errors. False for any other constraint and for SQLite, whose errors name none.
    """
    return any(getattr(e, "constraint_name", None) == name for e in _driver_errors(exc))


def db_busy(exc: BaseException) -> bool:
    """Whether a database error is a session limit's refusal (BUSY_SQLSTATES), looking through the wrapped driver errors."""
    return _sqlstate_in(exc, BUSY_SQLSTATES)


class TimedQueuePool(AsyncAdaptedQueuePool):
    """
    The API's connection pool, timing every checkout into regence_db_pool_get_seconds (task 40.7): the wait for a free
    connection, opening a new one when none is free, and the pre-ping - everything between asking for a connection and
    holding one (the event loop's lag at each await inside counts too, so it is not pure queue wait). A load test then
    shows whether a slow game start or finish waits for the pool. A checkout that fails
    (pool_timeout, a refused connection) is timed too: that wait was real. SQLAlchemy has no event before a checkout
    waits, so the public Pool.connect is wrapped.
    """

    def connect(self) -> PoolProxiedConnection:
        """A connection from the pool, as AsyncAdaptedQueuePool gives it, with the time it took observed."""
        started = time.perf_counter()
        try:
            return super().connect()
        finally:
            DB_POOL_GET_SECONDS.observe(time.perf_counter() - started)


# The engine - one per API process. pool_timeout - how long a request waits for a free connection (DB_POOL_TIMEOUT_S);
# pool_pre_ping checks the connection before handing it out so that after a PostgreSQL restart requests do not fail on
# broken connections. instrument_engine counts busy and opened connections (regence_db_pool_checked_out,
# regence_db_connections_opened_total); TimedQueuePool times every checkout.
engine = create_async_engine(
    settings.async_database_url,
    echo=False,
    future=True,
    poolclass=TimedQueuePool,
    pool_size=settings.DB_POOL_SIZE,
    max_overflow=settings.DB_MAX_OVERFLOW,
    pool_timeout=settings.DB_POOL_TIMEOUT_S,
    pool_pre_ping=True,
    connect_args={"server_settings": server_settings()},
)
instrument_engine(engine)


def make_session_factory(bind: AsyncEngine) -> async_sessionmaker[AsyncSession]:
    """
    A session factory with the options every API session runs with. The tests build theirs with it too (task 39.150), so
    a query flushes and re-reads in a test exactly as it does here; tests/test_session_settings.py checks it.

    autoflush=False: a query does not write pending changes first, so a re-read of a changed row with populate_existing
    drops the change unless the code flushes before it (task 39.140; src/db/reread_guard.py logs every such drop, and
    the tests fail on one). expire_on_commit=False: objects stay readable after commit - WebSocket handlers release the
    connection before sending the reply and keep using the already loaded data. GuardedSession: a Session.refresh that
    drops a change is reported too (task 39.152).
    """
    return async_sessionmaker(bind=bind, autoflush=False, autocommit=False, expire_on_commit=False,
                              sync_session_class=GuardedSession)


AsyncSessionLocal = make_session_factory(engine)

# A re-read that drops an unflushed change of any model is logged as an error (task 39.150, src/db/reread_guard.py) -
# a populate_existing read through the "refresh" event, a Session.refresh through GuardedSession (task 39.152).
event.listen(Base, "refresh", log_dropped_changes, propagate=True)
GuardedSession.refresh_listeners.append(log_dropped_changes)


async def get_db() -> AsyncIterator[AsyncSession]:
    """
    A FastAPI dependency: a database session for one HTTP request, closed after the response. It commits nothing itself -
    changes are saved by the handler or the service.

    For HTTP requests only: the session lives until the end of the request. Long-lived handlers
    (WebSocket) need the get_session_factory factory and a short session for each operation.
    """
    async with AsyncSessionLocal() as session:
        yield session


def get_session_factory() -> async_sessionmaker[AsyncSession]:
    """
    A FastAPI dependency: a session factory for long-lived connections.

    A session from get_db taken by a WebSocket handler would live for the whole connection: the very first query
    opens a transaction, and the pool connection stays busy ("idle in transaction") while
    the player is connected. So a WebSocket opens a short session for each action.
    """
    return AsyncSessionLocal


async def end_reads(db: AsyncSession) -> None:
    """
    Ends the session's open transaction (its reads; nothing pending is expected) so the pool connection is free during
    slow work that needs no database - a password hash waiting for its slot, an engine call. The session opens a new
    transaction by itself on its next query; loaded objects stay readable (expire_on_commit=False). Review 2, N-03/C-10.
    """
    if db.in_transaction():
        try:
            await db.commit()
        except SQLAlchemyError:
            # Only reads were expected; a transaction that already failed is undone instead of hiding the real error.
            await db.rollback()


async def connects_as_schema_owner(bind: AsyncEngine | None = None) -> bool | None:
    """
    True when the engine's role owns the schema's tables or is a superuser (task 39.204, external review 27.12): the API
    then runs with the right to alter and drop every table, which the application role (POSTGRES_APP_USER,
    src/db/roles.py) exists to take away. None when the database cannot be asked within OWNER_CHECK_TIMEOUT_S - the
    start goes on and the health check reports the database.
    """
    async def ask() -> bool:
        async with (bind or engine).connect() as conn:
            return bool((await conn.execute(text(OWNER_CHECK_SQL))).scalar())

    try:
        return await asyncio.wait_for(ask(), OWNER_CHECK_TIMEOUT_S)
    except (SQLAlchemyError, OSError) as exc:     # TimeoutError is an OSError
        logger.warning("Could not check the database role at start: %s", exc)
        return None
