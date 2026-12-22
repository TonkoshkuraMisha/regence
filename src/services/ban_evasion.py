"""
Ban evasion goes to a moderator, not to a refusal (task 49.8; the owner's rule "forbid as little as possible"): a new
account registered from an address where, within the last hours, an account played that is now marked a cheater or
under a chat ban gets a review request (moderation.flag_for_review, context "banned_same_address:<id>"). Nothing is
refused - a school, a family or a cafe shares one address - a moderator looks and decides.

The addresses are the ones the fair-play rule already keeps for a while (src/api/fair_play.py, players_seen_at: the
sorted set fairplay:ip_seen:<address>, PLAYER_IP_TTL_S), so no new personal data is stored. Called after the account
is committed by src/api/signup.py review_new_account - the step every sign-up channel takes (the password registration
and the Google sign-up, task 39.119); a failure here is logged and never stops a registration.
"""

import logging
from datetime import UTC, datetime

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from src.models.user import User
from src.services import moderation

logger = logging.getLogger(__name__)

# The review context the moderator sees (the banned account's id follows the colon).
CONTEXT = "banned_same_address"


async def review_if_linked(db: AsyncSession, user: User, seen_at_address: set[int]) -> int | None:
    """
    A review request for the new account if one of the players seen at its address is a marked cheater or under a chat
    ban now; returns that player's id (None - nothing to review). Commits its own request.
    """
    others = seen_at_address - {user.id}
    if not others:
        return None
    try:
        banned = await db.scalar(select(User.id).where(
            User.id.in_(others),
            or_(User.is_cheater.is_(True), User.chat_banned_until > datetime.now(UTC)),
        ).order_by(User.id).limit(1))
        if banned is None:
            return None
        await moderation.flag_for_review(db, user, None, f"{CONTEXT}:{banned}")
        await db.commit()
        return int(banned)
    except Exception:
        logger.exception("Ban evasion check failed for new user %s", user.id)
        await db.rollback()
        # The rollback expires the new account, which the registration route returns: read it again here, awaited.
        await db.refresh(user)
        return None
