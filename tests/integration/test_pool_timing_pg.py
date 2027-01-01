# --- FILE: tests/integration/test_pool_timing_pg.py ---
"""
The API's connection pool on real PostgreSQL (task 40.7): TimedQueuePool with asyncpg and the pre-ping the API uses
hands out connections as the plain pool does, times every checkout into regence_db_pool_get_seconds and counts each
connection it opens; a checkout that waits for the only busy connection is timed with its wait. SQLite cannot show the
asyncpg pre-ping path or a real connection being opened.
"""

import asyncio
import os

import pytest
from prometheus_client import REGISTRY
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

from src.core.observability import instrument_engine
from src.db.session import TimedQueuePool, server_settings

pytestmark = pytest.mark.skipif(not os.getenv("TEST_DATABASE_URL"), reason="TEST_DATABASE_URL is not set")

HELD_S = 0.2


def _sample(name: str) -> float:
    return REGISTRY.get_sample_value(name) or 0.0


async def test_the_timed_pool_times_a_wait_for_the_busy_connection_on_postgresql():
    engine = create_async_engine(os.environ["TEST_DATABASE_URL"], poolclass=TimedQueuePool, pool_size=1,
                                 max_overflow=0, pool_timeout=5, pool_pre_ping=True,
                                 connect_args={"server_settings": server_settings()})
    instrument_engine(engine)
    count, total = _sample("regence_db_pool_get_seconds_count"), _sample("regence_db_pool_get_seconds_sum")
    opened = _sample("regence_db_connections_opened_total")
    try:
        async with engine.connect() as holder:
            assert (await holder.execute(text("SELECT 1"))).scalar() == 1

            async def second() -> int:
                async with engine.connect() as conn:
                    return int((await conn.execute(text("SELECT 2"))).scalar_one())

            waiting = asyncio.create_task(second())
            await asyncio.sleep(HELD_S)
            assert not waiting.done()
        assert await waiting == 2
        assert _sample("regence_db_pool_get_seconds_count") == count + 2
        assert _sample("regence_db_pool_get_seconds_sum") - total >= HELD_S * 0.9
        assert _sample("regence_db_connections_opened_total") == opened + 1   # the one connection, reused
    finally:
        await engine.dispose()
