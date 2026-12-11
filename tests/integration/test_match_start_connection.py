"""
Task 51.4 on a real PostgreSQL and Redis (CLAUDE.md 5.3): while a match start sends match_found and the start-of-game
pings, no backend of the test database sits "idle in transaction" - the start's connection went back before the sends,
so a player's slow socket cannot hold a pool connection. The unit guard (tests/test_match_start_session.py) checks the
session's own state on every start path; this one asks the server itself.
"""

import os

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine
from sqlalchemy.pool import NullPool

from src.models.user import User
from src.services.connection_manager import manager
from src.services.matchmaker import matchmaker

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(not os.getenv("TEST_DATABASE_URL") or not os.getenv("TEST_REDIS_URL"),
                       reason="TEST_DATABASE_URL / TEST_REDIS_URL not set (real PostgreSQL and Redis required)"),
]

IDLE_IN_TRANSACTION = text(
    "SELECT count(*) FROM pg_stat_activity "
    "WHERE datname = current_database() AND state LIKE 'idle in transaction%' AND pid <> pg_backend_pid()"
)


async def test_no_backend_is_idle_in_transaction_while_a_match_is_announced(pg, real_redis, monkeypatch):
    watcher = create_async_engine(os.environ["TEST_DATABASE_URL"], poolclass=NullPool)
    async with pg() as db:
        challenger, acceptor = User(username="conn_c", hashed_password="pw"), User(username="conn_a", hashed_password="pw")
        db.add_all([challenger, acceptor])
        await db.commit()
        c_id, a_id = challenger.id, acceptor.id
    seen: list[tuple[str, int]] = []

    async def spy(message, user_id):
        async with watcher.connect() as conn:
            seen.append((str(message.get("event")), int((await conn.execute(IDLE_IN_TRANSACTION)).scalar_one())))

    monkeypatch.setattr(manager, "send_personal_message", spy)
    try:
        async with pg() as db:
            await matchmaker.join_queue(c_id, "conn_c", 1500, 180000, 0, db=db)
            await db.get(User, a_id)                     # the caller's own read: a transaction is open on entry
            await matchmaker.accept_challenge(c_id, a_id, manager, db=db)
    finally:
        await watcher.dispose()
    assert [event for event, _ in seen].count("match_found") == 2
    assert [idle for _, idle in seen] == [0] * len(seen), seen
