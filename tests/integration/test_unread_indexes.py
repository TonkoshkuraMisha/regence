"""
The unread counters read their partial indexes on a real PostgreSQL (task 45.20): the query's WHERE must imply the
index predicate (src/models/social.py UNREAD_*_WHERE), or the planner silently falls back to every row of the player.
"""
import os
from datetime import UTC, datetime

import pytest
from sqlalchemy import func, insert, select, text
from sqlalchemy.dialects import postgresql

from src.models.social import DirectMessage, Notification
from src.models.user import User
from src.services import direct_messages

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(not os.getenv("TEST_DATABASE_URL"), reason="TEST_DATABASE_URL not set (real PostgreSQL required)"),
]

READ_ROWS = 2_000   # a long read history next to a few unread rows: the partial index is far cheaper than the plain one


async def _plan(db, statement) -> str:
    sql = statement.compile(dialect=postgresql.dialect(), compile_kwargs={"literal_binds": True})
    await db.execute(text("SET LOCAL enable_seqscan = off"))
    return "\n".join(row[0] for row in (await db.execute(text(f"EXPLAIN {sql}"))).all())


async def test_the_unread_counters_use_their_partial_indexes(pg):
    async with pg() as db:
        me, other = User(username="unread_me", hashed_password="pw"), User(username="unread_other", hashed_password="pw")
        db.add_all([me, other])
        await db.commit()
        now = datetime.now(UTC)
        await db.execute(insert(Notification), [
            {"user_id": me.id, "kind": "challenge", "payload": {}, "read_at": now if i >= 2 else None}
            for i in range(READ_ROWS)])
        await db.execute(insert(DirectMessage), [
            {"pair_key": direct_messages.pair_key(me.id, other.id), "sender_id": other.id, "recipient_id": me.id,
             "body": "hi", "read_at": now if i >= 2 else None, "held": False} for i in range(READ_ROWS)])
        await db.commit()
        await db.execute(text("ANALYZE notifications"))
        await db.execute(text("ANALYZE direct_messages"))

        notifications = await _plan(db, select(func.count()).select_from(Notification).where(
            Notification.user_id == me.id, Notification.read_at.is_(None)))
        messages = await _plan(db, select(DirectMessage.sender_id, func.count())
                               .where(*direct_messages._unread_for(me.id)).group_by(DirectMessage.sender_id))
    assert "ix_notifications_unread" in notifications, notifications
    assert "ix_direct_messages_unread" in messages, messages
