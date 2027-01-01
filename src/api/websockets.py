# --- FILE: src/api/websockets.py ---
"""
The WebSocket of games and the lobby (/ws/matchmaking): all player actions during a game and delivery of events to their tabs.

Login - by a one-time ticket (src/api/deps.get_current_user_ws). On connection the player receives a snapshot of their
game in progress, if there is one (_active_game_snapshot).

Each client message is {"action": name, "v": version, ...}. Before its handler runs it is checked against the action's
schema (src/api/ws_protocol.py, task 35.9): an unknown action gets unknown_action, a malformed one invalid_message -
both counted as rejected. The handler (registered in ACTION_HANDLERS) receives only the schema's fields:

* lobby - join_queue, leave_queue, accept_challenge, create_invite, accept_invite;
* spectators and chat - spectate_game, leave_spectate, chat_message, chat_history;
* game - make_move, abort_game, resign, offer_draw, accept_draw, decline_draw, berserk, claim_abandoned (the
  opponent left: a win or a draw after game_state.claim_after_ms, task 41.4);
* rematch - offer_rematch, accept_rematch, decline_rematch.

General rules: an action on a game is accepted only from its participant and only in a suitable status
(_participant_game), otherwise it is silently ignored; a player's resent move (the same command_id) gets move_ack; a
kept game action (ws_protocol.KEPT_ACTIONS) with a command_id gets action_ack after it is handled, whatever the outcome
(task 39.195);
a refusal with an explanation goes as an error code
(src/core/errors.py). Every refusal of an action that names a game carries that game_id (task 51.3): an error goes to
every tab of the player, and a tab with another game, a bot or someone else's game on its board tells "mine" by the id.
The database session is opened for one action and released before sending to the network (ActionContext.release_db) - otherwise
a slow client would hold a pool connection. Message frequency is limited by group (WS_RATE_LIMITS: moves, chat,
offers, lobby, probe, other), size - WS_MAX_MESSAGE_CHARS; for a stream of rejected messages (WS_MAX_STRIKES per
WS_STRIKE_WINDOW_S seconds) the connection is closed with code 1013.

Game state and clocks - src/services/game_state.py, game start - src/services/matchmaker.py, broadcast across
several processes and tabs - src/services/connection_manager.py.
"""

import asyncio
import json
import logging
import time
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any

import chess
from fastapi import APIRouter, Depends, WebSocket, WebSocketDisconnect
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from starlette.websockets import WebSocketState

from src.api.deps import check_ws_origin, get_current_user_ws
from src.api.fair_play import remember_player_ip
from src.api.rate_limit import try_consume
from src.api.ws_protocol import KEPT_ACTIONS, MAX_CODE_CHARS, PROTOCOL_VERSION, ProtocolError, parse_action
from src.api.ws_protocol import MAX_FIELD_NAME_CHARS as MAX_ECHOED_ACTION_CHARS
from src.core import feature_flags
from src.core import observability as obs
from src.core.config import settings
from src.core.errors import DomainError, error_payload
from src.core.logging_setup import (
    bind_log_context,
    end_log_context,
    new_request_id,
    start_log_context,
    unbind_log_context,
)
from src.core.types import JsonObject
from src.db.session import db_busy, get_session_factory
from src.models.game_outcome import GameResult, Termination
from src.models.user import User
from src.services import contact_rules, drain, game_chat_log, kid_mode, lag_probe, moderation, notifications, player_marks
from src.services.connection_manager import ConnectionManager, manager
from src.services.game_engine import game_variant, start_fen_of
from src.services.game_state import (
    abandon_claim,
    berserk_fields,
    flag_is_down,
    is_hourglass,
    is_rated_state,
    live_clock_ms,
    opponent_gone_fields,
    pending_draw_offer,
    state_manager,
)
from src.services.matchmaker import MatchmakingError, chess960_start, matchmaker
from src.services.odds import HOURGLASS, odds_fen, odds_times
from src.services.rating import classify_time_control, is_provisional, rated_game

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/ws", tags=["WebSockets"])


def _compute_live_clocks(state: JsonObject) -> tuple[int, int]:
    """
    The clocks of both sides at the current moment (ms): the game state stores the remainder at the moment of the last move,
    so for the side that is thinking the time elapsed since last_move_at is subtracted (in an "hourglass" game it is also
    added to the waiting side - game_state.live_clock_ms). The lag quota is not taken into account here.
    """
    now_ms = state_manager.clock.now_ms()  # the injected clock (ADR-002), like every other clock read
    return max(0, live_clock_ms(state, "white", now_ms)), max(0, live_clock_ms(state, "black", now_ms))


async def _active_game_snapshot(db: AsyncSession, user: User) -> JsonObject | None:
    """
    If the player reconnected during a game in progress, we restore their board and clocks: a match_found event with
    the full game state from Redis (key user:{id}:current_game -> the game state). Only builds the event - the caller
    sends it after the database session is closed, so a slow client never holds a pool connection.
    """
    game_id_str = await state_manager.redis.get(f"user:{user.id}:current_game")
    if not game_id_str:
        return None

    game_id = int(game_id_str)
    state = await state_manager.get_game_state(game_id)
    if not state or state.get("status") != "in_progress":
        return None

    white_id = int(state["white_id"])
    black_id = int(state["black_id"])
    white_user = await db.get(User, white_id)
    black_user = await db.get(User, black_id)
    white_time, black_time = _compute_live_clocks(state)
    category = classify_time_control(int(state.get("base_time_ms", 180000)), int(state.get("increment_ms", 0)))

    payload = {
        "event": "match_found",
        "game_id": game_id,
        "color": "white" if user.id == white_id else "black",
        "opponent_id": black_id if user.id == white_id else white_id,
        "white_username": white_user.username if white_user else "",
        "white_rating": white_user.rating_for(category) if white_user else 1200,
        "black_username": black_user.username if black_user else "",
        "black_rating": black_user.rating_for(category) if black_user else 1200,
        **await player_marks.pair(db, white_user, black_user, category),
        "is_rated": is_rated_state(state),
        "base_time_ms": int(state.get("base_time_ms", 180000)),
        "increment_ms": int(state.get("increment_ms", 0)),
        "white_time_ms": white_time,
        "black_time_ms": black_time,
        "fen": state.get("board_fen"),
        "pgn": state.get("pgn", ""),
        "variant": game_variant(state.get("board_fen"), state.get("pgn", "")),
        "state_version": int(state.get("state_version", 0)),
        # A draw offer made before the reconnection would otherwise vanish from the screen.
        "draw_offer_from": pending_draw_offer(state),
        "hourglass": is_hourglass(state),
        **berserk_fields(state),
        # The opponent dropped out before this reconnect: the claim panel comes back (task 41.4).
        **opponent_gone_fields(state, "white" if user.id == white_id else "black", state_manager.clock.now_ms()),
    }
    return payload


async def create_rematch_game(db: AsyncSession, prev_state: JsonObject,
                              connection_manager: ConnectionManager | None = None) -> JsonObject:
    """
    Creates a rematch game with swapped colours (white_id <-> black_id), with the same time control
    and of the same type (rated / casual). A rematch of a Fischer game is also a 960 game with the same setup (colours
    are swapped - that is how the rematch is fair; the default decision 20.11); the setup is taken from the FEN header in the
    game's PGN.
    A rematch of an "hourglass" game is also an "hourglass": the handicap is shared and does not depend on colours.
    A rematch of a game with odds by one player (material, time, tempo) gives the same odds to the same player, who now
    plays the other colour (task 43.13, P2-07: it started from the standard position with equal clocks).
    The checks of player availability and the game start are in matchmaker.start_pvp_game.
    """
    odds = None
    base_ms = int(prev_state.get("base_time_ms", 180000))
    if game_variant(prev_state.get("board_fen"), prev_state.get("pgn", "")) == "chess960":
        start = start_fen_of(prev_state.get("pgn")) or chess960_start()
        odds = {"start_fen": start, "white_time_ms": base_ms, "black_time_ms": base_ms, "kind": "chess960"}
    elif is_hourglass(prev_state):
        odds = {"white_time_ms": base_ms, "black_time_ms": base_ms, "kind": HOURGLASS, "hourglass": True}
    elif prev_state.get("odds_kind") and prev_state.get("odds_giver") in ("white", "black"):
        kind = str(prev_state["odds_kind"])
        # The same player gives the odds; the colours swap, so they now play the other colour.
        giver = chess.BLACK if prev_state["odds_giver"] == "white" else chess.WHITE
        white_ms, black_ms = odds_times(kind, giver, base_ms)
        odds = {"start_fen": odds_fen(kind, giver), "white_time_ms": white_ms, "black_time_ms": black_ms, "kind": kind,
                "hourglass": False, "giver": "white" if giver == chess.WHITE else "black"}
    return await matchmaker.start_pvp_game(
        white_id=int(prev_state["black_id"]),
        black_id=int(prev_state["white_id"]),
        base_time_ms=int(prev_state.get("base_time_ms", 180000)),
        increment_ms=int(prev_state.get("increment_ms", 0)),
        connection_manager=connection_manager,
        db=db,
        is_rated=is_rated_state(prev_state),
        odds=odds,
    )


async def _fresh_current_user(db: AsyncSession, user: User) -> User:
    """
    The user object from authentication is loaded at connection time and does not see changes in the
    rating after games played - we re-read it in the session of the current action.
    """
    return await db.get(User, user.id, populate_existing=True) or user


async def broadcast_to_game_participants_and_spectators(
        game_id: int,
        white_id: int,
        black_id: int,
        payload: JsonObject,
) -> None:
    """
    Sends an event to both players at once, then to all spectators watching the game. At once (audit 39.81): one after
    the other, a stuck tab of the player who moved held the opponent's move_made while the opponent's clock ran.
    """
    await asyncio.gather(manager.send_personal_message(payload, white_id),
                         manager.send_personal_message(payload, black_id))
    await manager.broadcast_to_spectators(game_id, payload)


# ---------------------------------------------------------------------------------------
# WebSocket action handlers. Each client action ("action") is a separate function
# registered in ACTION_HANDLERS; the common checks (the game id, its status, the player's
# participation) are collected in _participant_game.
# ---------------------------------------------------------------------------------------


class _Ignore(Exception):
    """The action is silently ignored: invalid input, someone else's game or a game of an unsuitable status."""


@dataclass
class ActionContext:
    """
    The context of one WebSocket action: the player and a short database session. send and error first release the session,
    then
    send the response.
    """
    user: User
    db: AsyncSession
    # The socket the action came on - for the actions about the connection itself ("board").
    websocket: WebSocket | None = None
    # The game the action names (its game_id, checked by the schema), None for a lobby action: every refusal carries it
    # (task 51.3), since the error reaches all tabs of the player and only the id tells a tab whether it concerns its board.
    game_id: int | None = None
    # The command id of a move (make_move) or a kept game action (ws_protocol.KEPT_ACTIONS), echoed in every refusal of it
    # (tasks 39.67, 39.195): the client keeps it until answered and sends it again on a new socket, and only the id tells
    # which of its waiting commands was refused.
    command_id: str | None = None

    def _game_ref(self) -> JsonObject:
        """{"game_id": id} for a refusal of an action on a game, {} for a lobby one; the command_id with it, if any."""
        ref: JsonObject = {} if self.game_id is None else {"game_id": self.game_id}
        if self.command_id is not None:
            ref["command_id"] = self.command_id
        return ref

    async def send(self, payload: JsonObject, *, keep: bool = True) -> None:
        """
        A response to the player themselves (to all their tabs); the database connection is released before sending.
        keep=False - a refusal: the transaction is rolled back instead of committed (release_db).
        """
        user_id = self.user.id   # read first: a rollback expires the rows loaded in the session
        await self.release_db(keep=keep)
        await manager.send_personal_message(payload, user_id)

    async def broadcast(self, game: GameRef, payload: JsonObject) -> None:
        """An event to both players and the spectators of the game; the database connection is released first."""
        await self.release_db()
        await game.broadcast(payload)

    async def release_db(self, keep: bool = True) -> None:
        """
        Ends the session transaction and returns the connection to the pool before network I/O. keep=False (a refusal:
        error, reject_move, internal_error) rolls it back instead - whatever a handler changed before it refused is not
        kept (task 42.17).

        Any read opens a transaction that holds the pool connection until the end of the action -
        including while the response goes to a slow client. Writes in services (finish_game,
        abort_game, ...) commit on their own, so only the read transaction is closed here;
        expire_on_commit=False keeps already loaded objects accessible. If the session
        is needed again, it opens a new transaction by itself.
        """
        if self.db.in_transaction():
            if not keep:
                try:
                    await self.db.rollback()
                except SQLAlchemyError as exc:
                    # A dead connection: the refusal is still sent; the session is closed when the action ends.
                    logger.error("Action transaction could not be rolled back: %r", exc)
                return
            try:
                await self.db.commit()
            except SQLAlchemyError as exc:
                # The transaction had already failed (a refused write, a lost connection): it is undone, so the error
                # or the move can still be sent and the connection lives on (review 03.12.2026, N-01). Writes that
                # matter commit in their services; this commit only closes reads and small records like notifications.
                logger.error("Action transaction could not be committed, rolled back: %r", exc)
                await self.db.rollback()

    async def error(self, code: str, **params: Any) -> None:
        """
        An action refusal: a code from the registry src/core/errors.py and parameters - the text is assembled by the
        client. It rolls the transaction back (task 42.17), which expires every row loaded in ctx.db: a handler returns
        right after a refusal and never reads those rows again.
        """
        await self.send({"event": "error", **error_payload(code, **params), **self._game_ref()}, keep=False)

    async def reject_move(self, game_id: int, res: JsonObject) -> None:
        """
        A refusal of a move (illegal_move, not_your_turn, version_mismatch, game_inactive) of game game_id together with
        the current position: the client returns it to the board of that game only, and only if the version is not
        older than its own (task 51.3). No text is shown to the player. A refusal without a position (game_inactive,
        a move by an outsider) carries none - a null state_version used to be read by the client as version 0.
        """
        position = {key: res[key] for key in ("fen", "pgn", "state_version") if res.get(key) is not None}
        await self.send({
            "event": "error", **self._game_ref(), "game_id": game_id, "reason": res["reason"], "message": res["reason"],
            **position,
        }, keep=False)


@dataclass
class GameRef:
    """
    The game the action is performed on: id, state and players; broadcast sends an event to both players and
    spectators.
    """
    game_id: int
    state: JsonObject
    white_id: int
    black_id: int

    def opponent_of(self, user_id: int) -> int:
        return self.black_id if user_id == self.white_id else self.white_id

    async def broadcast(self, payload: JsonObject) -> None:
        await broadcast_to_game_participants_and_spectators(self.game_id, self.white_id, self.black_id, payload)


async def _load_game(ctx: ActionContext, data: JsonObject) -> GameRef:
    """
    The game from data["game_id"] by the state in Redis (a lost state is restored from the database - a finished game
    only for its own players, so naming old ids does not fill Redis, owner's review of 11.12.2026); an unknown game -
    the action is ignored. The player's participation is not checked here - see _participant_game.
    """
    gid = data["game_id"]  # checked by the action's schema (src/api/ws_protocol.py)
    state = await state_manager.get_game_state(gid, viewer_id=ctx.user.id)
    if not state:
        raise _Ignore
    return GameRef(gid, state, int(state["white_id"]), int(state["black_id"]))


async def _participant_game(ctx: ActionContext, data: JsonObject, *, in_progress: bool | None) -> GameRef:
    """
    The game from data["game_id"] in which the current user is a player.
    in_progress=True - only one in progress, False - only a finished one, None - any.
    """
    game = await _load_game(ctx, data)
    is_active = game.state.get("status") == "in_progress"
    if in_progress is not None and is_active != in_progress:
        raise _Ignore
    if ctx.user.id not in (game.white_id, game.black_id):
        raise _Ignore
    return game


ActionHandler = Callable[[ActionContext, JsonObject], Awaitable[None]]
ACTION_HANDLERS: dict[str, ActionHandler] = {}


def action(name: str) -> Callable[[ActionHandler], ActionHandler]:
    """Decorator: registers the function as the handler of action name in ACTION_HANDLERS."""
    def register(handler: ActionHandler) -> ActionHandler:
        ACTION_HANDLERS[name] = handler
        return handler
    return register


# --- Lobby and invitations ---------------------------------------------------------------

@action("join_queue")
async def _join_queue(ctx: ActionContext, data: JsonObject) -> None:
    """
    A lobby challenge: the time control (3+0 by default), the opponent rating bounds and the game type. The player's rating
    is taken fresh from the database, in the category of this control. If a suitable challenge was already waiting, the game
    starts at once
    (match_found is sent to both by matchmaker); otherwise the player gets queue_joined.
    """
    fresh_user = await _fresh_current_user(ctx.db, ctx.user)
    base_time_ms, increment_ms = data["base_time_ms"], data["increment_ms"]
    category = classify_time_control(base_time_ms, increment_ms)
    matched_game_id = await matchmaker.join_queue(
        fresh_user.id, fresh_user.username, fresh_user.rating_for(category),
        base_time_ms,
        increment_ms,
        min_rating=data.get("min_rating"),
        max_rating=data.get("max_rating"),
        db=ctx.db,
        # A flagged player's challenge is published as casual (task 39.83): the opponent sees it in the lobby.
        rated=rated_game(data["rated"], fresh_user),
        provisional=is_provisional(fresh_user, category),
    )
    if matched_game_id is None:
        await ctx.send({"event": "queue_joined"})


@action("board")
async def _board(ctx: ActionContext, data: JsonObject) -> None:
    """
    The tab shows a board where a game is played, or left it (task 45.13): leaving the last board of the player is what
    tells the opponent "left" and takes the lobby challenge down - not closing the last tab of the site.
    """
    if ctx.websocket is None:
        raise _Ignore
    await ctx.release_db()
    await manager.set_board(ctx.websocket, ctx.user.id, bool(data["on"]))


@action("leave_queue")
async def _leave_queue(ctx: ActionContext, data: JsonObject) -> None:
    """Withdraw one's own challenge from the lobby."""
    await matchmaker.withdraw(ctx.user.id)
    await ctx.send({"event": "queue_left"})


@action("pong")
async def _pong(ctx: ActionContext, data: JsonObject) -> None:
    """The answer to the server's ping (task 35.9a): the measured round trip is folded into the player's live game."""
    sample = await lag_probe.answered(ctx.user.id, data["n"])
    if sample is None:
        return
    game_id = await state_manager.get_active_game_id(ctx.user.id)
    if game_id is not None:
        await state_manager.record_rtt(game_id, ctx.user.id, sample)


async def _rtt_pinger(user_id: int, websocket: WebSocket) -> None:
    """
    While the connection lives: every lag_probe.PING_EVERY_S, a player in a live game is pinged on this connection only
    (task 35.9a) - each tab measures its own round trip, and N tabs send N pings, not N x N. The first ping goes out at
    once (task 39.19): until a side is measured its lag refund is only UNMEASURED_LAG_MS. A failed round is logged and
    the loop goes on. Cancelled when the connection closes.
    """
    while True:
        try:
            if await state_manager.get_active_game_id(user_id) is not None:
                await manager.send_to_socket(websocket, await lag_probe.new_ping(user_id))
        except Exception as exc:  # a Redis hiccup must not end the connection
            logger.warning("RTT ping for user %s failed: %s", user_id, exc)
        await asyncio.sleep(lag_probe.PING_EVERY_S)


@action("accept_challenge")
async def _accept_challenge(ctx: ActionContext, data: JsonObject) -> None:
    """Accept a challenge from the lobby - by its ticket (task 39.214a) or by the challenger's id (clients loaded before);
    the game is created and both are notified by matchmaker."""
    if data.get("ticket") is not None:
        await matchmaker.accept_ticket(data["ticket"], ctx.user.id, manager, state_manager, db=ctx.db)
    else:
        await matchmaker.accept_by_id(data["target_user_id"], ctx.user.id, manager, state_manager, db=ctx.db)


@action("create_invite")
async def _create_invite(ctx: ActionContext, data: JsonObject) -> None:
    """
    A private invitation by link: the control (3+2 by default), colour, game type, handicap (odds_kind, who gives it)
    and variant (standard or Fischer chess). The invitation code is returned by the invite_created event; the
    invitation itself is stored by matchmaker in Redis.
    """
    fresh_user = await _fresh_current_user(ctx.db, ctx.user)
    base_time_ms, increment_ms = data["base_time_ms"], data["increment_ms"]
    invite_data = await matchmaker.create_private_invite(
        user_id=fresh_user.id,
        username=fresh_user.username,
        rating=fresh_user.rating_for(classify_time_control(base_time_ms, increment_ms)),
        base_time_ms=base_time_ms,
        increment_ms=increment_ms,
        color_pref=data["color_pref"],
        rated=rated_game(data["rated"], fresh_user),
        odds_kind=data["odds_kind"],
        odds_giver=data["odds_giver"] or "creator",
        variant=data["variant"] or "standard",
    )
    await ctx.send({"event": "invite_created", **invite_data})


@action("accept_invite")
async def _accept_invite(ctx: ActionContext, data: JsonObject) -> None:
    """Accept a private invitation by code: the game is started by matchmaker.start_game_from_invite."""
    code = data["code"].strip()
    if not code:
        raise _Ignore
    await matchmaker.start_game_from_invite(code, ctx.user.id, manager, db=ctx.db)


# --- Spectators and chat ----------------------------------------------------------------------

@action("spectate_game")
async def _spectate_game(ctx: ActionContext, data: JsonObject) -> None:
    """
    Become a spectator of a game in progress: the player is added to the spectator list and gets spectate_started with the
    current position and clocks; afterwards moves, chat and the game result come to them. A finished game, or a child's
    game the child has not let this player see (kid_mode.hidden_kids, task 44.4) - the same refusal.
    """
    game = await _load_game(ctx, data)
    if game.state.get("status") != "in_progress":
        await ctx.error("spectate_unavailable")
        return
    if ctx.user.id in (game.white_id, game.black_id):
        # A player gets every event of their own game already; as a spectator too they would get each twice (N-08).
        raise _Ignore
    if await kid_mode.hidden_kids(ctx.db, ctx.user.id, (game.white_id, game.black_id)):
        # A child's game is watched only by the players the child follows (task 44.4); the answer is the one of a finished
        # game, so the refusal does not tell a stranger that a child plays here.
        await ctx.error("spectate_unavailable")
        return
    if await contact_rules.blocked_among(ctx.db, ctx.user.id, (game.white_id, game.black_id)):
        # A block between the viewer and a player (task 45.16, A-8): no watching - the same answer, so it is not told.
        await ctx.error("spectate_unavailable")
        return
    await ctx.release_db()      # the check read the database; the Redis round trips below must not hold the connection

    if not await manager.add_spectator(game.game_id, ctx.user.id):
        await ctx.error("spectators_full")      # MAX_SPECTATORS_PER_GAME (task 39.40)
        return
    # The child and block rules once more, now that the viewer is on the list (task 45.20, A-7; audit 39.84 for blocks):
    # kid mode turned on, or a block made, between the check above and the join had its watchers swept (kid_watchers)
    # before this one was there. Read after the join, either the sweep saw this spectator or this read sees the change -
    # no window is left.
    if (await kid_mode.hidden_kids(ctx.db, ctx.user.id, (game.white_id, game.black_id))
            or await contact_rules.blocked_among(ctx.db, ctx.user.id, (game.white_id, game.black_id))):
        await manager.remove_spectator(game.game_id, ctx.user.id)
        await ctx.error("spectate_unavailable")
        return
    white_user = await ctx.db.get(User, game.white_id)
    black_user = await ctx.db.get(User, game.black_id)
    white_time, black_time = _compute_live_clocks(game.state)
    category = classify_time_control(
        int(game.state.get("base_time_ms", 180000)), int(game.state.get("increment_ms", 0)),
    )

    await ctx.send({
        "event": "spectate_started",
        "game_id": game.game_id,
        "white_username": white_user.username if white_user else "",
        "white_rating": white_user.rating_for(category) if white_user else 1200,
        "black_username": black_user.username if black_user else "",
        "black_rating": black_user.rating_for(category) if black_user else 1200,
        **await player_marks.pair(ctx.db, white_user, black_user, category),
        "is_rated": is_rated_state(game.state),
        "base_time_ms": int(game.state.get("base_time_ms", 180000)),
        "increment_ms": int(game.state.get("increment_ms", 0)),
        "white_time_ms": white_time,
        "black_time_ms": black_time,
        "fen": game.state.get("board_fen"),
        "pgn": game.state.get("pgn", ""),
        "state_version": int(game.state.get("state_version", 0)),
        "hourglass": is_hourglass(game.state),
        # The board a spectator needs: a Fischer game is drawn on a 960 board; an arena game links to its arena (N-08,
        # arena_id among berserk_fields).
        "variant": game_variant(game.state.get("board_fen"), game.state.get("pgn", "")),
        **berserk_fields(game.state),
    })


@action("leave_spectate")
async def _leave_spectate(ctx: ActionContext, data: JsonObject) -> None:
    """Stop watching the game game_id; without an id - all games the player is watching."""
    if "game_id" in data:
        await manager.remove_spectator(data["game_id"], ctx.user.id)
    else:
        await manager.remove_user_from_all_spectating(ctx.user.id)
    await ctx.send({"event": "spectate_left"})


# Quick chat phrases are forwarded as a code, not as text: each participant sees the phrase in their own language
# (the texts are in the client catalogues). An unknown code is ignored, like an empty message.
CHAT_PRESETS = frozenset({"good_luck", "thanks", "nice_move", "time_trouble"})


@action("chat_message")
async def _chat_message(ctx: ActionContext, data: JsonObject) -> None:
    """
    A message to the game chat: own text (truncated to 140 characters) or a quick phrase code (preset). Only the players
    of the game can write; both players and spectators receive the message - free text skips spectators in kid mode. The
    chat is not stored in the database, the insult filter (src/services/civility.py) is not applied to it - a message
    can be reported to a moderator, and free text is kept for two days in Redis (game_chat_log) so the report is
    checked against what the player really wrote (task 39.14). A player whose chat was disabled by a moderator gets the
    refusal writing_banned with the ban's end (moderation.ensure_may_write). In a game where either player is in kid
    mode only quick phrases pass; free text gets chat_kid_mode (src/services/kid_mode.py). Between players where either
    blocked the other nothing passes: chat_closed (task 39.9). The chat is open while the game runs and for
    game_chat_log.POST_GAME_CHAT_MS after its end; later: chat_game_over (task 39.216).
    """
    preset = data.get("preset")
    raw_text = data["text"].strip()
    if preset is not None:
        if preset not in CHAT_PRESETS:
            raise _Ignore
        raw_text = ""
    elif not raw_text:
        raise _Ignore
    ban_until = moderation.ban_until(await _fresh_current_user(ctx.db, ctx.user))
    if ban_until is not None:
        # A moderator disabled chat for the player (task 17.4): the one refusal of every channel, with its end (46.9).
        await ctx.error("writing_banned", until=ban_until)
        return
    game = await _load_game(ctx, data)
    if ctx.user.id not in (game.white_id, game.black_id):
        # Only players can write to the game chat: spectators (and anyone who knows the game id)
        # must not spam or suggest moves.
        await ctx.error("chat_forbidden")
        return
    if not game_chat_log.chat_open(game.state, state_manager.clock.now_ms()):
        # Only a running or just finished game (task 39.216): old games must not bring their chat copies back.
        await ctx.error("chat_game_over")
        return
    if await contact_rules.blocked_either_way(ctx.db, game.white_id, game.black_id):
        # A block closes everything between the two (task 39.9), quick phrases too; the code does not say who blocked.
        await ctx.error("chat_closed")
        return
    if preset is None:
        players = [await ctx.db.get(User, player_id) for player_id in (game.white_id, game.black_id)]
        refusal = kid_mode.free_chat_refusal(players)
        if refusal is not None:
            await ctx.error(refusal)
            return

    message = {
        "event": "chat_message",
        "game_id": game.game_id,
        "sender_id": ctx.user.id,
        "sender": ctx.user.username,
        "text": raw_text[:140],
        **({"preset": preset} if preset is not None else {}),
        "timestamp": state_manager.clock.now_ms(),
    }
    if preset is not None:
        await ctx.broadcast(game, message)
        # Kept for the players' history after a reload (task 44.8): a quick phrase is a code, never text.
        await game_chat_log.remember(game.game_id, ctx.user.id, "", sender=ctx.user.username,
                                     timestamp=message["timestamp"], preset=preset)
        return
    # Free text never reaches a kid (kid_mode.py): the players were checked above, a spectator in kid mode is skipped.
    spectators = await manager.get_spectator_ids(game.game_id)
    kids = await kid_mode.kid_ids(ctx.db, spectators)
    await ctx.release_db()
    # The server's copy for checking reports (task 39.14) and for the players' history after a reload (task 44.8): the
    # text exactly as relayed.
    await game_chat_log.remember(game.game_id, ctx.user.id, message["text"], sender=ctx.user.username,
                                 timestamp=message["timestamp"])
    # Each receiver once: a player who also sits in the spectator list (an older subscription) gets one copy. The
    # spectators get it through the game's fan-out (task 39.40), so a chat line never overtakes an earlier move.
    for user_id in (game.white_id, game.black_id):
        await manager.send_personal_message(message, user_id)
    await manager.broadcast_to_spectators(game.game_id, message, spectators - kids - {game.white_id, game.black_id})


@action("chat_history")
async def _chat_history(ctx: ActionContext, data: JsonObject) -> None:
    """
    The game's chat so far, for a player who opened the game again - a reload, a lost connection, another tab (task
    44.8, owner report of 08.12.2026: the dialogue lived only in the page's memory and a reload in the middle of a game
    wiped it). Only the game's two players get it (the same rule as writing: chat_forbidden); a spectator sees the chat
    from the moment they joined, as before. The source is the server's short-lived copy (game_chat_log). The live rules
    hold for the history too: once either player is in kid mode, only quick phrases come back (free text written before
    kid mode was turned on stays out - independent review of #715). After a block nothing new is written (chat_closed);
    what both already saw live stays readable to them.
    """
    game = await _load_game(ctx, data)
    if ctx.user.id not in (game.white_id, game.black_id):
        await ctx.error("chat_forbidden")
        return
    players = [await ctx.db.get(User, player_id) for player_id in (game.white_id, game.black_id)]
    phrases_only = kid_mode.free_chat_refusal(players) is not None
    await ctx.release_db()
    messages = await game_chat_log.history(game.game_id)
    if phrases_only:
        messages = [message for message in messages if message.get("preset")]
    await ctx.send({"event": "chat_history", "game_id": game.game_id, "messages": messages})


# --- Ending a game: abort, resignation, draw --------------------------------------------

async def _is_arena_game(ctx: ActionContext, game_id: int) -> bool:
    """Whether the game belongs to an arena (its own rules: no abort, no rematch)."""
    from src.services import arena as arena_service
    return await arena_service.is_arena_game(ctx.db, game_id)


@action("abort_game")
async def _abort_game(ctx: ActionContext, data: JsonObject) -> None:
    """
    Aborting a game without a rating change - while fewer than two plies have been made (state_manager.abort_game), otherwise
    the refusal abort_too_late. An arena game cannot be aborted.
    """
    game = await _participant_game(ctx, data, in_progress=True)
    # An arena game is not aborted at will (33.1): otherwise an inconvenient opponent could be "skipped";
    # a no-show is counted by the first-move timeout.
    if await _is_arena_game(ctx, game.game_id):
        await ctx.error("arena_no_abort")
        return
    abort_res = await state_manager.abort_game(ctx.db, game.game_id)
    if abort_res.get("status") == "error":
        await ctx.error(abort_res.get("code", "game_not_in_progress"))
        return

    await ctx.broadcast(game, {
        "event": "game_over",
        "game_id": game.game_id,
        "reason": "aborted",
        "result": "*",
        "white_delta": 0,
        "black_delta": 0,
        "white_new_rating": abort_res["white_new_rating"],
        "black_new_rating": abort_res["black_new_rating"],
    })


@action("berserk")
async def _berserk(ctx: ActionContext, data: JsonObject) -> None:
    """"Berserk" in an arena game (33.3): half the time without increment for an extra point - before one's own first move."""
    game = await _participant_game(ctx, data, in_progress=True)
    from src.services import arena as arena_service
    try:
        res = await arena_service.berserk(ctx.db, game.game_id, ctx.user.id)
    except DomainError as exc:
        await ctx.error(exc.code)
        return
    if res is None:
        return
    await ctx.release_db()
    white_time, black_time = _compute_live_clocks(res["state"])
    await ctx.broadcast(game, {
        "event": "berserk",
        "game_id": game.game_id,
        "color": res["color"],
        "white_time_ms": white_time,
        "black_time_ms": black_time,
        **berserk_fields(res["state"]),
    })


def _flag_still_up(now_ms: int) -> Callable[[JsonObject], bool]:
    """The claim guard of a resignation or an agreed draw: the side to move still has time (game_state.flag_is_down)."""
    return lambda fresh: not flag_is_down(fresh, now_ms)


@action("resign")
async def _resign(ctx: ActionContext, data: JsonObject) -> None:
    """
    Resignation: a win for the opponent. Only one claimant can end the game (claim_game_end) - if mate, a flag or a draw
    ended it at the same moment, the resignation changes nothing; a flag already down that the timeout loop has not
    ticked on yet wins too (audit 39.84) - the game is left to it. The result and rating are written by finish_game.
    """
    game = await _participant_game(ctx, data, in_progress=True)
    game_result = GameResult.BLACK_WINS if ctx.user.id == game.white_id else GameResult.WHITE_WINS
    if not await state_manager.claim_game_end(game.game_id, game_result, Termination.RESIGNATION,
                                              guard=_flag_still_up(state_manager.clock.now_ms())):
        return  # ended by another handler (mate, flag, draw) - it broadcast the result - or the flag is down

    rating_updates, followup = await state_manager.finish_game_deferred(
        ctx.db, game.game_id, game_result, termination=Termination.RESIGNATION)
    try:
        await ctx.broadcast(game, {
            "event": "game_over",
            "game_id": game.game_id,
            "reason": Termination.RESIGNATION,
            "winner_id": game.opponent_of(ctx.user.id),
            "result": game_result,
            **rating_updates,
        })
    finally:
        # Anti-cheat, next Swiss round, analysis: after the players saw the result (task 39.11) - and even if a send
        # failed, since the result is recorded and nothing else would run them.
        await followup()


@action("claim_abandoned")
async def _claim_abandoned(ctx: ActionContext, data: JsonObject) -> None:
    """
    The opponent left mid-game (task 41.4): after claim_after_ms the remaining player claims a win or a draw at once
    instead of waiting for the automatic ending. The rule (game_state.abandon_claim) is rechecked on the fresh state
    inside claim_game_end, so an opponent who reconnects or moves at the same moment keeps the game going; a claim
    before the time - refusal claim_too_early. game_over goes out before the follow-up work (task 39.23).
    """
    game = await _participant_game(ctx, data, in_progress=True)
    color = "white" if ctx.user.id == game.white_id else "black"
    claim = data["claim"]
    now_ms = state_manager.clock.now_ms()
    outcome = abandon_claim(game.state, color, claim, now_ms)
    if outcome is None:
        await ctx.error("claim_too_early")
        return
    game_result, termination = outcome

    def _still_gone(fresh: JsonObject) -> bool:
        return abandon_claim(fresh, color, claim, state_manager.clock.now_ms()) == outcome

    if not await state_manager.claim_game_end(game.game_id, game_result, termination, guard=_still_gone):
        await ctx.error("claim_too_early")
        return
    rating_updates, followup = await state_manager.finish_game_deferred(
        ctx.db, game.game_id, game_result, termination=termination)
    try:
        await ctx.broadcast(game, {
            "event": "game_over",
            "game_id": game.game_id,
            "reason": termination,
            "winner_id": None if game_result == GameResult.DRAW else ctx.user.id,
            "result": game_result,
            **rating_updates,
        })
    finally:
        # As for a resignation (task 39.11, task 39.23): the anti-cheat and the next Swiss round run after the players
        # saw the result, and even if a send failed.
        await followup()


# A draw can be offered once both players have moved (the half-moves of the game, its state_version): the board's button
# is disabled before that, and the server says the same (task 46.6, K-5 - it used to accept an offer at move 0, so a
# client of its own could offer a draw in a game that may still be aborted).
DRAW_OFFER_MIN_PLIES = 2


@action("offer_draw")
async def _offer_draw(ctx: ActionContext, data: JsonObject) -> None:
    """Offer a draw: the offer is written to the game state (the draw_offer field) and goes to the opponent."""
    game = await _participant_game(ctx, data, in_progress=True)
    if int(game.state.get("state_version", 0)) < DRAW_OFFER_MIN_PLIES:
        await ctx.error("draw_offer_before_moves")
        return
    # One offer per position: a repeat (or one after a refusal) - only after the next move.
    # Otherwise draw offers turn into a way of harassing the opponent in time trouble.
    version = str(game.state.get("state_version", 0))
    offered_key = f"draw_offered_at_{ctx.user.id}"
    if str(game.state.get(offered_key, "")) == version:
        await ctx.error("draw_offer_too_soon")
        return
    # Atomically and only while the game is in progress: an ordinary hset after the end would recreate
    # a stub of the state in Redis without players.
    if await state_manager.update_if_in_progress(
            game.game_id, {"draw_offer": str(ctx.user.id), offered_key: version},
    ) is None:
        raise _Ignore
    await manager.send_personal_message(
        {"event": "draw_offered", "game_id": game.game_id, "player_id": ctx.user.id},
        game.opponent_of(ctx.user.id),
    )


@action("accept_draw")
async def _accept_draw(ctx: ActionContext, data: JsonObject) -> None:
    """
    Accept a draw offered by the opponent. The presence of the offer is re-checked atomically when the game ends
    (the guard in claim_game_end): if by that moment there is no offer any more (a reply move and a refusal remove it),
    the game continues; so it does when the flag of the side to move is already down (audit 39.84) - it ends on time.
    """
    game = await _participant_game(ctx, data, in_progress=True)
    draw_offer = str(game.state.get("draw_offer") or "")
    if not (draw_offer.isascii() and draw_offer.isdigit()) or int(draw_offer) == ctx.user.id:
        await ctx.error("no_draw_offer")
        return

    flag_up = _flag_still_up(state_manager.clock.now_ms())

    def _draw_offer_still_valid(fresh: JsonObject, acceptor_id: int = ctx.user.id) -> bool:
        offer = str(fresh.get("draw_offer") or "")
        return offer.isascii() and offer.isdigit() and int(offer) != acceptor_id and flag_up(fresh)

    game_result = GameResult.DRAW
    if not await state_manager.claim_game_end(
            game.game_id, game_result, Termination.DRAW_AGREEMENT, guard=_draw_offer_still_valid):
        return

    rating_updates, followup = await state_manager.finish_game_deferred(
        ctx.db, game.game_id, game_result, termination=Termination.DRAW_AGREEMENT)
    try:
        await ctx.broadcast(game, {
            "event": "game_over",
            "game_id": game.game_id,
            "reason": Termination.DRAW_AGREEMENT,
            "result": game_result,
            **rating_updates,
        })
    finally:
        await followup()  # after game_over, even if a send failed (task 39.11)


@action("decline_draw")
async def _decline_draw(ctx: ActionContext, data: JsonObject) -> None:
    """Decline the opponent's draw: the offer is erased from the game state, the opponent gets draw_declined."""
    game = await _participant_game(ctx, data, in_progress=True)
    if pending_draw_offer(game.state) in (None, ctx.user.id):
        raise _Ignore  # nothing to decline: there is no offer or it is one's own
    if await state_manager.update_if_in_progress(game.game_id, {"draw_offer": ""}) is None:
        raise _Ignore
    await manager.send_personal_message(
        {"event": "draw_declined", "game_id": game.game_id, "player_id": ctx.user.id},
        game.opponent_of(ctx.user.id),
    )


# --- Rematch -----------------------------------------------------------------------------

async def _invite_refusal(ctx: ActionContext, other_id: int) -> str | None:
    """The contact rules between the player and the other side of the game (blocks and kid mode, contact_rules)."""
    me = await _fresh_current_user(ctx.db, ctx.user)
    other = await ctx.db.get(User, other_id)
    return "challenge_closed" if other is None else await contact_rules.invite_refusal(ctx.db, me, other)


@action("offer_rematch")
async def _offer_rematch(ctx: ActionContext, data: JsonObject) -> None:
    """
    Offer a rematch after a finished game: a mark in its state, an event and a notification to the opponent. A rematch
    is a personal invitation, so the contact rules apply (src/services/contact_rules.py, task 39.9): after a block
    either way, or to or from a child who does not follow the other player, the refusal is challenge_closed (or
    contact_you_blocked to the player who blocked) and the opponent gets nothing. An arena game has no rematch
    (arena_no_rematch, task 48.23): it would be a game outside the tournament; the player goes back to the arena.
    """
    game = await _participant_game(ctx, data, in_progress=False)
    if await _is_arena_game(ctx, game.game_id):
        await ctx.error("arena_no_rematch")
        return
    refusal = await _invite_refusal(ctx, game.opponent_of(ctx.user.id))
    if refusal is not None:
        await ctx.error(refusal)
        return
    if not await state_manager.set_rematch_offer(game.game_id, str(ctx.user.id)):
        raise _Ignore  # the finished game's state has expired: there is nothing to offer a rematch on
    opponent = game.opponent_of(ctx.user.id)
    # The notification centre (17.1): the opponent may have left the game page - the rematch will remain in the bell.
    notification = await notifications.record(ctx.db, opponent, "rematch",
                                              {"from": ctx.user.username, "game_id": game.game_id},
                                              actor_id=ctx.user.id)
    await ctx.release_db()
    await manager.send_personal_message(
        {"event": "rematch_offered", "game_id": game.game_id, "player_id": ctx.user.id}, opponent,
    )
    await notifications.deliver(opponent, notification)


@action("accept_rematch")
async def _accept_rematch(ctx: ActionContext, data: JsonObject) -> None:
    """
    Accept the opponent's rematch: a new game with swapped colours, the same control and type (create_rematch_game).
    Never for an arena game (arena_no_rematch), even with an offer left by an old client.
    """
    game = await _participant_game(ctx, data, in_progress=False)
    if await _is_arena_game(ctx, game.game_id):
        await ctx.error("arena_no_rematch")
        return
    # Taken atomically: of two accepts (a double click, two tabs) or an accept racing a decline only one goes on.
    offerer = await state_manager.take_rematch_offer(game.game_id, ctx.user.id)
    if offerer is None:
        await ctx.error("no_rematch_offer")
        return
    # A block made after the offer closes it too (task 39.9): no game between blocked players.
    refusal = await _invite_refusal(ctx, offerer)
    if refusal is not None:
        await ctx.error(refusal)
        return

    # Both players are notified inside start_pvp_game. If someone has already started another game,
    # MatchmakingError is raised, and the rematch offer is put back - it remains valid.
    try:
        await create_rematch_game(ctx.db, game.state, connection_manager=manager)
    except MatchmakingError:
        await state_manager.set_rematch_offer(game.game_id, str(offerer))
        raise


@action("decline_rematch")
async def _decline_rematch(ctx: ActionContext, data: JsonObject) -> None:
    """
    Decline the opponent's rematch offer (or withdraw one's own) on a finished game: the offer is taken atomically
    (take_rematch_offer, as accept does), so only an existing offer is answered and only once - a double click or two
    tabs tell the opponent once. No offer or a game in progress - silently nothing. Across a block either way between
    the two (task 51.3: a blocked ex-opponent used to make the other board sound with declines at will) nothing reaches
    the other side, and the opponent's offer is left alone; one's own offer is still withdrawn (review of #863: whoever
    offered and then blocked could not take the stale mark back). Rate-limited with the offers (_ACTION_GROUPS).
    """
    game = await _participant_game(ctx, data, in_progress=False)
    opponent = game.opponent_of(ctx.user.id)
    blocked = await contact_rules.blocked_either_way(ctx.db, ctx.user.id, opponent)
    await ctx.release_db()      # the block check read the database; the Redis transactions below must not hold it
    # take_rematch_offer takes an offer made by anyone but the id it is given, and only the game's two players ever
    # offer: given the opponent's id it takes one's own offer (a withdrawal), given one's own - the opponent's (a decline).
    withdrawn = await state_manager.take_rematch_offer(game.game_id, opponent) is not None
    if not withdrawn and (blocked or await state_manager.take_rematch_offer(game.game_id, ctx.user.id) is None):
        raise _Ignore
    if blocked:
        raise _Ignore           # one's own offer is gone; the other side is told nothing across a block
    await manager.send_personal_message(
        {"event": "rematch_declined", "game_id": game.game_id, "player_id": ctx.user.id}, opponent,
    )


# --- Move ----------------------------------------------------------------------------------

def _move_payload(ctx: ActionContext, gid: int, command_id: str, res: JsonObject, move_data: JsonObject,
                  game_over: bool) -> JsonObject:
    """The move_made event for players and spectators: the move, the new position and the game record, clocks, the state
    version."""
    return {
        "event": "move_made",
        "game_id": gid,
        "player_id": ctx.user.id,
        "command_id": command_id,
        "state_version": res.get("state_version", 0),
        "move": move_data["uci"],
        "san": move_data["san"],
        "fen": move_data["new_fen"],
        "pgn": move_data["new_pgn"],
        "white_time_ms": res["white_time_ms"],
        "black_time_ms": res["black_time_ms"],
        "game_over": game_over,
    }


async def _sync_move_to_db(ctx: ActionContext, gid: int, res: JsonObject) -> None:
    """
    The copy of the state in the games table after an applied move, written after the move is broadcast. A failure is
    only logged: the move is durable in Redis and the timeout-loop leader catches the copy up (games:db_sync_pending).
    """
    try:
        await state_manager.sync_authoritative_state_to_db(ctx.db, gid, res)
    except Exception:
        logger.exception("Could not sync game %s to the database after a move; queued for catch-up", gid)
        try:
            await ctx.db.rollback()
        except Exception:
            logger.debug("Rollback after failed sync of game %s also failed", gid)
        # The move is durable in Redis; the leader copies it to the database (task 35.1, sync_pending_games).
        try:
            await state_manager.mark_db_sync_pending(gid)
        except Exception:
            logger.exception("Could not queue game %s for the database catch-up", gid)


async def _move_ack(game_id: int, command_id: str, viewer_id: int) -> JsonObject | None:
    """
    The move_ack event for a resent move: the command id and the current position of the game - only for one of its
    players (audit 39.82, review of #999): when the Redis hash is gone but the command set is not, the repeat check
    cannot see the players, so the position restored from the database is checked here. None - not a player.
    """
    state = await state_manager.get_game_state(game_id, viewer_id=viewer_id) or {}
    if viewer_id not in (int(state.get("white_id", 0)), int(state.get("black_id", 0))):
        return None
    return {
        "event": "move_ack", "game_id": game_id, "command_id": command_id,
        "fen": state.get("board_fen"), "pgn": state.get("pgn", ""),
        "state_version": int(state.get("state_version", 0)),
    }


@action("make_move")
async def _make_move(ctx: ActionContext, data: JsonObject) -> None:
    """
    A move in a game. The turn order, the state version, legality and clocks are checked and applied atomically by
    state_manager.process_atomic_move (Redis); a repeat of the same command_id is applied once. A refusal returns
    the current position to the player. The applied move is broadcast to both players and spectators (move_made); if it ended
    the game (mate, stalemate, a draw by the rules) or a fallen flag was found on a move attempt - the result is written by
    finish_game and
    broadcast as game_over.
    """
    move_str = data["move"]
    gid = data["game_id"]
    # A protocol-1 client may omit the command id: then a resend cannot be recognised, the move is unique.
    command_id = data.get("command_id") or uuid.uuid4().hex
    # Thinking time by the client's clock - for the lag quota (33.3); without it no time is returned.
    client_elapsed_ms = data.get("time_taken_ms")

    res = await state_manager.process_atomic_move(
        game_id=gid,
        user_id=ctx.user.id,
        command_id=command_id,
        move_str=move_str,
        expected_version=data.get("state_version"),
        client_elapsed_ms=int(client_elapsed_ms) if client_elapsed_ms is not None else None,
        expected_ply=data.get("ply"),
        # For the move's telemetry row, written in the move's own transaction (task 39.19).
        client_facts={key: data[key] for key in ("time_taken_ms", "window_blurred", "is_premove") if key in data},
    )
    if res["status"] == "ignored":
        # The same command came again (a resend after a reconnect): it was applied once; the sender gets an
        # acknowledgement with the current position instead of silence, so it never waits for an answer.
        ack = await _move_ack(gid, command_id, ctx.user.id)
        if ack is None:
            await ctx.reject_move(gid, {"reason": "not_your_turn"})
        else:
            await ctx.send(ack)
        return
    if res["status"] == "error":
        await ctx.reject_move(gid, res)
        return

    game = GameRef(gid, {}, res["white_id"], res["black_id"])
    move_data: JsonObject = res.get("move_data") or {}

    if res["status"] == "success":
        # The move and its telemetry row are durable in Redis already (ADR-001, task 39.19): the opponent's clock is
        # running, so they get the move before the database copy is written.
        await ctx.broadcast(game, _move_payload(ctx, gid, command_id, res, move_data, game_over=False))
        await _sync_move_to_db(ctx, gid, res)
        return

    if move_data:
        await _sync_move_to_db(ctx, gid, res)

    # game_over: mate/stalemate/a draw by the rules - or a flag detected on a move attempt.
    game_result, termination = res["result"], res["termination"]
    try:
        rating_updates, followup = await state_manager.finish_game_deferred(
            ctx.db, gid, game_result, termination=termination,
            final_pgn=move_data["new_pgn"] if move_data else None,
        )
    except Exception:
        # The result will be added by the reconciliation (reconcile_unfinished_games), which will also broadcast game_over, but
        # the last move has already been made - the opponent must see it now, not a "stuck" board.
        if move_data:
            await ctx.broadcast(game, _move_payload(ctx, gid, command_id, res, move_data, game_over=False))
        raise
    try:
        if move_data:
            await ctx.broadcast(game, {
                **_move_payload(ctx, gid, command_id, res, move_data, game_over=True),
                "result": game_result,
                **rating_updates,
            })
        await ctx.broadcast(game, {
            "event": "game_over",
            "game_id": gid,
            "reason": termination,
            "result": game_result,
            "white_time_ms": res["white_time_ms"],
            "black_time_ms": res["black_time_ms"],
            **rating_updates,
        })
    finally:
        # The last move and game_over are out: now the anti-cheat, the next Swiss round and the analysis (task 39.11);
        # also after a failed send - the result is recorded and nothing else would run them.
        await followup()


# ---------------------------------------------------------------------------------------


async def _dispatch_action(
        session_factory: async_sessionmaker[AsyncSession],
        user: User,
        action_name: str,
        handler: ActionHandler,
        data: JsonObject,
        websocket: WebSocket | None = None,
) -> None:
    """
    Performs one action in its own short DB session (websocket - the socket it came on, for ActionContext).

    The session is closed right after the action and the connection returns to the pool. One session for
    the whole WebSocket connection would keep a transaction open while the player is connected: with a couple of
    dozen players in the lobby the pool would run out and all DB requests would time out.
    """
    start = time.perf_counter()
    outcome = obs.OUTCOME_OK
    # Log context: the game the action refers to (game_id in the message) - all lines of the action carry it.
    game_id = data.get("game_id")
    named_game = game_id if type(game_id) is int else None     # the schema made it an int; a bool is never an id
    bind_log_context(game_id=named_game, action=action_name)
    async with session_factory() as db:
        ctx = ActionContext(user=user, db=db, websocket=websocket, game_id=named_game,
                            command_id=_echoed_command_id(action_name, data))
        try:
            await handler(ctx, data)
        except _Ignore:
            outcome = obs.OUTCOME_IGNORED
        except MatchmakingError as mm_err:
            outcome = obs.OUTCOME_REJECTED
            await ctx.error(mm_err.code, **mm_err.params)
        except Exception as exc:
            if db_busy(exc):
                # A session limit's refusal (task 43.6): the player is told to retry, the connection lives on.
                outcome = obs.OUTCOME_REJECTED
                logger.warning("WS action '%s' refused by a database limit: %r", action_name, exc)
                await ctx.error("db_busy")
            else:
                outcome = obs.OUTCOME_ERROR
                logger.exception("Error processing WS action '%s' for user %s", action_name, user.id)
                await ctx.error("internal_error")
    if action_name in KEPT_ACTIONS and ctx.command_id is not None:
        # The answer the client waits for (task 39.195): after the action's own frames (game_over, a refusal), so the
        # client sees the outcome first; sent for an ignored action too, which has no reply of its own. Outside the
        # session (nothing to commit), and send_personal_message never raises.
        await manager.send_personal_message(
            {"event": "action_ack", "game_id": named_game, "command_id": ctx.command_id}, user.id)
    # action_name is a key from ACTION_HANDLERS, i.e. a finite set of label values.
    obs.WS_ACTIONS.labels(action_name, outcome).inc()
    elapsed = time.perf_counter() - start
    obs.WS_ACTION_SECONDS.labels(action_name).observe(elapsed)
    # Each player action leaves a trace: it shows what happened to the game before a failure (a move, a refusal, an error).
    logger.log(logging.WARNING if outcome == obs.OUTCOME_ERROR else logging.INFO, "ws_action",
               extra={"outcome": outcome, "duration_ms": round(elapsed * 1000, 1)})
    unbind_log_context("game_id", "action")


# --- Message rate limiting ------------------------------------------------------
#
# Limits are counted per user (all their tabs and workers together) in Redis, by groups of
# actions: (messages, window in seconds). Moves are limited generously - bullet with premoves must not
# run into the limit - while chat and offers are strict, so that they cannot be used for spam.

WS_MAX_MESSAGE_CHARS = 4096
WS_RATE_LIMITS: dict[str, tuple[int, int]] = {
    "moves": (60, 10),
    "chat": (5, 10),
    "offers": (6, 60),
    "lobby": (20, 10),
    # Answers to the lag probe (one per PING_EVERY_S on every connection, up to WS_MAX_SOCKETS_PER_USER): their own
    # bucket, so many tabs never use up "other" and a resignation or a draw acceptance is not refused (task 39.19).
    "probe": (2 * 10 // lag_probe.PING_EVERY_S * settings.WS_MAX_SOCKETS_PER_USER + 4, 10),
    "other": (30, 10),
}
_ACTION_GROUPS = {
    "make_move": "moves",
    "chat_message": "chat",
    # A rematch decline sounds on the opponent's side like the offers it answers (task 51.3).
    "offer_draw": "offers", "offer_rematch": "offers", "claim_abandoned": "offers", "decline_rematch": "offers",
    "pong": "probe",
    "join_queue": "lobby", "leave_queue": "lobby", "accept_challenge": "lobby", "board": "lobby",
    "create_invite": "lobby", "accept_invite": "lobby",
}
# A connection that keeps sending messages over the limit is closed: an honest client
# does not accumulate that many rejected messages within WS_STRIKE_WINDOW_S.
WS_MAX_STRIKES = 30
WS_STRIKE_WINDOW_S = 10.0
# The constant is not used here: code 1008 closes a connection on session revocation
# (connection_manager.WS_CLOSE_SESSION_REVOKED) and on a wrong ticket (src/api/deps.py).
WS_CLOSE_POLICY_VIOLATION = 1008
# Flood is closed with code 1013 (try again later), not 1008: the client understands 1008 as
# "session revoked" and logs the player out although their token is fine.
WS_CLOSE_FLOOD = 1013


class _StrikeCounter:
    """The counter of rejected messages of one connection over the last WS_STRIKE_WINDOW_S seconds (in process memory)."""

    def __init__(self) -> None:
        self._times: list[float] = []

    def add(self) -> int:
        now = time.monotonic()
        self._times = [t for t in self._times if now - t < WS_STRIKE_WINDOW_S]
        self._times.append(now)
        return len(self._times)


async def _within_rate_limit(user_id: int, action_name: str) -> bool:
    """Whether the action fits the limit of its group (the counter in Redis: ratelimit:ws:<group>:user:<id>:<window>)."""
    group = _ACTION_GROUPS.get(action_name, "other")
    limit, window_s = WS_RATE_LIMITS[group]
    return await try_consume(f"ws:{group}", f"user:{user_id}", limit, window_s)


def _echoed_command_id(action_name: str, data: JsonObject) -> str | None:
    """
    The command id a refusal of this message echoes (task 39.67): a move's own, so the client forgets exactly the move
    refused, and a kept game action's (task 39.195). data may be a raw message (_reject), so only a plain string within
    MAX_CODE_CHARS is echoed.
    """
    command_id = data.get("command_id")
    if action_name != "make_move" and action_name not in KEPT_ACTIONS:
        return None
    if type(command_id) is not str or not 0 < len(command_id) <= MAX_CODE_CHARS:
        return None
    return command_id


async def _reject(user: User, action_name: str, data: JsonObject, code: str, **params: Any) -> None:
    """
    A refusal of a whole message before its handler (rate_limited, unknown_action, invalid_message); for a move -
    together with the current position so that the client returns it to the board. data is the raw message, so its
    game id is used only if it is a plain integer, and the position goes only to a player of that game (task 43.13,
    P2-04: a malformed move naming any game id used to echo that game's moves to anyone). A plain positive game id is
    echoed as game_id (task 51.3): the refusal reaches every tab of the player and names the game it concerns.
    """
    payload: dict[str, Any] = {
        "event": "error", "action": action_name[:MAX_ECHOED_ACTION_CHARS], **error_payload(code, **params),
    }
    raw_game_id = data.get("game_id")
    game_id = raw_game_id if type(raw_game_id) is int and raw_game_id > 0 else None
    if game_id is not None:
        payload["game_id"] = game_id
    command_id = _echoed_command_id(action_name, data)
    if command_id is not None:
        payload["command_id"] = command_id
    if action_name == "make_move" and game_id is not None:
        # The client has already shown the move on the board - we return the current position to it. Redis only: a
        # refusal (even rate_limited) must not restore any named game from the database (owner's review of 11.12.2026).
        # The price: right after a Redis loss a refused move carries no position; the client then returns its board to
        # the last position the server gave it (serverRefusal.ts, task 39.185), and the reconnect snapshot or the next
        # accepted action restores the game.
        state = await state_manager.get_game_state(game_id, recover=False)
        if state and str(user.id) in (str(state.get("white_id")), str(state.get("black_id"))):
            payload.update(
                fen=state.get("board_fen"), pgn=state.get("pgn", ""),
                state_version=int(state.get("state_version", 0)),
            )
    await manager.send_personal_message(payload, user.id)


async def _handle_message(
        session_factory: async_sessionmaker[AsyncSession], user: User, raw: str, websocket: WebSocket | None = None,
) -> bool:
    """Parses and executes one message. False - the message was rejected (counted towards flood)."""
    if len(raw) > WS_MAX_MESSAGE_CHARS:
        await manager.send_personal_message(
            {"event": "error", **error_payload("message_too_large")}, user.id,
        )
        return False
    try:
        data = json.loads(raw)
    except ValueError:
        return False  # garbage: we send no reply, but count it
    if not isinstance(data, dict):
        return False

    try:
        parsed = parse_action(data, allow_legacy=feature_flags.enabled("ws_protocol_v1_clients"))
    except ProtocolError as refused:
        # A malformed move comes back with the current position: the client has already shown it on the board.
        await _reject(user, str(data.get("action") or ""), data, refused.code, **refused.params)
        return False
    action_name = parsed.name
    handler = ACTION_HANDLERS[action_name]

    if not await _within_rate_limit(user.id, action_name):
        obs.WS_ACTIONS.labels(action_name, obs.OUTCOME_RATE_LIMITED).inc()
        await _reject(user, action_name, data, "rate_limited")
        return False

    await _dispatch_action(session_factory, user, action_name, handler, parsed.fields, websocket)
    return True


@router.websocket("/matchmaking", dependencies=[Depends(check_ws_origin)])
async def matchmaking_endpoint(
        websocket: WebSocket,
        current_user: User = Depends(get_current_user_ws),
        session_factory: async_sessionmaker[AsyncSession] = Depends(get_session_factory),
) -> None:
    """
    A player's connection: registers it, remembers the address (for the fair-play rule), sends a snapshot of the game in
    progress
    and then processes messages one by one while the connection is open. For a stream of rejected messages the connection
    is closed.
    """
    log_token = start_log_context(user_id=current_user.id, channel="ws", ws_id=new_request_id())
    ws_client = getattr(websocket, "client", None)
    # Too many open connections of this player or address on this process (task 35.8): refused before accepting. The
    # check holds the place at once (task 39.43): parallel handshakes cannot all pass it while each awaits its accept.
    if not manager.reserve(websocket, current_user.id, ws_client.host if ws_client else None):
        # Closed before accept(): the ASGI server answers the handshake with HTTP 403, so the client sees 1006 and retries
        # with its backoff - the 1013 never reaches it. Never 1008 here: the client treats 1008 as a revoked session.
        await websocket.close(code=WS_CLOSE_FLOOD)
        end_log_context(log_token)
        return
    # boards=1: the client announces its boards (task 45.13) - then only a board, not any new tab, is "back" to the game.
    announces_boards = getattr(websocket, "query_params", {}).get("boards") == "1"
    obs.WS_CONNECTIONS.inc()
    strikes = _StrikeCounter()
    pinger: asyncio.Task[None] | None = None
    try:
        # Inside the try (audit 39.84): connect registers the socket before it tells the game the player is back, and a
        # failure there (Redis down) must still reach `finally: manager.disconnect` - else the dead socket stays in the
        # local maps, the heartbeat keeps its presence and the connection caps count it.
        await manager.connect(websocket, current_user.id, announces_boards=announces_boards)
        logger.info("ws_connected")
        # The player's address is needed by the fair-play rule: an engine request without a token from the same address
        # during their game is rejected.
        await remember_player_ip(current_user.id, ws_client.host if ws_client else None)
        pinger = asyncio.create_task(_rtt_pinger(current_user.id, websocket))
        # The greeting, the snapshot of the player's game and the drain warning go to this new connection only: sent to
        # every tab of the player they would reset a game going on in another tab (review 03.12.2026, C-15).
        # protocol_version: the client sends it back in every message ("v", task 35.9).
        await manager.send_to_socket(websocket, {"event": "connected", "protocol_version": PROTOCOL_VERSION})
        async with session_factory() as db:
            snapshot = await _active_game_snapshot(db, current_user)
        if snapshot is not None:
            await manager.send_to_socket(websocket, snapshot)
        # A restart is coming (task 35.10): a player who connects during the drain sees the warning too.
        current_drain = await drain.status()
        if current_drain:
            await manager.send_to_socket(websocket, drain.draining_event(current_drain))

        while True:
            raw = await websocket.receive_text()
            accepted = await _handle_message(session_factory, current_user, raw, websocket)
            if not accepted and strikes.add() >= WS_MAX_STRIKES:
                logger.warning("Closing WebSocket of user %s: message flood", current_user.id)
                await websocket.close(code=WS_CLOSE_FLOOD)
                break

    except WebSocketDisconnect as closed:
        # The close code distinguishes a page reload / tab close (1001, 1005) from a network drop (1006).
        logger.info("ws_disconnected", extra={"close_code": closed.code})
    except RuntimeError:
        # The server closed this socket itself while the loop waited for a message (ConnectionManager._close_quietly:
        # a slow socket, a session revoked, a send to a peer that is leaving): starlette then refuses receive_text with a
        # RuntimeError. That is the end of an ordinary connection, not a failure - the load test of 01.01.2027 logged 22
        # of them as errors, each one a Sentry event. Any other RuntimeError is still a failure.
        if getattr(websocket, "application_state", None) is WebSocketState.DISCONNECTED:
            logger.info("ws_disconnected", extra={"closed_by": "server"})
        else:
            logger.exception("WebSocket unexpected error for user %s", current_user.id)
    except Exception:
        logger.exception("WebSocket unexpected error for user %s", current_user.id)
    finally:
        if pinger is not None:
            pinger.cancel()
        obs.WS_CONNECTIONS.dec()
        # We close only this connection: the user's other tabs stay online.
        await manager.disconnect(current_user.id, websocket)
        end_log_context(log_token)
