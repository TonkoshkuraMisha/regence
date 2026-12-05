"""
Network delay measured by the server (task 35.9a, standard: "an honest clock"): the lag refunded for a move is capped by
the round trip the server itself measured, not only by the thinking time the client states.

How: while a player has a live game, every connection gets a "ping" event every PING_EVERY_S seconds carrying a one-time
nonce (src/api/websockets.py starts the loop); the client answers "pong" with the nonce at once
(frontend/src/services/gameSocket.ts). The send time waits in Redis under rtt:ping:{user}:{nonce} for PING_TTL_S, so
the answer is measured on whichever worker it lands. The sample is smoothed (RTT_WEIGHT of the new sample) and stored in
the game state as {color}_rtt_ms; src/services/game_state.lag_credit_ms then refunds at most that much per move. A side
not measured yet gets at most UNMEASURED_LAG_MS per move (task 39.19: a client that never answers "pong" used to get the
full quota on its word); a ping goes out to both players as a game starts (src/services/matchmaker._notify_match_found)
and, for a player who already has a game in progress, as the socket connects (src/api/websockets._rtt_pinger), so an
honest client is measured within a round trip. A
client that delays its "pong" can raise its own measurement, but never past the per-move and per-game quota (an
accepted residual risk).
"""

import secrets

from src.core.types import JsonObject
from src.db import redis as redis_module

# How often a player in a live game is pinged, how long a ping waits for its answer, and the share of a new sample
# in the smoothed value.
PING_EVERY_S = 5
PING_TTL_S = 30
RTT_WEIGHT = 0.3
# A round trip longer than this is not a network delay worth refunding (a sleeping tab, a lost packet): it is cut here.
MAX_RTT_MS = 2000


def _key(user_id: int, nonce: str) -> str:
    return f"rtt:ping:{user_id}:{nonce}"


def smoothed(previous: int | None, sample_ms: int) -> int:
    """The new smoothed round trip: the first sample as it is, then a weighted mix; never above MAX_RTT_MS."""
    sample = max(0, min(MAX_RTT_MS, int(sample_ms)))
    if previous is None:
        return sample
    return round((1 - RTT_WEIGHT) * previous + RTT_WEIGHT * sample)


def _now_ms() -> int:
    """
    The game state's injected clock (src/services/game_state.Clock), so a round trip is measured on the same time line as
    the game clocks it refunds, and a test that moves that clock moves this one too (task 39.32). Imported on use: the
    game state imports this module on use as well.
    """
    from src.services.game_state import state_manager

    return state_manager.clock.now_ms()


async def new_ping(user_id: int) -> JsonObject:
    """The ping event for the player's connection; its send time waits in Redis for the answer."""
    nonce = secrets.token_hex(6)
    await redis_module.redis_client.set(_key(user_id, nonce), str(_now_ms()), ex=PING_TTL_S)
    return {"event": "ping", "n": nonce}


async def answered(user_id: int, nonce: str) -> int | None:
    """The round trip of an answered ping in ms, or None for an unknown, expired or already answered nonce."""
    sent = await redis_module.redis_client.getdel(_key(user_id, nonce))
    if sent is None:
        return None
    return max(0, _now_ms() - int(sent))
