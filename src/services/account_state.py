# --- FILE: src/services/account_state.py ---
"""
Whether an account is open (task 23.1): one rule for every place that shows a player to others or lets others reach them.

An account is closed when it is deleted (users.deleted_at, already anonymised) or waiting for deletion
(users.deletion_requested_at, the grace period of src/services/account.py). A closed account has no public profile, is not
in search, leaderboards or feeds, and cannot be written to. The data itself is untouched until the purge, so logging in during
the grace period restores everything.

is_closed answers for a loaded player, open_account gives the same rule as SQL conditions for queries, and
lock_open_accounts reads it under the players' row locks for a start that must not race the closing (task 39.218).
"""

from __future__ import annotations

from collections.abc import Iterable
from datetime import datetime, timedelta

from sqlalchemy import ColumnElement, select
from sqlalchemy.ext.asyncio import AsyncSession

from src.models.user import User


def is_closed(user: User | None) -> bool:
    """Deleted or waiting for deletion; a missing player counts as closed."""
    return user is None or user.deleted_at is not None or user.deletion_requested_at is not None


def open_account() -> tuple[ColumnElement[bool], ...]:
    """SQL conditions of an open account: not deleted and not waiting for deletion."""
    return User.deleted_at.is_(None), User.deletion_requested_at.is_(None)


async def lock_open_accounts(db: AsyncSession, user_ids: Iterable[int], *, exclusive: bool = False) -> set[int]:
    """
    The open accounts among user_ids, their rows locked until the transaction ends, in id order: two callers sharing
    players never wait for each other crosswise (task 39.218). The closing (account.request_deletion) locks its own row
    first. A start that locks while the closing runs waits for its commit and then reads the account closed - PostgreSQL
    checks the open conditions again on the row the closing committed - and a closing that locks after a start waits for
    the start's commit and then sees its game. FOR KEY SHARE by default: it conflicts only with the closing's FOR UPDATE,
    so starts do not wait for each other and never for the rating, anti-cheat or moderation writes on the same rows (FOR
    NO KEY UPDATE) - a round held FOR SHARE deadlocked with a moderator's cheater decision, which locks the player's row
    and then the player's running arenas (Opus review of 39.218). Exclusive (FOR NO KEY UPDATE) for a caller that also
    counts and writes under the lock (the correspondence limits). Rows of closed accounts are not locked: the caller
    refuses them.
    """
    ids = sorted({int(uid) for uid in user_ids})
    if not ids:
        return set()
    query = select(User.id).where(User.id.in_(ids), *open_account()).order_by(User.id)
    query = query.with_for_update(key_share=True) if exclusive else query.with_for_update(read=True, key_share=True)
    return set((await db.scalars(query)).all())


async def lock_own_row(db: AsyncSession, user_id: int) -> None:
    """
    The closing's lock on the player's own row (FOR UPDATE), taken before it checks for games (task 39.218): it conflicts
    with every start's lock_open_accounts (FOR KEY SHARE, FOR NO KEY UPDATE), so a start and the closing of one of its
    players never overlap. It also holds back, for the closing's short transaction, inserts that reference the player.
    """
    await db.execute(select(User.id).where(User.id == int(user_id)).with_for_update())


def delete_after(requested_at: datetime, grace_days: int) -> datetime:
    """The moment after which a requested deletion is carried out (the end of the grace period)."""
    return requested_at + timedelta(days=grace_days)
