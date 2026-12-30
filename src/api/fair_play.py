# --- FILE: src/api/fair_play.py ---
"""
Fair play: engine hints are unavailable while the player has a game with a human in progress - rated or casual
(a human sits on the other side, and a hint against them is unfair in both cases).

The dependency `forbid_engine_help_during_game` is attached to all endpoints that give out a position evaluation or an
engine move: /analysis/position, /tablebase, /find-mate, /opening-explorer, /chess960-explorer, /advice, /hint,
/check-move; /bots/move, /bots/custom-move, /bots/draw-offer; /chess960/move, /bot-move and /archive/{id}/analysis;
/repertoires/{id}/opponent; import and review of one's own games (/imports/*). The check is on the server: hiding the
button in the interface is not enough, the endpoint can be called directly. Every one of them also notes a ladder or
tournament game with a bot in its session: src/api/ladder.note_ladder_analysis after this dependency, or the handler
itself for the bot's moves and the draw offer; tests/test_engine_marks.py finds every guarded route and fails on one
that notes nothing (task 39.157).

Where the data comes from (all in Redis): the player's game in progress - key user:{id}:current_game (written by
src/services/game_state.py); player addresses - sorted sets fairplay:ip_seen:{address}, member = a player id, score =
when that player last opened a game connection from this address (Unix seconds); a member counts for PLAYER_IP_TTL_S
after its own last connection (task 51.8: the former set fairplay:ip:{address} renewed every member's lifetime on any
connection, so a player who used a school network a week ago still counted there); anti-cheat signals - hashes
fairplay:engine_requesters:{game id}:{player id}, requests per other account (read by src/services/anticheat.py).
Ladder and tournament games with bots are noted separately - in their sessions (src/services/ladder.py).

What is checked:
* a request with the token of a player who has a game in progress - refusal (409);
* a request with a token about the current position of a correspondence game or a simul board the player is playing -
  refusal (409, engine_locked_correspondence; owner decision of 26.12.2026, task 48.37), unless that position is in the
  opening book (the start or a position of the openings table: task 39.193, owner decision of 27.12.2026). Every other
  position stays open:
  the positions a route works on are read from its body by src/services/engine_position_guard.py, the player's
  positions from correspondence_games (services/correspondence.active_positions) - one indexed read, only for a
  request with a token, and the body is replayed only when the player has such a game. A request without a token is
  not checked by position (a correspondence game has no address to tie a guest to; an accepted limit, see
  engine_position_guard.py);
* a request without a token from an address from which someone is currently playing - refusal: otherwise the ban
  could be bypassed by simply "not sending the token";
* a request with another account from the same address - allowed (different people can be on the same
  network), but counted against the player as an anti-cheat signal, per requesting account (task 39.58: a school class
  behind one address is many accounts with a few requests each, an accomplice is one account with many). By itself it
  does not penalise.

When Redis is unavailable the check fails closed (task 35.19, docs/STANDARD.md "no analysis for live games"), but
not blindly: for a request with a token the database answers instead - the table active_game_players holds a row
while the player is in a game with a human (task 35.6), so their own game still refuses and everyone else passes; only
the shared-address signal is skipped. A request without a token needs the address check, which lives in Redis only,
so it is refused with engine_check_unavailable (503), as is any request when the database fails too.
"""

import asyncio
import logging
import time

from fastapi import Depends, HTTPException, Request, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from src.api.deps import user_from_token
from src.api.rate_limit import client_ip
from src.core.errors import ApiError
from src.core.public_ids import numeric_id
from src.db import redis as redis_module
from src.db.session import end_reads, get_db
from src.models.active_game import ActiveGamePlayer
from src.services import correspondence
from src.services.engine_position_guard import LOCKED_CODE, locked_keys, positions_match, route_of

logger = logging.getLogger(__name__)

# How long a player counts at an address after their last game connection from it (each member's own clock, task 51.8).
PLAYER_IP_TTL_S = 12 * 60 * 60
# How long the counts of engine requests from the player's address are kept during their game: anti-cheat reads it right after
# the game, a day is a margin.
ENGINE_SIGNAL_TTL_S = 24 * 60 * 60



def _ip_players_key(ip: str) -> str:
    # A sorted set {player id: last seen}; the name changed with the type (task 51.8), so a set left by the former code
    # is never read as a sorted set (it expires by itself within PLAYER_IP_TTL_S).
    return f"fairplay:ip_seen:{ip}"


def _engine_signal_key(game_id: int, user_id: int) -> str:
    # A hash {requester id: requests}; the key name changed with its type (task 39.58), so an old counter left in Redis
    # is never read as a hash.
    return f"fairplay:engine_requesters:{int(game_id)}:{int(user_id)}"


def _forgotten_before(now: float) -> int:
    """The newest last-seen time that no longer counts at `now`: a member counts while now - seen < PLAYER_IP_TTL_S
    (scores are whole seconds)."""
    return int(now) - PLAYER_IP_TTL_S


async def _players_at(ip: str, now: float) -> set[int]:
    """
    The players seen at an address within PLAYER_IP_TTL_S before `now`, in one Redis round trip: the members past the
    window are pruned, then the rest read by score (so a member is never counted past its window, pruned or not).
    Redis errors propagate: the callers decide how to fail.
    """
    key = _ip_players_key(ip)
    forgotten = _forgotten_before(now)
    pipe = redis_module.redis_client.pipeline(transaction=False)
    pipe.zremrangebyscore(key, "-inf", forgotten)
    pipe.zrangebyscore(key, forgotten + 1, "+inf")
    _, members = await pipe.execute()
    return {user_id for member in members if (user_id := numeric_id(member)) is not None}


async def players_seen_at(ip: str | None, now: float | None = None) -> set[int]:
    """
    The players who opened a game connection from this address within PLAYER_IP_TTL_S (the ban evasion review of a new
    account, src/services/ban_evasion.py, task 49.8). now - the moment to judge at (default: the clock; tests pass it).
    A Redis failure - an empty set (logged): nothing is reviewed.
    """
    if not ip or ip == "unknown":
        return set()
    try:
        return await _players_at(ip, time.time() if now is None else now)
    except Exception as exc:
        logger.warning("Could not read the players seen at an address: %s", exc)
        return set()


async def remember_player_ip(user_id: int, ip: str | None, now: float | None = None) -> None:
    """
    Remembers the address from which the player opened a game connection (called by src/api/websockets.py on every
    connection): the player's last-seen time at it becomes `now` (default: the clock), members past their window are
    pruned and the key lives PLAYER_IP_TTL_S after the latest connection - one MULTI, so the key never stays without
    an expiry. Another player's connection no longer renews anyone else (task 51.8). A Redis failure is only written
    to the log: the connection is not broken because of it.
    """
    if not ip or ip == "unknown":
        return
    seen = int(time.time() if now is None else now)
    try:
        key = _ip_players_key(ip)
        async with redis_module.redis_client.pipeline(transaction=True) as pipe:
            pipe.zadd(key, {str(int(user_id)): seen})
            pipe.zremrangebyscore(key, "-inf", _forgotten_before(seen))
            pipe.expire(key, PLAYER_IP_TTL_S)
            await pipe.execute()
    except Exception as exc:
        logger.warning("Could not remember address of user %s: %s", user_id, exc)


async def active_rated_game_id(user_id: int) -> int | None:
    """
    The id of the player's game in progress with a human. Casual games count too: the rating in them does not
    change, but a human sits on the other side, and engine hints against them are equally unfair.
    The function name speaks of a rated game, but any game in progress with a human is returned
    (state_manager.get_active_game_id, Redis key user:{id}:current_game).
    """
    from src.services.game_state import state_manager

    return await state_manager.get_active_game_id(user_id)


async def engine_requesters_during_game(game_id: int, user_id: int) -> dict[int, int]:
    """
    Engine requests from the player's address during their game, per other account {requester id: requests} (an
    anti-cheat signal). Redis unavailable - {} and a warning: the signal is skipped, the game evaluation goes on.
    """
    try:
        raw = await redis_module.redis_client.hgetall(_engine_signal_key(game_id, user_id))
    except Exception as exc:
        logger.warning("Engine request signal unavailable for game %s: %s", game_id, exc)
        return {}
    return {int(requester): int(count) for requester, count in raw.items()}


async def _record_engine_signal(game_id: int, user_id: int, requester: int) -> None:
    """
    An anti-cheat signal: during the game of player user_id another account (requester) requested the engine from their
    address. Counted per requester, so requests of different accounts do not add up (task 39.58).
    The request is still served; the counts are read by the game analysis after the game ends.
    """
    key = _engine_signal_key(game_id, user_id)
    # One MULTI (task 45.20, F-14): the count and its lifetime are written together, so a failure between the two can
    # never leave the key without an expiry. Every time, not only for a new key.
    async with redis_module.redis_client.pipeline(transaction=True) as pipe:
        pipe.hincrby(key, str(int(requester)), 1)
        pipe.expire(key, ENGINE_SIGNAL_TTL_S)
        await pipe.execute()
    logger.info(
        "Fair play signal: engine requested by user %s from the address of user %s during game %s",
        requester, user_id, game_id,
    )


async def optional_user_id(request: Request, db: AsyncSession) -> int | None:
    """
    The player id if the request came with a valid token, otherwise None - for endpoints open to guests too.
    A revoked or expired token does not cause a refusal: the request is simply treated as a guest one.
    """
    scheme, _, token = request.headers.get("authorization", "").partition(" ")
    if scheme.lower() != "bearer" or not token:
        return None
    user = await user_from_token(db, token)
    return user.id if user else None


async def forbid_engine_help_during_game(request: Request, db: AsyncSession = Depends(get_db)) -> None:
    """
    The dependency itself: the check (_guard), then the request's read transaction ends - the engine work that follows
    needs no database, so the pool connection is free while Stockfish thinks (review 2, C-10).
    """
    try:
        await _guard(request, db)
    finally:
        await end_reads(db)


async def _guard(request: Request, db: AsyncSession) -> None:
    """
    FastAPI dependency: 409 if the engine request coincides in time with a game with a human - one's own
    (engine_locked_in_game) or, for a request without a token, someone's from the same address (engine_locked_guest_ip).
    A request of another account from the address of the player in a game is let through, but recorded as an anti-cheat signal.
    When Redis fails the check falls back to the database (_check_without_redis) and never simply lets the request through.
    The other players at the address are looked up in one batch (state_manager.active_games_of, task 51.8). Unlike the
    requester's own check (get_active_game_id), that batch does NOT recover a game whose Redis hash is missing (Redis
    restarted before the game was restored from the database): for that short window such a game does not lock its
    address and leaves no same-address signal. The requester's own live game is still found on that path.
    """
    from src.services.game_state import state_manager

    requester_id: int | None = None
    try:
        requester_id = await optional_user_id(request, db)
        if requester_id is not None:
            await _forbid_correspondence_position(request, db, requester_id)
        # The database part is done (the token, the correspondence games): the transaction ends before the Redis round
        # trips, so no pool connection is held while they run (task 51.8). The fallback below opens a new one only if
        # Redis fails.
        await end_reads(db)

        if requester_id is not None and await active_rated_game_id(requester_id) is not None:
            raise ApiError(status.HTTP_409_CONFLICT, "engine_locked_in_game")

        ip = client_ip(request)
        if ip == "unknown":
            return
        others = {player for player in await _players_at(ip, time.time()) if player != requester_id}
        # Every other player at the address in one batch (two pipelined round trips), not one lookup per member.
        playing = await state_manager.active_games_of(others)
        if not playing:
            return
        if requester_id is None:
            raise ApiError(status.HTTP_409_CONFLICT, "engine_locked_guest_ip")
        for player_id, (game_id, _opponent) in sorted(playing.items()):
            await _record_engine_signal(game_id, player_id, requester_id)
    except HTTPException:
        raise
    except Exception as exc:  # Redis (or the token check) failed: decide from the database instead
        logger.warning("Fair play check: Redis unavailable, falling back to the database: %r", exc)
        await _check_without_redis(db, requester_id)


async def _forbid_correspondence_position(request: Request, db: AsyncSession, requester_id: int) -> None:
    """
    409 engine_locked_correspondence when the request asks about the current position of a correspondence game or a
    simul board the requester is playing (task 48.37), unless that position is in the opening book (task 39.193).
    Only routes of POSITIONS_OF_ROUTE are checked; the player's
    positions are read then - most players have none, and the body is not even parsed; the body is parsed and replayed
    in a worker thread (CPU work, up to a few hundred moves). The body was already read by FastAPI for the route's
    model: request.body() returns its cached bytes. A database failure here refuses with engine_check_unavailable
    (fail closed, as the live check does) instead of falling into the Redis fallback with a wrong log line.
    """
    path = route_of(request.url.path)
    if path is None:
        return
    try:
        games = await correspondence.active_positions(db, requester_id)
    except Exception as exc:  # the games cannot be read: refuse rather than risk engine help (fail closed, as below)
        logger.warning("Fair play check: correspondence games of user %s unreadable, refusing: %r", requester_id, exc)
        raise ApiError(status.HTTP_503_SERVICE_UNAVAILABLE, "engine_check_unavailable") from exc
    if not games:
        return
    # The reads are done: free the pool connection before waiting for a worker thread, which the bot engine shares
    # (cold audit 27.12, task 39.201).
    await end_reads(db)
    matched: bool = await asyncio.to_thread(positions_match, path, await request.body(), games)
    if matched:
        raise ApiError(status.HTTP_409_CONFLICT, LOCKED_CODE)


async def correspondence_locked_keys(db: AsyncSession, requester_id: int) -> frozenset[str]:
    """
    The off-book positions of the requester's active correspondence games and simul boards (engine_position_guard
    .locked_keys), for the routes that take whole games and check the games themselves (task 39.194: the PGN and site
    imports, the review of an imported game). Empty for most players; a database failure refuses with
    engine_check_unavailable (fail closed, as _forbid_correspondence_position does). The read transaction ends right
    away (end_reads), so no pool connection is held while the route fetches from another site, parses a PGN in a
    thread or builds the book (the independent review of 39.194, the class 39.201 fixed); the session stays usable for
    the route's own save or read.
    """
    try:
        games = await correspondence.active_positions(db, requester_id)
    except Exception as exc:  # the games cannot be read: refuse rather than risk engine help
        logger.warning("Fair play check: correspondence games of user %s unreadable, refusing: %r", requester_id, exc)
        raise ApiError(status.HTTP_503_SERVICE_UNAVAILABLE, "engine_check_unavailable") from exc
    await end_reads(db)
    if not games:
        return frozenset()
    return await asyncio.to_thread(locked_keys, games)   # the first call builds the opening book: CPU work


async def _check_without_redis(db: AsyncSession, requester_id: int | None) -> None:
    """
    The fail-closed path: the requester's own live game from active_game_players refuses with engine_locked_in_game;
    a guest (no token, or the token could not be checked) and any database failure refuse with engine_check_unavailable.
    """
    if requester_id is None:
        raise ApiError(status.HTTP_503_SERVICE_UNAVAILABLE, "engine_check_unavailable")
    try:
        live_game = await db.scalar(
            select(ActiveGamePlayer.game_id).where(ActiveGamePlayer.user_id == requester_id)
        )
    except Exception as exc:  # neither store can answer: refuse rather than risk engine help in a live game
        logger.warning("Fair play check: database unavailable too, refusing user %s: %r", requester_id, exc)
        raise ApiError(status.HTTP_503_SERVICE_UNAVAILABLE, "engine_check_unavailable") from exc
    if live_game is not None:
        raise ApiError(status.HTTP_409_CONFLICT, "engine_locked_in_game")
