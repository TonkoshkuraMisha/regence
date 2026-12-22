"""
A password change and a reset by e-mail at the same moment, on a real PostgreSQL (task 39.122, cold audit 22.12). The
token version was raised from the value a session had read, and change_password wrote its new hash over whatever was
stored: an intruder's change that had proved the leaked password before the owner's reset committed overwrote the
owner's new password and wrote the same version, so both kept their sessions. Now the version is `token_version + 1` in
the database (auth_sessions.bump_token_version) and a change writes only over the hash it checked
(auth_sessions.write_password, a locked read). SQLite does not enforce FOR UPDATE, so only these tests prove it.
"""

import asyncio
import os

import pytest

from src.core.security import check_password, get_password_hash
from src.models.user import User
from src.services import auth_sessions, email_links

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(not os.getenv("TEST_DATABASE_URL"), reason="TEST_DATABASE_URL not set (real PostgreSQL required)"),
]

LOCK_WAIT_S = 10.0     # how long a test waits to see the competing session queued on a lock
LOCK_POLL_S = 0.05
OWNER_PASSWORD = "the-owners-fresh-pass"


async def another_waits_on_a_lock(pg) -> bool:
    """Whether another session of this database is queued on a lock within LOCK_WAIT_S (pg_stat_activity)."""
    from sqlalchemy import text

    async with pg() as probe:
        for _ in range(int(LOCK_WAIT_S / LOCK_POLL_S)):
            waiting = await probe.scalar(text("SELECT count(*) FROM pg_stat_activity WHERE wait_event_type = 'Lock' "
                                              "AND datname = current_database()"))
            # pg_stat_activity is read once per transaction: without ending it, a waiter that queues after the first
            # look is never seen.
            await probe.rollback()
            if waiting:
                return True
            await asyncio.sleep(LOCK_POLL_S)
    return False


async def _player(pg, name: str) -> tuple[int, str, str]:
    """A player with a confirmed address and a password; returns the id, the stored hash and a reset link."""
    async with pg() as db:
        player = User(username=name, hashed_password=get_password_hash("the-leaked-password"),
                      email=f"{name}@example.com")
        db.add(player)
        await db.commit()
        link = await email_links._issue(db, player, email_links.RESET, player.email, 3600)
        return player.id, player.hashed_password, link


async def _reset(pg, link: str) -> None:
    async with pg() as db:
        await email_links.confirm_reset(db, link, OWNER_PASSWORD)


async def _stored(pg, user_id: int) -> tuple[str, int]:
    async with pg() as db:
        player = await db.get(User, user_id)
        assert player is not None
        return player.hashed_password, player.token_version


async def test_a_change_checked_before_a_reset_committed_is_refused(pg):
    """The intruder proved the old password; the owner's reset commits while the new hash is computed: refused."""
    user_id, checked, link = await _player(pg, "reset_first")
    await _reset(pg, link)
    async with pg() as db:
        intruder = await db.get(User, user_id)
        assert intruder is not None
        assert await auth_sessions.write_password(db, intruder, checked, get_password_hash("the-intruders-pass")) is False
        await db.rollback()
    stored, version = await _stored(pg, user_id)
    assert await check_password(OWNER_PASSWORD, stored) and version == 1


async def test_a_reset_during_a_change_waits_and_wins(pg):
    """The change holds the row (written, not committed) when the reset comes: the reset waits, then its password stands."""
    user_id, checked, link = await _player(pg, "change_first")
    async with pg() as db:
        intruder = await db.get(User, user_id)
        assert intruder is not None
        assert await auth_sessions.write_password(db, intruder, checked, get_password_hash("the-intruders-pass"))
        await auth_sessions.bump_token_version(db, intruder)
        reset = asyncio.create_task(_reset(pg, link))
        try:
            assert await another_waits_on_a_lock(pg)
        finally:
            await db.commit()  # on every path: the reset waits for this lock and would otherwise never end
            await reset
    stored, version = await _stored(pg, user_id)
    assert await check_password(OWNER_PASSWORD, stored) and version == 2


async def test_two_revocations_at_once_raise_the_version_twice(pg):
    """Each revocation adds one to the stored version: the second never writes back the value the first passed."""
    user_id, _, _ = await _player(pg, "revoked_twice")
    async with pg() as first, pg() as second:
        one = await first.get(User, user_id)
        two = await second.get(User, user_id)
        assert one is not None and two is not None and one.token_version == two.token_version == 0
        assert await auth_sessions.bump_token_version(first, one) == 1
        later = asyncio.create_task(auth_sessions.bump_token_version(second, two))
        try:
            assert await another_waits_on_a_lock(pg)
        finally:
            await first.commit()  # on every path: the second bump waits for this lock
            assert await later == 2
        await second.commit()
    assert (await _stored(pg, user_id))[1] == 2


async def test_a_reset_meeting_a_change_never_deadlocks(pg):
    """
    Review of 39.122: the change holds the player and then spends the reset links; the reset used to mark its link and
    then wait for the player - each waited for the other and PostgreSQL aborted one (40P01). Every writer now takes the
    player first: the reset waits before touching its link, then finds it spent by the change (the owner asks again).
    """
    user_id, checked, link = await _player(pg, "deadlock_pair")
    async with pg() as db:
        intruder = await db.get(User, user_id)
        assert intruder is not None
        assert await auth_sessions.write_password(db, intruder, checked, get_password_hash("the-intruders-pass"))
        reset = asyncio.create_task(_reset_outcome(pg, link))
        try:
            assert await another_waits_on_a_lock(pg)
            await email_links.spend_unused(db, user_id, email_links.RESET)
            await auth_sessions.bump_token_version(db, intruder)
        finally:
            await db.commit()
    assert await reset == "email_link_invalid"
    assert (await _stored(pg, user_id))[1] == 1


async def _reset_outcome(pg, link: str) -> str:
    from src.core.errors import ApiError

    try:
        await _reset(pg, link)
        return "reset"
    except ApiError as refused:
        return refused.code
