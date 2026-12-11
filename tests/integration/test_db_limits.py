"""
The session limits reach PostgreSQL (task 43.6): an engine built the way the API's is (src/db/session.server_settings in
connect_args) runs every statement under statement_timeout - a runaway one is cancelled instead of holding the connection
- and waits for a lock at most lock_timeout.
"""

import os

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import create_async_engine
from sqlalchemy.pool import NullPool

from src.core.config import settings
from src.db import session

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(not os.getenv("TEST_DATABASE_URL"), reason="TEST_DATABASE_URL not set (real PostgreSQL required)"),
]


async def test_a_statement_over_its_limit_is_cancelled(monkeypatch):
    monkeypatch.setattr(settings, "DB_STATEMENT_TIMEOUT_MS", 200)
    engine = create_async_engine(os.environ["TEST_DATABASE_URL"], poolclass=NullPool,
                                 connect_args={"server_settings": session.server_settings()})
    try:
        async with engine.connect() as conn:
            assert (await conn.scalar(text("SHOW statement_timeout"))) == "200ms"
            assert (await conn.scalar(text("SHOW lock_timeout"))) == "10s"
            with pytest.raises(DBAPIError):
                await conn.execute(text("SELECT pg_sleep(1)"))
    finally:
        await engine.dispose()
