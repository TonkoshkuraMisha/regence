"""
The daily purge and a restore at the same moment, on a real PostgreSQL (task 39.118, cold audit 22.12). purge_due read
the due accounts once and then erased each without a lock or a second look, and restore wrote with no condition: a
player restoring while the purge ran signed in and still lost the account for good. The purge now locks the account and
checks again that it is due; restore is one conditional UPDATE. SQLite does not enforce FOR UPDATE, so only these tests
prove it.
"""

import asyncio
import os
from datetime import UTC, datetime, timedelta

import pytest

from src.core.config import settings
from src.core.errors import ApiError
from src.models.user import User
from src.services import account

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(not os.getenv("TEST_DATABASE_URL"), reason="TEST_DATABASE_URL not set (real PostgreSQL required)"),
]

LOCK_WAIT_S = 10.0     # how long a test waits to see the competing session queued on a lock
LOCK_POLL_S = 0.05


async def _another_waits_on_a_lock(pg) -> bool:
    """Whether another session of this database is queued on a lock within LOCK_WAIT_S (pg_stat_activity)."""
    from sqlalchemy import text

    async with pg() as probe:
        for _ in range(int(LOCK_WAIT_S / LOCK_POLL_S)):
            if await probe.scalar(text("SELECT count(*) FROM pg_stat_activity WHERE wait_event_type = 'Lock' "
                                       "AND datname = current_database()")):
                return True
            await asyncio.sleep(LOCK_POLL_S)
    return False


async def _due_account(pg, name: str) -> int:
    """An account whose grace period ended a day ago."""
    async with pg() as db:
        player = User(username=name, hashed_password="x", email=f"{name}@example.com",
                      deletion_requested_at=datetime.now(UTC)
                      - timedelta(days=settings.ACCOUNT_DELETION_GRACE_DAYS + 1))
        db.add(player)
        await db.commit()
        return player.id


async def _restore(pg, user_id: int) -> str:
    async with pg() as db:
        try:
            await account.restore(db, await db.get(User, user_id))
            return "restored"
        except ApiError as refused:
            return refused.code


async def _purge(pg) -> int:
    async with pg() as db:
        return await account.purge_due(db)


async def _state(pg, user_id: int) -> tuple[datetime | None, datetime | None, str | None]:
    async with pg() as db:
        player = await db.get(User, user_id)
        assert player is not None
        return player.deletion_requested_at, player.deleted_at, player.email


async def test_a_restore_during_the_erasure_waits_and_is_refused(pg, monkeypatch):
    """
    The purge has locked the account and is erasing it when the player restores: the restore waits for the commit and
    then finds the account erased - refused (login_failed), not a session for a row that is gone.
    """
    user_id = await _due_account(pg, "leaving_player")
    real = account.anonymise
    entered = asyncio.Event()
    waited: list[bool] = []

    async def hold_while_erasing(db, user, now=None):
        entered.set()
        waited.append(await _another_waits_on_a_lock(pg))
        await real(db, user, now)

    monkeypatch.setattr(account, "anonymise", hold_while_erasing)
    purge = asyncio.create_task(_purge(pg))
    restore: asyncio.Task[str] | None = None
    try:
        await asyncio.wait_for(entered.wait(), LOCK_WAIT_S)
        restore = asyncio.create_task(_restore(pg, user_id))
        outcome = (await purge, await restore)
    finally:
        for task in (purge, restore):  # a failure above leaves no task running into the next test
            if task is not None and not task.done():
                task.cancel()
    assert outcome == (1, "login_failed")
    assert waited == [True]
    _, deleted_at, email = await _state(pg, user_id)
    assert deleted_at is not None and email is None


async def test_a_restore_after_the_list_was_read_keeps_the_account(pg, monkeypatch):
    """
    The purge has read its list of due accounts when the player restores (before the purge reaches the account): the
    purge checks again under the lock and leaves the restored account alone. Without the second check it was erased.
    """
    user_id = await _due_account(pg, "returning_player")
    real = account._lock_due

    async def restore_first(db, locked_id, cutoff):
        assert await _restore(pg, locked_id) == "restored"
        return await real(db, locked_id, cutoff)

    monkeypatch.setattr(account, "_lock_due", restore_first)
    assert await _purge(pg) == 0
    requested, deleted_at, email = await _state(pg, user_id)
    assert requested is None and deleted_at is None and email == "returning_player@example.com"
