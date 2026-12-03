"""
Database roles on a real PostgreSQL (task 35.13): after scripts/db_roles.py's statements the application role reads and
changes rows but cannot create or drop a table, the read-only role cannot change a row, and a table created later by
the owner (a future migration) is reachable at once. Runs where TEST_DATABASE_URL is set (CI), as its superuser owner.
"""

import os
import uuid

import pytest
from sqlalchemy import text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import create_async_engine
from sqlalchemy.pool import NullPool

from src.db.roles import configured_roles, role_statements
from src.db.roles_columns import model_columns

DATABASE_URL = os.getenv("TEST_DATABASE_URL")

pytestmark = pytest.mark.skipif(not DATABASE_URL, reason="needs TEST_DATABASE_URL (a real PostgreSQL)")


async def _run(url, *statements: str) -> None:
    engine = create_async_engine(url, poolclass=NullPool)
    try:
        async with engine.begin() as conn:
            for statement in statements:
                await conn.execute(text(statement))
    finally:
        await engine.dispose()


async def _refused(url, statement: str) -> bool:
    try:
        await _run(url, statement)
    except DBAPIError as exc:
        return "permission denied" in str(exc) or "must be owner" in str(exc)
    return False


async def test_the_app_role_changes_rows_only_and_the_reader_reads_only(pg):
    owner_url = make_url(DATABASE_URL)
    suffix = uuid.uuid4().hex[:6]
    app_name, ro_name = f"it_app_{suffix}", f"it_ro_{suffix}"
    roles = configured_roles(app_name, "app-pw", ro_name, "ro-pw")
    await _run(DATABASE_URL, *role_statements(owner_url.username, owner_url.database, roles, model_columns()))
    app_url = owner_url.set(username=app_name, password="app-pw")
    ro_url = owner_url.set(username=ro_name, password="ro-pw")
    try:
        await _run(app_url, "INSERT INTO users (username, hashed_password, is_cheater, trust_factor) "
                            "VALUES ('role_check', 'x', false, 100)",
                   "UPDATE users SET trust_factor = 99 WHERE username = 'role_check'")
        assert await _refused(app_url, "CREATE TABLE intruder (id int)")
        assert await _refused(app_url, "DROP TABLE users")
        assert await _refused(app_url, "ALTER TABLE users ADD COLUMN intruder int")

        await _run(ro_url, "SELECT count(*) FROM users")
        assert await _refused(ro_url, "DELETE FROM users")
        # Secrets stay closed to the reader (task 39.18): the hashes, the address, one-time links, private messages.
        await _run(ro_url, "SELECT id, username, rapid_rating FROM users")
        for secret in ("SELECT hashed_password FROM users", "SELECT email FROM users", "SELECT * FROM users",
                       "SELECT totp_secret_enc FROM users", "SELECT count(*) FROM email_tokens",
                       "SELECT count(*) FROM direct_messages", "SELECT count(*) FROM push_subscriptions",
                       "SELECT code FROM invites", "SELECT subject FROM oauth_identities",
                       "SELECT message_text FROM reports", "SELECT payload FROM notifications"):
            assert await _refused(ro_url, secret), secret
        await _run(app_url, "SELECT hashed_password, email FROM users")  # the application still reads them

        # A table of a later migration: the default privileges reach it without rerunning the script.
        await _run(DATABASE_URL, "CREATE TABLE later_table (id serial PRIMARY KEY, note text)")
        await _run(app_url, "INSERT INTO later_table (note) VALUES ('ok')")
        await _run(ro_url, "SELECT * FROM later_table")
    finally:
        await _run(DATABASE_URL, "DROP TABLE IF EXISTS later_table",
                   f"DROP OWNED BY {app_name}", f"DROP OWNED BY {ro_name}",
                   f"DROP ROLE {app_name}", f"DROP ROLE {ro_name}")
