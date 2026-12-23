# --- FILE: tests/integration/conftest.py ---
"""
Shared fixtures for integration tests on a real PostgreSQL: an empty schema built from the models for each test and a
session factory without a connection pool (each competing session has its own connection, otherwise the races are fake),
and a real Redis (TEST_REDIS_URL) put in place of the in-memory mock - real WATCH/MULTI. The sessions take production's
options (make_session_factory, task 39.150): a race proved here is proved for the API's sessions.
The database address is the TEST_DATABASE_URL variable (set in CI by .github/workflows/ci.yml); without it the
module tests are skipped by their own skipif marker.
"""

import os

import pytest
import redis.asyncio as redis_asyncio
from sqlalchemy.ext.asyncio import create_async_engine
from sqlalchemy.pool import NullPool

from src.db.session import make_session_factory
from src.models.base import Base

DATABASE_URL = os.getenv("TEST_DATABASE_URL")
REDIS_URL = os.getenv("TEST_REDIS_URL")


@pytest.fixture
async def pg():
    """Session factory for the real database; the schema is recreated before a test and dropped after."""
    engine = create_async_engine(DATABASE_URL, poolclass=NullPool)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
        await conn.run_sync(Base.metadata.create_all)
    yield make_session_factory(engine)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
    await engine.dispose()


@pytest.fixture
async def real_redis(monkeypatch):
    """The real Redis for the game state and the shared client; flushed before and after the test."""
    from src.services.game_state import state_manager

    client = redis_asyncio.from_url(REDIS_URL, decode_responses=True)
    await client.flushdb()
    monkeypatch.setattr(state_manager, "redis", client)
    monkeypatch.setattr("src.db.redis.redis_client", client)
    # Publishing background analysis to the Celery broker is disabled by the shared no_celery_publish fixture (conftest).
    yield client
    await client.flushdb()
    await client.aclose()
