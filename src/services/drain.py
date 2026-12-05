# --- FILE: src/services/drain.py ---
"""
Deploy without losing games (task 35.10): the drain mode before a restart.

While the server drains, no new live game starts - the lobby, challenges, invitations, rematches and arena pairing
are refused with server_draining (matchmaker and arena call ensure_accepting_games), round tournaments wait with
their next round - and every connected player gets the server_draining event (the client shows a banner). Running
games go on; the deploy waits until active_games() is zero or the deadline passes (scripts/deploy/drain.py, steps
in DEPLOY.md). Stopping the drain sends server_drain_ended.

Where the data lives: the Redis key server:drain ({"since_ms", "deadline_ms"}) with a TTL of the drain length, so a
drain nobody stopped ends by itself (setting DRAIN_MAX_S); active games are the table active_game_players (35.6).
"""

import json
import time
from typing import TYPE_CHECKING

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from src.core.config import settings
from src.core.types import JsonObject
from src.db import redis as redis_module
from src.models.active_game import ActiveGamePlayer

if TYPE_CHECKING:  # only for the annotations: connection_manager is not imported at run time here
    from src.services.connection_manager import ConnectionManager

DRAIN_KEY = "server:drain"
DRAINING_EVENT = "server_draining"
DRAIN_ENDED_EVENT = "server_drain_ended"


def _now_ms() -> int:
    return int(time.time() * 1000)


def drain_length_s(requested_s: int | None) -> int:
    """The drain length: the requested seconds, at least one, never longer than DRAIN_MAX_S (the default)."""
    return max(1, min(requested_s or settings.DRAIN_MAX_S, settings.DRAIN_MAX_S))


async def status() -> JsonObject | None:
    """The current drain {"since_ms", "deadline_ms"}, or None when the server takes new games."""
    raw = await redis_module.redis_client.get(DRAIN_KEY)
    if not raw:
        return None
    try:
        data = json.loads(raw)
    except ValueError:
        return None
    return data if isinstance(data, dict) else None


async def is_draining() -> bool:
    return await status() is not None


async def ensure_accepting_games() -> None:
    """Refuses a new live game during a drain: MatchmakingError server_draining (a code for the client)."""
    from src.services.matchmaker import MatchmakingError
    if await is_draining():
        raise MatchmakingError("server_draining")


def draining_event(drain: JsonObject) -> JsonObject:
    """The event players get during a drain: when it ends at the latest."""
    return {"event": DRAINING_EVENT, "deadline_ms": int(drain["deadline_ms"])}


async def start(connection_manager: ConnectionManager, duration_s: int | None = None) -> JsonObject:
    """Starts (or extends) the drain for duration_s seconds (at most DRAIN_MAX_S) and tells every connected player."""
    length_s = drain_length_s(duration_s)
    now = _now_ms()
    drain = {"since_ms": now, "deadline_ms": now + length_s * 1000}
    await redis_module.redis_client.set(DRAIN_KEY, json.dumps(drain), ex=length_s)
    await connection_manager.broadcast_all(draining_event(drain))
    return drain


async def stop(connection_manager: ConnectionManager) -> None:
    """Ends the drain: new games start again; players are told so the banner goes away."""
    await redis_module.redis_client.delete(DRAIN_KEY)
    await connection_manager.broadcast_all({"event": DRAIN_ENDED_EVENT})


async def active_games(db: AsyncSession) -> int:
    """How many live games are still running (each holds two rows of active_game_players)."""
    return int((await db.execute(select(func.count(func.distinct(ActiveGamePlayer.game_id))))).scalar_one())
