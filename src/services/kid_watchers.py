"""
Spectators of a child's live game who may no longer watch it (task 44.4; owner decision 9.1: a stranger learns nothing
about a child). Joining is checked in spectate_game (src/api/websockets.py, kid_mode.hidden_kids), but a spectator who
joined earlier keeps getting every move and chat line unless removed. Two moments make a watcher a stranger mid-game:
- the player turns kid mode on (src/api/account.py) - everyone watching their live game whom they do not follow goes;
- a child stops following someone (src/api/social.py, unfollow) - that player goes if they are watching.
A removed spectator gets the error spectate_unavailable (the answer to a finished game), so the client stops waiting for
moves and the refusal does not say why.

Data: the live game from game_state (user:{id}:current_game), the spectator set from connection_manager
(game:{id}:spectators), the follows table. The broadcast itself stays unchecked: it is the hot path of every move.
"""

from __future__ import annotations

import logging
from collections.abc import Iterable

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from src.core.errors import error_payload
from src.models.social import Follow
from src.models.user import User
from src.services.connection_manager import manager
from src.services.game_state import state_manager

logger = logging.getLogger(__name__)


async def drop_hidden_spectators(db: AsyncSession, kid: User, only: Iterable[int] | None = None) -> set[int]:
    """
    Remove from the child's live game the spectators the child does not follow (all of them, or only those in `only`)
    and tell each one the game is unavailable. Returns who was removed; nothing for an adult or without a live game.
    """
    if not kid.kid_mode:
        return set()
    game_id = await state_manager.get_active_game_id(kid.id)
    if game_id is None:
        return set()
    watching = await manager.get_spectator_ids(game_id) - {kid.id}
    if only is not None:
        watching &= {int(uid) for uid in only}
    if not watching:
        return set()
    followed = set((await db.scalars(select(Follow.followee_id).where(Follow.follower_id == kid.id,
                                                                     Follow.followee_id.in_(watching)))).all())
    doomed = watching - followed
    for uid in doomed:
        await manager.remove_spectator(game_id, uid)
        await manager.send_personal_message({"event": "error", **error_payload("spectate_unavailable"), "game_id": game_id},
                                            uid)
    if doomed:
        logger.info("Removed %d spectators from game %s of a child (kid mode, task 44.4)", len(doomed), game_id)
    return doomed
