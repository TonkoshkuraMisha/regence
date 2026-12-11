"""
The PostgreSQL connection: the asynchronous SQLAlchemy engine and the session factory.

The database address is assembled from the POSTGRES_* settings (settings.async_database_url), the pool size - DB_POOL_SIZE and
DB_MAX_OVERFLOW per API process, and every connection gets the session limits of server_settings (task 43.6). Two ways to
get a session:

* get_db - a FastAPI dependency for an HTTP request: the session lives until the end of the request;
* get_session_factory - a factory for long-lived connections (WebSocket): the handler opens a short session per
  action, otherwise a pool connection would be busy all the time the player's tab is open.

Celery background tasks create their own engine for each task (src/worker/tasks.py). end_reads frees a request's
connection before slow work that needs no database.
"""

from collections.abc import AsyncIterator

from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from src.core.config import settings
from src.core.observability import instrument_engine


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


def db_busy(exc: BaseException) -> bool:
    """Whether a database error is a session limit's refusal (BUSY_SQLSTATES), looking through the wrapped driver errors."""
    seen: set[int] = set()
    current: BaseException | None = exc
    while current is not None and id(current) not in seen:
        seen.add(id(current))
        if (getattr(current, "sqlstate", None) or getattr(current, "pgcode", None)) in BUSY_SQLSTATES:
            return True
        current = getattr(current, "orig", None) or current.__cause__
    return False


# The engine - one per API process. pool_timeout - how long a request waits for a free connection (DB_POOL_TIMEOUT_S);
# pool_pre_ping checks the connection before handing it out so that after a PostgreSQL restart requests do not fail on
# broken connections. instrument_engine counts busy connections for the regence_db_pool_checked_out metric.
engine = create_async_engine(
    settings.async_database_url,
    echo=False,
    future=True,
    pool_size=settings.DB_POOL_SIZE,
    max_overflow=settings.DB_MAX_OVERFLOW,
    pool_timeout=settings.DB_POOL_TIMEOUT_S,
    pool_pre_ping=True,
    connect_args={"server_settings": server_settings()},
)
instrument_engine(engine)

# The session factory. expire_on_commit=False: objects stay readable after commit - WebSocket handlers
# release the connection before sending the reply and keep using the already loaded data.
AsyncSessionLocal = async_sessionmaker(
    bind=engine,
    autoflush=False,
    autocommit=False,
    expire_on_commit=False,
)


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

