"""
Who may reach whom (task 36.1, 02.12.2026): one place for the rules that guard invitations between players, so every
kind of invitation applies the same ones (they used to be four copies of the block check, and none protected children).

* A block in either direction closes everything between the two (blocked_either_way): direct challenges,
  correspondence challenges, joining a simul or a club. The refusal is one code, challenge_closed, so the blocked player
  does not learn which side blocked.
* A personal invitation - a direct challenge or a correspondence challenge addressed to one player - also respects kid
  mode (owner decision 9.1 of 02.12.2026): a child (src/services/kid_mode.py) is invited only by players the child
  follows - friends and coaches the child chose - and invites only them (may_invite). Public events (open challenges,
  arenas, simuls) stay open to everyone, as rule 7 of CLAUDE.md requires; only blocks close them.

Data: the blocks and follows tables (src/models/social.py). Callers: direct_challenge.py, correspondence.py,
simuls.py, clubs.py, the rematch offer and accept and the game chat in src/api/websockets.py (task 39.9), the
round of a custom Swiss in arena.py (blocked_pairs, task 47.3c: kept apart while another pairing exists), and the last
filter of notifications.record, which applies them again to every notification by which one player reaches another (46.9).
"""

from __future__ import annotations

from collections.abc import Iterable

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from src.models.social import Block, Follow
from src.models.user import User


async def blocked_either_way(db: AsyncSession, a_id: int, b_id: int) -> bool:
    """Whether one of the two players blocked the other."""
    found = await db.scalar(select(Block.id).where(
        ((Block.blocker_id == a_id) & (Block.blocked_id == b_id)) | ((Block.blocker_id == b_id) & (Block.blocked_id == a_id))
    ).limit(1))
    return found is not None


async def blocked_among(db: AsyncSession, user_id: int, others: Iterable[int]) -> set[int]:
    """
    Which of others have a block with user_id in either direction - one query for a whole list (the matchmaker's
    candidates; cold audit, task 39.19: it used to ask once per candidate).
    """
    ids = set(others)
    if not ids:
        return set()
    rows = await db.execute(select(Block.blocker_id, Block.blocked_id).where(
        ((Block.blocker_id == user_id) & Block.blocked_id.in_(ids))
        | ((Block.blocked_id == user_id) & Block.blocker_id.in_(ids))))
    return {blocked if blocker == user_id else blocker for blocker, blocked in rows}


async def blocked_pairs(db: AsyncSession, user_ids: Iterable[int]) -> set[tuple[int, int]]:
    """
    Every pair of these players with a block between them, either direction, as (blocker, blocked) - one query for a
    whole Swiss field (task 47.3c: such players are not paired while another pairing exists).
    """
    ids = set(user_ids)
    if len(ids) < 2:
        return set()
    rows = await db.execute(select(Block.blocker_id, Block.blocked_id).where(
        Block.blocker_id.in_(ids), Block.blocked_id.in_(ids)))
    return {(blocker, blocked) for blocker, blocked in rows}


async def follows(db: AsyncSession, follower_id: int, followee_id: int) -> bool:
    """Whether follower follows followee."""
    found = await db.scalar(select(Follow.id).where(Follow.follower_id == follower_id, Follow.followee_id == followee_id))
    return found is not None


async def may_invite(db: AsyncSession, sender: User, target: User) -> bool:
    """Whether sender may send target a personal invitation: no block either way; a child only with someone it follows."""
    if await blocked_either_way(db, sender.id, target.id):
        return False
    if target.kid_mode and not await follows(db, target.id, sender.id):
        return False
    return not (sender.kid_mode and not await follows(db, sender.id, target.id))
