"""
The API's start-up role check on a real PostgreSQL (task 39.204, external review 27.12): the owner of the tables is
told apart from the application role, which reads and writes rows only (src/db/roles.py).
"""

import os

import pytest
from sqlalchemy import text
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import create_async_engine
from sqlalchemy.pool import NullPool

from src.db.session import connects_as_schema_owner

DATABASE_URL = os.getenv("TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(not DATABASE_URL, reason="TEST_DATABASE_URL is not set")
APP_ROLE, APP_PASSWORD = "regence_probe_app", "probe-only"


async def test_the_owner_is_told_apart_from_the_application_role(pg):
    owner = create_async_engine(DATABASE_URL, poolclass=NullPool)
    database = make_url(DATABASE_URL).database
    async with owner.begin() as conn:
        await conn.execute(text(f"DROP ROLE IF EXISTS {APP_ROLE}"))
        await conn.execute(text(f"CREATE ROLE {APP_ROLE} LOGIN PASSWORD '{APP_PASSWORD}'"))
        await conn.execute(text(f"GRANT CONNECT ON DATABASE {database} TO {APP_ROLE}"))
        await conn.execute(text(f"GRANT USAGE ON SCHEMA public TO {APP_ROLE}"))
        await conn.execute(text(f"GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO {APP_ROLE}"))
    app = create_async_engine(make_url(DATABASE_URL).set(username=APP_ROLE, password=APP_PASSWORD), poolclass=NullPool)
    try:
        assert await connects_as_schema_owner(owner) is True
        assert await connects_as_schema_owner(app) is False
        async with owner.begin() as conn:                      # a superuser that owns nothing may still alter tables
            await conn.execute(text(f"ALTER ROLE {APP_ROLE} SUPERUSER"))
        assert await connects_as_schema_owner(app) is True
    finally:
        await app.dispose()
        async with owner.begin() as conn:
            await conn.execute(text(f"DROP OWNED BY {APP_ROLE}"))
            await conn.execute(text(f"REVOKE CONNECT ON DATABASE {database} FROM {APP_ROLE}"))
            await conn.execute(text(f"DROP ROLE {APP_ROLE}"))
        await owner.dispose()
