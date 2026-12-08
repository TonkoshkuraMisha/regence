"""
The player status dot (task 44.1): online, playing or offline for a list of players, as one viewer may see them.

Facts come from Redis in a constant number of round trips for the whole list: connections from connection_manager
(presence:user:{id}, refreshed every PRESENCE_HEARTBEAT_S by the worker that holds the socket, stale after
PRESENCE_STALE_MS) and live games from game_state (user:{id}:current_game and the game's state hash). Who may see whom -
presence_rules.may_see, fed from users.show_presence, users.kid_mode and the follows table. Every place that tells a
player whether another one is online goes through here (the player cards of src/api/social.py too), so the kid rule and
the "hide my status" setting cannot be skipped on one channel.

On a Redis failure the players count as offline and not playing (logged where the read failed): the dot is a decoration
and must not break the page that shows it.
"""

from __future__ import annotations

import logging
from collections.abc import Sequence
from dataclasses import dataclass

from redis.exceptions import RedisError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from src.core.types import JsonObject
from src.models.social import Follow
from src.models.user import User
from src.services import kid_mode, presence_rules
from src.services.connection_manager import manager
from src.services.game_state import state_manager

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class Presence:
    """One player's status as the viewer may see it; game_id is the live game to watch while playing."""

    status: presence_rules.PresenceStatus
    game_id: int | None = None

    def as_json(self) -> JsonObject:
        return {"status": self.status, "game_id": self.game_id}


async def _kids_following(db: AsyncSession, viewer_id: int, kid_ids: Sequence[int]) -> set[int]:
    """Which of these children follow the viewer (and so may be seen by them)."""
    if not kid_ids:
        return set()
    rows = await db.scalars(select(Follow.follower_id).where(Follow.follower_id.in_(kid_ids),
                                                            Follow.followee_id == viewer_id))
    return set(rows.all())


async def _hidden_opponents(db: AsyncSession, viewer_id: int, opponent_ids: set[int]) -> set[int]:
    """The opponents the viewer may not see: children who do not follow the viewer (presence_rules, the game link)."""
    kids = await kid_mode.kid_ids(db, opponent_ids - {viewer_id})
    return kids - await _kids_following(db, viewer_id, sorted(kids))


async def visible_to(db: AsyncSession, viewer_id: int, users: Sequence[User]) -> dict[int, Presence | None]:
    """
    {player id: their status, or None when the viewer may not see it} - for every given player. Redis is read only
    for the visible ones, so a hidden player's presence is never even looked up. A playing player's game id is left out
    when the opponent is a child the viewer may not see.
    """
    kids = [user.id for user in users if user.kid_mode and user.id != viewer_id]
    followed_by_kid = await _kids_following(db, viewer_id, kids)
    visible = [user.id for user in users
               if presence_rules.may_see(is_self=user.id == viewer_id, shows_presence=user.show_presence,
                                         is_kid=user.kid_mode, kid_follows_viewer=user.id in followed_by_kid)]
    online = await manager.online_among(visible)
    try:
        games = await state_manager.active_games_of(visible)
    except RedisError as exc:
        logger.warning("Live games of %d players unreadable, shown as not playing: %s", len(visible), exc)
        games = {}
    hidden = await _hidden_opponents(db, viewer_id, {opponent for _, opponent in games.values()})
    result: dict[int, Presence | None] = {user.id: None for user in users}
    for uid in visible:
        status = presence_rules.status_of(online=uid in online, playing=uid in games)
        game = games.get(uid)
        result[uid] = Presence(status, game[0] if game and game[1] not in hidden else None)
    return result


async def is_visible_online(db: AsyncSession, viewer_id: int, user: User) -> bool:
    """The yes/no "online" of the older player cards (social search, follows, relation): False when hidden."""
    presence = (await visible_to(db, viewer_id, [user]))[user.id]
    return presence is not None and presence.status != "offline"
