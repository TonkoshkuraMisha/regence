"""
Unread counts use their partial indexes on PostgreSQL (task 45.20): the bell's count (notifications.unread_count) and the
messages badge (direct_messages._unread_for) read only a player's unread rows, however many read ones pile up. The plan
is asked with sequential scans off, over a table where most rows are read, so the planner chooses between the indexes
by their size - the partial one wins only if its predicate is proved by the query's own filter.
"""

import os

import pytest
from sqlalchemy import func, select, text

from src.models.social import DirectMessage, Notification
from src.models.user import User
from src.services import direct_messages, email_links, notifications

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(not os.getenv("TEST_DATABASE_URL"), reason="TEST_DATABASE_URL not set (real PostgreSQL required)"),
]

READ_ROWS = 2000
UNREAD_ROWS = 5


async def _plan(db, query) -> str:
    compiled = query.compile(dialect=db.bind.dialect, compile_kwargs={"literal_binds": True})
    await db.execute(text("SET enable_seqscan = off"))
    return "\n".join((await db.execute(text(f"EXPLAIN {compiled}"))).scalars())


async def test_the_unread_counts_read_only_the_unread_rows(pg):
    async with pg() as db:
        me, other = User(username="unread_me", hashed_password="pw"), User(username="unread_other", hashed_password="pw")
        db.add_all([me, other])
        await db.flush()
        read_at = func.now()
        db.add_all([Notification(user_id=me.id, kind="challenge", payload={}, read_at=read_at) for _ in range(READ_ROWS)]
                   + [Notification(user_id=me.id, kind="challenge", payload={}) for _ in range(UNREAD_ROWS)])
        key = direct_messages.pair_key(me.id, other.id)
        db.add_all([DirectMessage(pair_key=key, sender_id=other.id, recipient_id=me.id, body="hi", read_at=read_at)
                    for _ in range(READ_ROWS)]
                   + [DirectMessage(pair_key=key, sender_id=other.id, recipient_id=me.id, body="hi")
                      for _ in range(UNREAD_ROWS)])
        await db.commit()
        await db.execute(text("ANALYZE notifications"))
        await db.execute(text("ANALYZE direct_messages"))

        assert await db.scalar(notifications.unread_count(me.id)) == UNREAD_ROWS
        assert "ix_notifications_unread" in await _plan(db, notifications.unread_count(me.id))
        badge = select(func.count()).select_from(DirectMessage).where(*direct_messages._unread_for(me.id))
        assert await db.scalar(badge) == UNREAD_ROWS
        assert "ix_direct_messages_unread" in await _plan(db, badge)


async def test_an_address_lookup_reads_the_lower_email_index(pg):
    """
    Task 39.98: password reset (without login) and the address check filter on lower(email) (email_links.address_is);
    the plain index on email cannot serve that expression, so each request read the whole users table.
    """
    async with pg() as db:
        db.add_all([User(username=f"addr_{i}", hashed_password="pw", email=f"player{i}@example.com") for i in range(200)])
        await db.commit()
        await db.execute(text("ANALYZE users"))
        lookup = select(User.id).where(email_links.address_is("player7@example.com"))
        assert await db.scalar(lookup) is not None
        assert "ix_users_email_lower" in await _plan(db, lookup)
