"""
Statements that depend on the database dialect: PostgreSQL in production and in the integration tests, SQLite in the
fast tests. dialect_insert gives the INSERT that supports ON CONFLICT for the session's dialect - the one way to write
"insert unless it is already there" atomically instead of "check, then write" (used by mail suppression, the position
index and arena reminders).
"""

from typing import Any

from sqlalchemy.dialects import postgresql, sqlite
from sqlalchemy.ext.asyncio import AsyncSession


def dialect_insert(db: AsyncSession, model: type[Any]) -> postgresql.Insert | sqlite.Insert:
    """INSERT with ON CONFLICT support for the session's dialect."""
    return postgresql.insert(model) if db.bind.dialect.name == "postgresql" else sqlite.insert(model)
