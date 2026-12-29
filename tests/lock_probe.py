"""
"Another session is queued on a lock" for the integration race tests on a real PostgreSQL (task 39.127): a test holds
the first writer until PostgreSQL shows the second one waiting, so the race is proved by the database, not by timing.

pg_stat_activity is read once per transaction (PostgreSQL keeps a snapshot of the backends until the transaction ends),
so the probe ends its transaction after every look; the earlier copies polled in one transaction and could not see a
waiter that queued after their first look - they passed only because the waiter was usually quicker.
"""

import asyncio

from sqlalchemy import text

# How long a test waits to see the competing session queued on a lock, and how often it looks.
LOCK_WAIT_S = 10.0
LOCK_POLL_S = 0.05

_WAITERS = text("SELECT count(*) FROM pg_stat_activity WHERE wait_event_type = 'Lock' AND datname = current_database()")


async def another_waits_on_a_lock(pg) -> bool:
    """Whether another session of this database is queued on a lock within LOCK_WAIT_S; pg - the session factory."""
    return await sessions_wait_on_a_lock(pg, 1)


async def sessions_wait_on_a_lock(pg, count: int) -> bool:
    """Whether at least count other sessions of this database are queued on a lock within LOCK_WAIT_S."""
    async with pg() as probe:
        for _ in range(int(LOCK_WAIT_S / LOCK_POLL_S)):
            waiting = await probe.scalar(_WAITERS)
            await probe.rollback()  # a fresh snapshot of pg_stat_activity next time
            if waiting >= count:
                return True
            await asyncio.sleep(LOCK_POLL_S)
    return False
