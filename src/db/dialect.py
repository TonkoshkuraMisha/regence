"""
Statements that depend on the database dialect: PostgreSQL in production and in the integration tests, SQLite in the
fast tests. dialect_insert gives the INSERT that supports ON CONFLICT for the session's dialect - the one way to write
"insert unless it is already there" atomically instead of "check, then write" (used by mail suppression, the position
index and arena reminders) - and xact_lock / xact_lock_shared, a lock on a number for the rest of the transaction,
taken without an autoflush (take_lock).
"""

from typing import Any

from sqlalchemy import TextClause, text
from sqlalchemy.dialects import postgresql, sqlite
from sqlalchemy.ext.asyncio import AsyncSession


def dialect_insert(db: AsyncSession, model: type[Any]) -> postgresql.Insert | sqlite.Insert:
    """INSERT with ON CONFLICT support for the session's dialect."""
    return postgresql.insert(model) if db.get_bind().dialect.name == "postgresql" else sqlite.insert(model)


async def take_lock(db: AsyncSession, statement: TextClause, params: dict[str, Any] | None = None) -> None:
    """
    Runs a statement that takes a lock (an advisory lock, LOCK TABLE) without flushing the session first. SQLAlchemy 2.1
    autoflushes before every statement, Core text() included (2.0 did it only before ORM statements): the objects the
    caller has added would then be written before the lock is taken, outside the order the lock exists to keep (the
    race-proofed paths of moderation, account_state and the guardian letters, task 39.247). They are flushed by the next
    ORM statement after the lock, as before.
    """
    with db.no_autoflush:
        await db.execute(statement, params)


async def xact_lock(db: AsyncSession, namespace: int, key: int) -> None:
    """
    Serialize one kind of write per key (a player's id) until the transaction ends: pg_advisory_xact_lock(namespace,
    key). Unlike a row lock it conflicts with nothing else, so it cannot deadlock against code that locks the same rows
    in another order (review of 39.93) - as long as its holder takes no row lock after it that another holder of a row
    may wait on; a caller that needs both takes the row first (account_state). The namespace tells the kinds apart (each
    caller names its constant). SQLite, one writer at a time, needs none.
    """
    if db.get_bind().dialect.name == "postgresql":
        await take_lock(db, text("SELECT pg_advisory_xact_lock(:namespace, :key)"), {"namespace": namespace, "key": key})


async def xact_lock_shared(db: AsyncSession, namespace: int, keys: list[int]) -> None:
    """
    The shared form of xact_lock on several keys at once (one statement, keys in the given order): holders of the shared
    lock never wait for each other, only for the one holding xact_lock on the same key, and it for them.
    """
    if keys and db.get_bind().dialect.name == "postgresql":
        await take_lock(db, text("SELECT pg_advisory_xact_lock_shared(:namespace, key) "
                                 "FROM unnest(CAST(:keys AS integer[])) WITH ORDINALITY AS k(key, n) ORDER BY n"),
                        {"namespace": namespace, "keys": keys})
