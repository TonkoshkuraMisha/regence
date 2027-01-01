"""
A lock is taken before the caller's pending writes, on a real PostgreSQL (task 39.247, SQLAlchemy 2.1). 2.1 autoflushes
before every statement, Core text() included, so xact_lock would first write what the caller had added and only then
queue on the lock: the write lands outside the order the lock keeps, and a holder of the lock that writes the same key
then waits on the queued caller's row while the caller waits on its lock - a deadlock. dialect.take_lock runs the lock
without an autoflush; the pending row is written by the next ORM statement, after the lock, as in 2.0. The API's sessions
do not autoflush at all (make_session_factory); the Celery tasks' do (worker.tasks._task_sessions), so the queued
session here is a task's.
"""

import asyncio
import os

import pytest
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from src.db.dialect import xact_lock
from src.models.user import User
from src.worker.tasks import _task_sessions
from tests.lock_probe import another_waits_on_a_lock

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(not os.getenv("TEST_DATABASE_URL"),
                       reason="TEST_DATABASE_URL not set (real PostgreSQL required)"),
]

NAMESPACE, KEY = 3999, 7


async def test_a_pending_write_waits_behind_the_lock_not_in_front_of_it(pg):
    task_sessions = _task_sessions(pg.kw["bind"])
    async with pg() as holder, task_sessions() as queued:
        await xact_lock(holder, NAMESPACE, KEY)
        queued.add(User(username="same_name", hashed_password="pw"))
        waiting = asyncio.create_task(xact_lock(queued, NAMESPACE, KEY))
        assert await another_waits_on_a_lock(pg)
        # Flushed before the lock, the queued row would hold the name: this insert would wait on it - a deadlock.
        holder.add(User(username="same_name", hashed_password="pw"))
        await asyncio.wait_for(holder.commit(), timeout=5)
        await asyncio.wait_for(waiting, timeout=5)
        assert len(queued.new) == 1                  # still pending after the lock
        with pytest.raises(IntegrityError):
            await queued.flush()                     # written after the lock: the holder's committed row wins
        await queued.rollback()
    async with pg() as db:
        assert await db.scalar(select(func.count()).select_from(User).where(User.username == "same_name")) == 1
