"""
Games against bots in progress, for spectators (owner's report of 11.12.2026: games other players play against bots
could not be seen anywhere).

Why a registry of its own: a bot game runs in the player's browser (frontend useBotGame.ts); the server sees only each
bot-move request (POST /bots/move, /bots/custom-move, src/api/bots.py) and the full game at its end (/bots/save-game).
So the position is taken from those requests: after every bot reply the player's row is rewritten with the position
after the reply and the reply itself, which is exactly what is on the player's board while they think.

Storage (Redis): ``live_bot_game:{user_id}`` - the JSON row, expiring after LIVE_TTL_S without a bot move; the sorted
set ``live_bot_games`` - user ids by the time of their last bot move, for the list (members older than LIVE_TTL_S are
pruned on every write and read, so the set is bounded by the players of the last LIVE_TTL_S). A saved game ends its row
at once (finish). Only signed-in players are listed: a guest has no name to show. A ladder or tournament game is never
listed (fair play: nobody follows a rated game live to advise the player). A bot reply still in flight when the game is
saved may write the row back; it then lives out its LIVE_TTL_S - bounded, so not ordered against finish on purpose.

Who sees what is the caller's rule (src/api/watch.py): a child's game only for the players the child follows
(kid_mode.hidden_kids), as for live games between people. No engine data is stored: only the position the player
already has on their board.
"""

from __future__ import annotations

import json
import logging
import time
from collections.abc import Callable
from typing import Any

import chess
from redis.exceptions import RedisError

from src.core.types import JsonObject
from src.services import ladder

logger = logging.getLogger(__name__)

# A bot game with no bot move for this long is no longer listed (the player left, resigned as a guest, closed the tab).
LIVE_TTL_S = 300
# At most this many games in the list, the most recently moved first.
MAX_LISTED = 50
ROW_KEY = "live_bot_game:{user_id}"
INDEX_KEY = "live_bot_games"


def row_for(user_id: int, bot_id: str, fen_before: str, uci: str, fen_after: str, now: float) -> JsonObject:
    """
    The row of a game after one bot reply (pure, no Redis): which bot, the player's colour (the bot moved for the side
    to move in ``fen_before``, so the player has the other one), the position after the reply, the reply for the
    last-move mark, the move number.
    """
    bot_color = "white" if chess.Board(fen_before).turn == chess.WHITE else "black"
    return {
        "user_id": int(user_id),
        "bot_id": bot_id,
        "player_color": "black" if bot_color == "white" else "white",
        "fen": fen_after,
        "last_move": uci,
        "move_number": chess.Board(fen_after).fullmove_number,
        "updated_at": now,
    }


class LiveBotGames:
    """The registry over the shared Redis client (read at call time, as the tests replace it) and a clock."""

    def __init__(self, clock: Callable[[], float] = time.time) -> None:
        self.clock = clock

    @property
    def redis(self) -> Any:
        from src.db.redis import redis_client
        return redis_client

    async def note_reply(self, user_id: int | None, bot_id: str, fen_before: str, uci: str, fen_after: str) -> None:
        """
        Records the position after a bot reply. A guest (no user_id) is not recorded, nor a ladder or tournament game
        (ladder.in_fair_session): a rated game against a bot must not be followed live by a friend who could advise
        (review of 11.12.2026). A Redis failure is logged and swallowed on purpose: the list for spectators must never
        cost the player their bot's move.
        """
        if user_id is None:
            return
        now = self.clock()
        row = row_for(user_id, bot_id, fen_before, uci, fen_after, now)
        try:
            if await ladder.in_fair_session(user_id):
                return
            async with self.redis.pipeline(transaction=True) as pipe:
                pipe.set(ROW_KEY.format(user_id=int(user_id)), json.dumps(row), ex=LIVE_TTL_S)
                pipe.zadd(INDEX_KEY, {str(int(user_id)): now})
                await pipe.execute()
            await self.redis.zremrangebyscore(INDEX_KEY, "-inf", now - LIVE_TTL_S)
        except RedisError as exc:
            logger.warning("Live bot game of user %s not recorded: %s", user_id, exc)

    async def finish(self, user_id: int) -> None:
        """The game was saved: it leaves the list at once. A Redis failure is logged; the row expires by itself."""
        try:
            async with self.redis.pipeline(transaction=True) as pipe:
                pipe.delete(ROW_KEY.format(user_id=int(user_id)))
                pipe.zrem(INDEX_KEY, str(int(user_id)))
                await pipe.execute()
        except RedisError as exc:
            logger.warning("Live bot game of user %s not removed: %s", user_id, exc)

    async def current(self) -> list[JsonObject]:
        """The games of the last LIVE_TTL_S, the most recently moved first, at most MAX_LISTED."""
        now = self.clock()
        await self.redis.zremrangebyscore(INDEX_KEY, "-inf", now - LIVE_TTL_S)
        user_ids = await self.redis.zrevrange(INDEX_KEY, 0, MAX_LISTED - 1)
        if not user_ids:
            return []
        raws = await self.redis.mget([ROW_KEY.format(user_id=int(uid)) for uid in user_ids])
        return [json.loads(raw) for raw in raws if raw]


live_bot_games = LiveBotGames()
