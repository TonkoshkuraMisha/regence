# --- FILE: src/services/account_state.py ---
"""
Whether an account is open (task 23.1): one rule for every place that shows a player to others or lets others reach them.

An account is closed when it is deleted (users.deleted_at, already anonymised) or waiting for deletion
(users.deletion_requested_at, the grace period of src/services/account.py). A closed account has no public profile, is not
in search, leaderboards or feeds, and cannot be written to. The data itself is untouched until the purge, so logging in during
the grace period restores everything.

is_closed answers for a loaded player, open_account gives the same rule as SQL conditions for queries, and
lock_open_accounts reads it under the players' shared account locks for a start that must not race the closing, which
takes the lock alone (hold_against_starts; task 39.218).
"""

from __future__ import annotations

from collections.abc import Iterable
from datetime import datetime, timedelta

from sqlalchemy import ColumnElement, select
from sqlalchemy.ext.asyncio import AsyncSession

from src.db.dialect import xact_lock, xact_lock_shared
from src.models.user import User

# The advisory-lock namespace (src/db/dialect.py) of an account's open-or-closing state: a start shares it, the closing
# takes it alone (task 39.218). Other namespaces: moderation.REQUEST_LOCK_NAMESPACE (3993).
ACCOUNT_LOCK_NAMESPACE = 3994


def is_closed(user: User | None) -> bool:
    """Deleted or waiting for deletion; a missing player counts as closed."""
    return user is None or user.deleted_at is not None or user.deletion_requested_at is not None


def open_account() -> tuple[ColumnElement[bool], ...]:
    """SQL conditions of an open account: not deleted and not waiting for deletion."""
    return User.deleted_at.is_(None), User.deletion_requested_at.is_(None)


async def lock_open_accounts(db: AsyncSession, user_ids: Iterable[int], *, exclusive: bool = False) -> set[int]:
    """
    The open accounts among user_ids, read under each player's shared account lock (task 39.218): a start and the
    closing of one of its players (account.request_deletion, hold_against_starts) never overlap. A start that locks while
    the closing runs waits for its commit and then reads the account closed (the read is a new statement after the wait);
    a closing that locks after a start waits for the start's commit and then sees its game. Starts share the lock, so
    they never wait for each other.
    An advisory lock (ACCOUNT_LOCK_NAMESPACE), not the users row: a row lock that conflicts with the closing either meets
    the rating, anti-cheat and moderation writes on the row (FOR SHARE: a round deadlocked with a moderator's cheater
    decision, which locks the player's row and then the player's running arenas - Opus review of 39.218) or blocks
    every foreign-key insert that refers to the player (FOR UPDATE, which test_no_users_for_update forbids). Exclusive
    also locks the rows FOR NO KEY UPDATE, after the account lock, for a caller that counts and writes under them (the
    correspondence limits).
    """
    ids = sorted({int(uid) for uid in user_ids})
    if not ids:
        return set()
    await xact_lock_shared(db, ACCOUNT_LOCK_NAMESPACE, ids)
    query = select(User.id).where(User.id.in_(ids), *open_account()).order_by(User.id)
    if exclusive:
        query = query.with_for_update(key_share=True)
    return set((await db.scalars(query)).all())


async def hold_against_starts(db: AsyncSession, user_id: int) -> None:
    """
    The closing's exclusive account lock, taken before it checks for games (task 39.218): it waits for the starts that
    hold the player's shared lock (lock_open_accounts) and holds back new ones until the closing commits.
    """
    await xact_lock(db, ACCOUNT_LOCK_NAMESPACE, int(user_id))


def delete_after(requested_at: datetime, grace_days: int) -> datetime:
    """The moment after which a requested deletion is carried out (the end of the grace period)."""
    return requested_at + timedelta(days=grace_days)
