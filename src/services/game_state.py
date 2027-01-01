# --- FILE: src/services/game_state.py ---
"""
State of a running game between humans: position, clocks, completion. The source of truth during the game is Redis.

Where it lives (Redis): the hash game:{id}:state (position, move record, side times, the moment of the last move, state
version, draw and rematch offers, berserk, lag quota spending, disconnect marks), the log of processed
commands game:{id}:commands, the move log with telemetry game:{id}:moves, the player's link to the game
user:{id}:current_game, the set of running games active_games, the deadlines game_deadlines, the registry of games finished
in Redis but not
yet written to the DB games:pending_finish, the games whose DB copy lags behind games:db_sync_pending and the key of the
timeout loop leader timeouts:leader. Into the games table the state is copied after every move, behind the move
(queue_db_copy, task 40.7: one copy task per process writes the newest state of every game in one statement every
DB_COPY_BATCH_WINDOW_S, a copy replaced while it waited is skipped);
if the hash is lost it is restored from it (_recover_state_from_db).

Durability of a move (task 35.1, docs/STANDARD.md): a move is acknowledged after the Redis transaction, and
in production Redis writes every change to disk before answering (AOF with appendfsync always, checked at startup by
check_redis_durability). The games-table copy is a projection: if writing it fails right after a move, the game goes
into games:db_sync_pending and the timeout loop leader catches it up (sync_pending_games) - the copy is never older
than Redis for longer than a tick, and a later loss of Redis no longer loses the move.
Called by: src/api/websockets.py (moves, resignation, draw, berserk), src/api/profile.py and src/api/fair_play.py (reading
the state), src/services/connection_manager.py (player disconnect and return), src/services/arena.py (berserk),
src/main.py (starting the timeout loop).

A move (process_atomic_move) is one Redis transaction (WATCH/MULTI): move order, version, legality
(src/services/game_engine.py), time deduction, the new position. A repeat of the same command (command_id) is not applied.

Clocks: time runs for the side to move, from the moment of the last move by the server clock; a connection break does not
stop it. A server outage does (task 35.2): every API process beats the heartbeat server:heartbeat_ms on a task of its own
(heartbeat_loop - not a step of the timeout pass, so a slow pass is no outage, task 39.39), and a gap of OUTAGE_MIN_MS or
more moves every running game's clock timestamps forward by the gap (compensate_outage: at process start before any move
is served, then on every beat), and both players and the spectators of a shifted game get a clock_sync event with the
clocks as they are now (task 42.17: the screens counted down through the outage); each game is moved once per outage, even
when a Redis drop cuts the compensation short (its own mark outage_compensated_to, task 39.53). The outage is recorded as
owed (server:outage_pending) with the lock, so a holder that dies mid-pass leaves the rest to the next one, and until then
a move, a game-end claim or the timeout pass pays its own game's share before judging the clock (task 39.208); a game
recovered from the
database after a Redis loss restarts the mover's clock at the recovery moment. All time reads go through the injected clock
(Clock, SystemClock).
The lag quota is LAG_PER_MOVE_MS and LAG_PER_GAME_MS: network delay (server time minus the
thinking time stated by the client) is returned to the player within the quota, and the flag falls with a delay by its
remainder.

Completion: mate and draws -- on a move (the flag also falls there if the player managed to move after the deadline); a flag
without a move,
a no-show for the first move (30 s, or the mover's clock when shorter - first_move_abort_ms, task 42.4: always an
unrated abort, never a flag) and an abandoned game (abandon_timeout_ms: 3 min in bullet and blitz, 5 in rapid,
10 in classical) are handled by the
loop check_timeouts_loop, which is run by one leader process and checks only games whose deadline has come - at most
TIMEOUT_PASS_MAX_GAMES per pass, oldest first; the game_over sends and the follow-ups after them run in the background and
the reconciliation in its own task, so a stuck tab or a slow round never delays another game's flag (task 39.105). Before that
the remaining player may claim a win or a draw once the opponent has been gone claim_after_ms (task 41.4, abandon_claim;
the WebSocket action claim_abandoned).
Only one claimant can finish a game (claim_game_end). finish_game records the result: rating
(src/services/rating.py), moves with telemetry into moves, the anti-cheat assessment, arena points, queuing the analysis in
the background.
If the process crashed between finishing in Redis and writing to the database, the game is completed by the reconciliation
(reconcile_unfinished_games).
"""

import asyncio
import datetime
import json
import logging
import time
import uuid
from collections.abc import Awaitable, Callable, Coroutine, Iterable
from datetime import UTC
from functools import partial
from typing import Any, Protocol, cast

import chess
import chess.pgn
from redis.exceptions import ConnectionError as RedisConnectionError
from redis.exceptions import TimeoutError as RedisTimeoutError
from redis.exceptions import WatchError
from sqlalchemy import Table, bindparam, delete, func, insert, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from src.core.config import settings
from src.core.instance import WORKER_ID
from src.core.moments import as_utc
from src.core.observability import (
    DB_COPIES_SUPERSEDED,
    DB_COPY_SECONDS,
    DB_SYNC_FAILURES,
    DB_SYNC_PENDING,
    GAME_FINISH_PHASE_SECONDS,
    GAME_RECORD_FAILURES,
    GAMES_FINISHED,
    LAG_REFUND_MS,
    MOVES_REJECTED,
    TIMEOUT_CHECK_FAILURES,
    PhaseTimer,
    bounded_label,
)
from src.core.types import JsonObject
from src.db.redis import delete_if_equal, pexpire_if_equal, redis_client
from src.db.session import AsyncSessionLocal
from src.models.active_game import ActiveGamePlayer
from src.models.game import Game, GameStatus
from src.models.game_outcome import FINISHED_RESULTS, PGN_TERMINATION, GameResult, InvalidOutcome, Termination
from src.models.game_outcome import validate as validate_outcome
from src.models.move import Move
from src.models.user import User
from src.services import league, openings, product_metrics, rating_ledger
from src.services.anticheat import evaluate_game_telemetry, trusted_premove
from src.services.game_engine import (  # noqa: F401  (flag_outcome is re-exported for tests)
    FLAG_DRAW_TERMINATION,
    STARTING_FEN,
    board_from_fen,
    board_from_start_fen,
    engine,
    fen_ply,
    flag_outcome,
    is_standard_start,
    restore_board,
    side_has_mating_material,
    starting_side,
)
from src.services.odds import pgn_header
from src.services.rating import classify_time_control, elo_calculator
from src.services.task_dispatch import schedule_game_analysis_in_background

logger = logging.getLogger(__name__)


# Fields of the state hash that _coerce_state converts to int (in Redis everything is stored as strings).
_INT_STATE_KEYS = (
    "white_id", "black_id", "white_time_ms", "black_time_ms",
    "base_time_ms", "increment_ms", "last_move_at",
    "white_disconnect_started_at", "black_disconnect_started_at",
    "state_version", "white_lag_ms", "black_lag_ms", "white_rtt_ms", "black_rtt_ms",
)

# Lag quota (task 33.3, docs/RESEARCH.md): time lost on sending a move over the network is returned to the player --
# no more than LAG_PER_MOVE_MS per move and LAG_PER_GAME_MS per game. Move lag = server clock time minus the
# thinking time stated by the client; the client is trusted only within the quota, so one cannot gain more than it,
# and once the server has measured the side's round trip (src/services/lag_probe.py, task 35.9a) no more than that.
LAG_PER_MOVE_MS = 300
LAG_PER_GAME_MS = 2000
# The most refunded per move while the server has not measured the side's round trip (task 39.19): a client that never
# answers "pong" used to get the full per-move quota on its own word. The first ping goes out as the socket connects,
# so an honest client is measured within a round trip; until then a typical delay is refunded, not the quota.
UNMEASURED_LAG_MS = 100

# How many seconds the hash of an already finished game stays in Redis after restoration from the DB (for a rematch and chat).
FINISHED_STATE_TTL_S = 6 * 60 * 60
# How long a disconnected player may be absent before losing for an abandoned game, by the game's time control
# (rating.classify_time_control; owner decision of 06.12.2026, task 41.33): 3 minutes in bullet and blitz - also the
# default - 5 in rapid, 10 in classical. A phone player who stepped away to another app for 5 minutes lost a long game
# while a 3-minute rule held for every control. The player's own clock may still end the game sooner (abandon_wait_ms).
ABANDON_TIMEOUT_MS = 3 * 60 * 1000
ABANDON_TIMEOUT_BY_CATEGORY: dict[str, int] = {
    "bullet": ABANDON_TIMEOUT_MS,
    "blitz": ABANDON_TIMEOUT_MS,
    "rapid": 5 * 60 * 1000,
    "classical": 10 * 60 * 1000,
}
# The result code when a game is abandoned but the remaining player has no material to mate: a draw instead of a win.
ABANDON_DRAW_TERMINATION = Termination.ABANDONED_VS_INSUFFICIENT_MATERIAL
# How long the opponent must be gone before the remaining player may claim a win or a draw at once (task 41.4, owner
# decision P6): 30 s in bullet and blitz, 60 s in rapid and classical (rating.classify_time_control). The automatic
# win after abandon_timeout_ms stays for a player who does not claim.
CLAIM_AFTER_FAST_MS = 30 * 1000
CLAIM_AFTER_SLOW_MS = 60 * 1000
FAST_CATEGORIES = ("bullet", "blitz")
# What the remaining player may claim: a win (a draw when they cannot mate, as with the automatic ending) or a draw.
CLAIM_WIN = "win"
CLAIM_DRAW = "draw"

# The key of the timeout loop leader and its lifetime: the leader renews the key on every pass (every 0.5 s), so
# a crashed leader loses the role in no more than TIMEOUTS_LEADER_TTL_MS.
TIMEOUTS_LEADER_KEY = "timeouts:leader"
TIMEOUTS_LEADER_TTL_MS = 3000

# The most due games one timeout pass takes, the oldest deadlines first (task 39.105); the rest wait for the next tick.
# A pass records each result in the database (tens of ms each, more against a slow database), so the limit bounds a pass
# against TIMEOUTS_LEADER_TTL_MS: an unbounded one could outlive the lease and let a second worker start a parallel pass
# (claim_game_end keeps a game from finishing twice, but the load doubles). A tick is the pass plus TIMEOUT_TICK_S, so at
# most 40 games a second, fewer when the database is slow.
TIMEOUT_PASS_MAX_GAMES = 20

# A game on which the timeout check fails is postponed: 1 s, 2 s, 4 s ... up to 30 s.
TIMEOUT_RETRY_BASE_MS = 1000
TIMEOUT_RETRY_MAX_MS = 30_000
# How often (every Nth failure in a row) to write the full stack to the log for the same game.
TIMEOUT_FAILURE_LOG_EVERY = 20

# Games finished in Redis but not yet written to the DB: id -> finish moment (ms).
# The entry is added in the same transaction as the status change and removed only after
# the result is committed to the DB. If the process crashed between these steps, the reconciliation completes the game.
PENDING_FINISH_KEY = "games:pending_finish"
# How long to wait for the regular handler before completing a game by reconciliation.
RECONCILE_GRACE_MS = 30_000
# How often the timeout loop leader runs the Redis/DB reconciliation.
RECONCILE_INTERVAL_MS = 30_000

# Task 35.2: a server outage must not cost players time. Every API process beats a heartbeat every HEARTBEAT_EVERY_S
# (heartbeat_loop); a process that starts (or beats) after a gap of OUTAGE_MIN_MS or more records the gap as owed and
# shifts the clock fields of every running game by it, as if the clocks had been frozen (compensate_outage; each moment
# only by the part of the outage after it, task 39.208). So a gap means no process could reach
# Redis - every process down, or Redis gone - and shorter gaps are covered by the lag quota.
HEARTBEAT_KEY = "server:heartbeat_ms"
# How often each process beats, s: well under OUTAGE_MIN_MS. The beat has its own task (task 39.39): when it was the first
# step of the timeout leader's pass, a pass slower than OUTAGE_MIN_MS (a lock wait, a follow-up, slow spectators) looked
# like an outage, and every running game was given the pass's time.
HEARTBEAT_EVERY_S = 0.5
# While beats keep failing (Redis gone), one warning per this many beats (~10 s).
HEARTBEAT_LOG_EVERY = 20
OUTAGE_LOCK_KEY = "server:outage_compensation"
OUTAGE_MIN_MS = 5000
# How often the timeout leader looks for games whose deadline has come, s.
TIMEOUT_TICK_S = 0.5
# The lock lives at most this long if its holder dies; a waiting process gives up after the same time.
OUTAGE_LOCK_TTL_MS = 30_000
# The first-move window (a no-show before the first two plies aborts the game unrated); first_move_abort_ms caps it by the
# mover's clock (task 42.4).
FIRST_MOVE_ABORT_MS = 30_000
OUTAGE_LOCK_POLL_S = 0.05
# Absolute moments in the game hash that run with the clock and move with it on compensation.
CLOCK_TIMESTAMP_FIELDS = ("last_move_at", "white_disconnect_started_at", "black_disconnect_started_at")
# The moment up to which a game's clocks were already moved for an outage (task 39.53): written with the shift itself, so a
# compensation cut short (Redis gone after some games, the heartbeat still old) never moves a game twice for one gap.
OUTAGE_COMPENSATED_TO_FIELD = "outage_compensated_to"
# The outages still owed to the games, oldest first: "since:until" entries (task 39.208). The process that takes the lock
# and finds a gap adds it in the same transaction, and removes it once its pass went over every game (a game that failed
# for its own reason is skipped; Redis gone keeps the entry). A holder that died
# mid-pass leaves it, and the next holder moves the games still behind - by that outage, not by the time since, which
# the other processes kept beating through (their heartbeat no longer hides the rest). Bounded: one entry per outage, each
# removed when paid.
OUTAGE_PENDING_KEY = "server:outage_pending"
# Failures that mean Redis itself is gone mid-pass (task 39.208): the pass stops, keeps what is owed and writes no heartbeat
# - written after a drop, it would hide the drop's own outage. Any other failure is one game's (a corrupt hash): logged and
# skipped, so it can never hold back every later compensation.
REDIS_GONE_ERRORS = (ConnectionError, TimeoutError, RedisConnectionError, RedisTimeoutError)


type GameState = dict[str, Any]
"""The game:{id}:state hash after _coerce_state: the fields of _INT_STATE_KEYS are ints, the rest are strings."""

type StateGuard = Callable[[GameState], bool]
"""An extra condition on the fresh state, rechecked inside the transaction that finishes or aborts a game."""


class GameNotifier(Protocol):
    """
    What the game state needs from the connection manager (src/services/connection_manager.py): a message to one
    player and a broadcast to the spectators of a game. A Protocol, so tests pass a small recorder instead.
    """

    async def send_personal_message(self, message: JsonObject, user_id: int) -> None: ...

    async def broadcast_to_spectators(self, game_id: int, message: JsonObject) -> None: ...


class Clock(Protocol):
    """The time source of game clocks (ms). Injected so tests control time; see SystemClock."""

    def now_ms(self) -> int: ...


class SystemClock:
    """
    Wall-clock milliseconds. Not monotonic on purpose: deadlines are shared by several processes through Redis, so all
    of them must read the same time line; the permitted skew between processes and the handling of jumps
    (compensate_outage catches a forward jump as an outage) are in docs/STANDARD.md.
    """

    def now_ms(self) -> int:
        return int(time.time() * 1000)


def clock_datetime(clock: Clock) -> datetime.datetime:
    """The clock's moment as an aware UTC datetime - for the dates a game stores (task 39.46: never datetime.now)."""
    return datetime.datetime.fromtimestamp(clock.now_ms() / 1000, tz=UTC)


# Games whose copy in the games table lags behind Redis after a failed write (task 35.1): id -> first failure (ms).
# The move itself is safe in Redis; the timeout loop leader catches the copy up (sync_pending_games), and the entry
# leaves the set only when the database holds the version that Redis holds.
DB_SYNC_PENDING_KEY = "games:db_sync_pending"
# The field of a finished game's hash restored from its recorded row (_recover_state_from_db): the result is in the
# database already, so the reconciliation must not take the hash for a finish still to record. A finish whose Redis
# cleanup failed after the commit (MaxConnectionsError under the load test of 01.01.2027) can leave the game in
# PENDING_FINISH_KEY with its hash gone; the next read of the state brought the game back from its row with status
# "completed" and no result, and the pass finished it "again": an error "not a registered outcome" and a second
# game_over to both players with a draw by adjudication (Sentry REGENCE-API-D).
DB_RECORDED_FIELD = "db_recorded"
# The name prefix of the copy task (queue_db_copy): the shutdown tells a cancelled copy (queued for the catch-up) from a
# dropped follow-up (src/main.py).
DB_COPY_TASK_PREFIX = "db_copy:"
# How long the copy task gathers the games' copies before it writes them in one statement (task 40.7, load run 10 of
# 01.01.2027): one statement per move was four round trips on the event loop and a pool checkout each, at 140 moves a
# second the largest share of the loop's socket writes. The games row may lag Redis by this much more - Redis is the
# game (ADR-001), the row only restores it.
DB_COPY_BATCH_WINDOW_S = 0.1
# At most this many games in one statement; a batch cut at this size is followed by the next one without the window.
DB_COPY_BATCH_MAX = 200
# How many lagging games one pass of the leader catches up; the rest wait for the next tick (0.5 s).
DB_SYNC_BATCH = 50
# The Redis persistence a production server must run with: every write reaches the disk before the reply, so an
# acknowledged move survives a crash of Redis or of the whole server (docker-compose.prod.yml).
REQUIRED_REDIS_PERSISTENCE = {"appendonly": "yes", "appendfsync": "always"}
# The memory rule of production Redis (owner decision of 11.12.2026, review item 4): a cap of its own, and at it new
# writes are refused rather than any key evicted - a game state or a session must never silently disappear.
REQUIRED_REDIS_EVICTION_POLICY = "noeviction"


def _coerce_state(raw: GameState) -> GameState:
    """Converts the numeric fields of a raw Redis hash to int (returns a new dict)."""
    state = dict(raw)
    for key in _INT_STATE_KEYS:
        value = state.get(key)
        if value is not None and (number := str(value).lstrip("-")).isascii() and number.isdigit():
            state[key] = int(value)
    if not state.get("board_fen"):
        state["board_fen"] = STARTING_FEN
    return state


def is_rated_state(state: GameState) -> bool:
    """Whether the game is rated. States created before friendly games appeared have no such field -- they are rated."""
    return str(state.get("is_rated", "1")) != "0"


def pending_draw_offer(state: GameState) -> int | None:
    """The id of the player whose draw offer is currently in force, or None."""
    offer = str(state.get("draw_offer") or "")
    return int(offer) if offer.isascii() and offer.isdigit() else None


def _move_rejection(reason: str, raw_state: GameState) -> JsonObject:
    """
    A refusal of a move together with the current position. The client shows its own move at once without waiting for
    the server, so without the position in the response the rejected move would stay on its board.
    """
    version = str(raw_state.get("state_version", 0))
    return {
        "status": "error",
        "reason": reason,
        "state_version": int(version) if version.isascii() and version.isdigit() else 0,
        "fen": raw_state.get("board_fen") or STARTING_FEN,
        "pgn": raw_state.get("pgn", ""),
    }


def moves_made_by(state: GameState, color: str) -> int:
    """How many moves this side has made: the side to move started when the number of plies is even (task 42.1)."""
    plies = int(state.get("state_version", 0) or 0)
    starter = side_to_move(state) if plies % 2 == 0 else ("black" if side_to_move(state) == "white" else "white")
    return (plies + 1) // 2 if color == starter else plies // 2


def side_to_move(state: GameState) -> str:
    """Whose move: "white" or "black" (the turn field may also be "w"; White moves by default)."""
    return "white" if state.get("turn", "white") in ("white", "w") else "black"


def is_hourglass(state: GameState) -> bool:
    """A game with an "hourglass" clock (odds, 21.1): the time spent by the mover is added to the opponent."""
    return str(state.get("hourglass") or "") == "1"


def live_clock_ms(state: GameState, color: str, now_ms: int) -> int:
    """
    The player's actual remaining time. The clock runs only for the side to move and is always
    counted from last_move_at -- a connection break does not affect it. With an "hourglass" clock the waiting side's
    time grows by as much as the mover's decreases.
    """
    stored = int(state[f"{color}_time_ms"])
    elapsed = max(0, now_ms - int(state["last_move_at"]))
    if color != side_to_move(state):
        return stored + elapsed if is_hourglass(state) else stored
    return stored - elapsed


def clock_sync_event(game_id: int, state: GameState, now_ms: int) -> JsonObject:
    """
    The clocks of a running game as they are now, for screens that counted down while the server could not (task 42.17,
    sent after an outage compensation). state_version lets a client apply it only to the position it shows.
    """
    return {
        "event": "clock_sync",
        "game_id": game_id,
        "state_version": int(state.get("state_version", 0) or 0),
        "white_time_ms": max(0, live_clock_ms(state, "white", now_ms)),
        "black_time_ms": max(0, live_clock_ms(state, "black", now_ms)),
    }


def clocks_after_move(
        mover_ms: int, waiting_ms: int, spent_ms: int, increment_ms: int, hourglass: bool,
) -> tuple[int, int]:
    """
    The clocks of the mover and the waiting side after a move (a pure rule). spent_ms is the time spent by the mover minus the
    returned lag; the mover gets the increment, and with an "hourglass" clock the waiting side gets the time spent by the
    mover.
    """
    return mover_ms - spent_ms + increment_ms, waiting_ms + (spent_ms if hourglass else 0)


def lag_allowance_ms(state: GameState, color: str) -> int:
    """How much lag can still be returned to a side for one move: the remaining game quota, but no more than the move quota."""
    used = int(state.get(f"{color}_lag_ms") or 0)
    return max(0, min(LAG_PER_MOVE_MS, LAG_PER_GAME_MS - used))


def lag_credit_ms(state: GameState, color: str, elapsed_ms: int, client_elapsed_ms: int | None) -> int:
    """
    Time refund for a move: lag (the server counted more than the client thought) within the quota and no more than this
    side's round trip as the server measured it ({color}_rtt_ms, task 35.9a) - or, before any measurement, no more than
    UNMEASURED_LAG_MS (task 39.19); without the client's data -- 0. A client that delays its "pong" can still raise its
    measured round trip, but never past the per-move and per-game quota.
    """
    if client_elapsed_ms is None:
        return 0
    claimed = elapsed_ms - max(0, client_elapsed_ms)
    measured = state.get(f"{color}_rtt_ms")
    claimed = min(claimed, UNMEASURED_LAG_MS if measured is None or measured == "" else int(measured))
    return max(0, min(claimed, lag_allowance_ms(state, color)))


def move_telemetry_row(player_id: int, move_data: JsonObject, move_str: str, elapsed_ms: int, clock_after_ms: int,
                       client: JsonObject | None) -> JsonObject:
    """
    The telemetry row of an applied move (a pure rule), written in the move's own transaction (task 39.19): a separate
    RPUSH after the move could fail and lose the row - the Moves record and every [%clk] of the PGN. The time per move
    is by the server clock; the client's own figure (client["time_taken_ms"]) only gives the network delay estimate; a
    premove flag counts only for an almost instant move (anticheat.trusted_premove). move_number is the fullmove number.
    """
    client = client or {}
    try:
        client_time_ms = int(client.get("time_taken_ms", elapsed_ms))
    except (TypeError, ValueError):
        client_time_ms = elapsed_ms
    return {
        "player_id": player_id,
        "move_number": move_data.get("fullmove_number", 1),
        "notation": move_data.get("uci", move_str),
        "san": move_data.get("san", move_str),
        "fen_after": move_data.get("new_fen", ""),
        "time_taken_ms": elapsed_ms,
        "window_blurred_before_move": bool(client.get("window_blurred", False)),
        "is_premove": trusted_premove(client.get("is_premove", False), elapsed_ms),
        "network_lag_ms": max(0, elapsed_ms - client_time_ms),
        "clock_after_ms": clock_after_ms,
    }


def _owed_outage(entry: object) -> tuple[int, int]:
    """An OUTAGE_PENDING_KEY entry "since:until" as (since_ms, until_ms)."""
    since, until = str(entry).split(":")
    return int(since), int(until)


def is_berserk(state: GameState, color: str) -> bool:
    """The side played "berserk" (33.3): half the base time, no increment."""
    return str(state.get(f"{color}_berserk") or "") == "1"


def berserked_sides(state: GameState | None) -> tuple[str, ...]:
    """
    The sides the game state marks as berserk (task 39.217, review of 39.207): the state is their source of truth, and
    the arena row's copy may be missing when its commit failed after the clock was cut. Passed to the arena on every way
    a game closes.
    """
    return tuple(color for color in ("white", "black") if state and is_berserk(state, color))


def berserk_fields(state: GameState) -> JsonObject:
    """
    Arena fields of the game snapshot for the client, the same on every path it takes the game by (the pairing, the
    WebSocket snapshot, the HTTP poll): whether berserk is available and who has already played it, early_draw_plies -
    below how many half-moves an agreed draw brings no arena points (0 - no such rule; set from arena.early_draw_plies
    when the game starts, task 46.6) - and arena_id for an arena game, by which the board leads back to the tournament
    after the game (owner bug report 19.12.2026: the poll lacked it, and a player the arena page sent to the board was
    offered a rematch and the lobby instead).
    """
    fields: JsonObject = {
        "berserk_allowed": state.get("berserk_allowed") == "1",
        "white_berserk": is_berserk(state, "white"),
        "black_berserk": is_berserk(state, "black"),
        "early_draw_plies": int(state.get("early_draw_plies") or 0),
    }
    if state.get("arena_id"):
        fields["arena_id"] = int(state["arena_id"])
    return fields


def abandon_timeout_ms(state: GameState) -> int:
    """How long a disconnected player of this game may be absent before losing (ABANDON_TIMEOUT_BY_CATEGORY)."""
    category = classify_time_control(int(state.get("base_time_ms") or 0), int(state.get("increment_ms") or 0))
    return ABANDON_TIMEOUT_BY_CATEGORY.get(category, ABANDON_TIMEOUT_MS)


def abandon_wait_ms(state: GameState, color: str, now_ms: int) -> int:
    """How much longer a disconnected player may be absent before losing (for the opponent's countdown)."""
    wait = abandon_timeout_ms(state)
    if color == side_to_move(state):
        wait = min(wait, max(0, live_clock_ms(state, color, now_ms)))
    return wait


def claim_after_ms(state: GameState) -> int:
    """How long the opponent must be gone before a claim (CLAIM_AFTER_FAST_MS / _SLOW_MS by the game's time control)."""
    category = classify_time_control(int(state.get("base_time_ms") or 0), int(state.get("increment_ms") or 0))
    return CLAIM_AFTER_FAST_MS if category in FAST_CATEGORIES else CLAIM_AFTER_SLOW_MS


def opponent_gone_fields(state: GameState, color: str, now_ms: int) -> JsonObject:
    """
    For the reconnect snapshot of the player of color (task 41.4): when their opponent is disconnected - how long ago
    (opponent_gone_ms), when a claim opens (claim_after_ms, from the disconnect) and how much longer until the automatic
    ending (max_wait_ms, from now); otherwise nothing. A page reload of the remaining player keeps the claim panel.
    """
    gone = "black" if color == "white" else "white"
    started_at = int(state.get(f"{gone}_disconnect_started_at") or 0)
    if state.get(f"{gone}_disconnected") != "true" or started_at <= 0:
        return {}
    away = max(0, now_ms - started_at)
    remaining = abandon_timeout_ms(state) - away
    if gone == side_to_move(state):  # their own clock may end it sooner (as in abandon_wait_ms)
        remaining = min(remaining, live_clock_ms(state, gone, now_ms))
    return {"opponent_gone_ms": away, "claim_after_ms": claim_after_ms(state), "max_wait_ms": max(0, remaining)}


def abandon_claim(state: GameState, claimant_color: str, claim: str, now_ms: int) -> tuple[str, str] | None:
    """
    Pure rule of a claim when the opponent left (task 41.4): (result, termination) if the opponent has been
    disconnected for at least claim_after_ms, else None (too early, or they are back). A win claim by a player without
    mating material is a draw (ABANDON_DRAW_TERMINATION), as the automatic ending would give; a draw claim is
    Termination.ABANDONED_DRAW. A clock that has already decided the game (a flag not yet processed by the timeout loop,
    or the automatic abandonment) comes first: no claim then. Rechecked on the fresh state inside claim_game_end.
    """
    if evaluate_clock_expiry(state, now_ms) is not None:
        return None
    gone = "black" if claimant_color == "white" else "white"
    if state.get(f"{gone}_disconnected") != "true":
        return None
    started_at = int(state.get(f"{gone}_disconnect_started_at") or 0)
    if started_at <= 0 or now_ms - started_at < claim_after_ms(state):
        return None
    if claim == CLAIM_DRAW:
        return GameResult.DRAW, Termination.ABANDONED_DRAW
    if not side_has_mating_material(state.get("board_fen"), claimant_color):
        return GameResult.DRAW, ABANDON_DRAW_TERMINATION
    return (GameResult.WHITE_WINS if claimant_color == "white" else GameResult.BLACK_WINS), Termination.ABANDONED


def flag_is_down(state: GameState, now_ms: int) -> bool:
    """
    Whether the side to move has run out of time, past the lag quota it may still be owed (33.3) - the flag rule of
    evaluate_clock_expiry, shared with the resign and draw handlers (audit 39.84): a game whose flag is down ends on time,
    not by a resignation or an agreement that reaches the server before the timeout loop's tick.
    """
    mover = side_to_move(state)
    return live_clock_ms(state, mover, now_ms) + lag_allowance_ms(state, mover) <= 0


# Terminations of a fallen flag (game_engine.flag_outcome): a loss on time, or a draw against no mating material.
FLAG_TERMINATIONS = frozenset({Termination.TIMEOUT, Termination.TIMEOUT_VS_INSUFFICIENT_MATERIAL})


def flag_final_clocks(state: GameState, flagged: str) -> dict[str, str]:
    """
    The clocks a finished game keeps when flagged ran out of time: theirs at zero, the opponent's as stored - plus, in an
    hourglass game, the flagged side's remainder, which all passed to the opponent. One rule for a flag found on a move
    attempt and for one the timeout loop finds (audit 39.84: the loop used to keep the flagged side's last remainder).
    """
    white_time, black_time = int(state["white_time_ms"]), int(state["black_time_ms"])
    gain = (white_time if flagged == "white" else black_time) if is_hourglass(state) else 0
    if flagged == "white":
        return {"white_time_ms": "0", "black_time_ms": str(black_time + gain)}
    return {"white_time_ms": str(white_time + gain), "black_time_ms": "0"}


def evaluate_clock_expiry(state: GameState, now_ms: int) -> tuple[str, int | None, str] | None:
    """
    Pure check of a flag / abandoned game by state (already converted by _coerce_state).
    Returns (result, winner_id, reason) or None if the game continues.

    1. Flag: the side to move has run out of time -- regardless of whether it is connected.
       The flag falls with a delay by the available lag quota (33.3): a move sent in time but
       delayed in the network may still arrive and be counted (process_atomic_move).
    2. Abandoned game: a player disconnected for longer than abandon_timeout_ms (by time control; their clock may
       not even be running if it is currently the opponent's move). When both are gone that long (the check ran late:
       a restart, an outage), the one who left first is the one who abandoned the game - their timeout ran out first;
       before, white always lost (task 39.44).
    """
    white_id, black_id = int(state["white_id"]), int(state["black_id"])

    mover = side_to_move(state)
    if flag_is_down(state, now_ms):
        result, termination = flag_outcome(state.get("board_fen"), mover)
        if result == GameResult.DRAW:
            return result, None, termination
        return result, (black_id if mover == "white" else white_id), termination

    gone = sorted((int(state.get(f"{color}_disconnect_started_at") or 0), color) for color in ("white", "black")
                  if state.get(f"{color}_disconnected") == "true")
    for started_at, color in gone:   # the earliest leaver first
        if started_at > 0 and now_ms - started_at >= abandon_timeout_ms(state):
            stayed = "black" if color == "white" else "white"
            # As with a flag: if the remaining player cannot deliver mate by any
            # sequence of moves, we do not award them a win -- a draw.
            if not side_has_mating_material(state.get("board_fen"), stayed):
                return GameResult.DRAW, None, ABANDON_DRAW_TERMINATION
            if color == "white":
                return GameResult.BLACK_WINS, black_id, Termination.ABANDONED
            return GameResult.WHITE_WINS, white_id, Termination.ABANDONED
    return None


def recovered_moves_uci(board_fen: str, pgn: str, initial_fen: str | None, plies: int) -> str | None:
    """
    The game's UCI move list (the state's moves_uci) rebuilt from its stored PGN when Redis lost the game (task 42.13):
    without it a game that ends with no new move is recorded with an empty line - an arena draw by agreement counted as
    an early draw with 0 points, and the PGN lost its headers, clocks and ECO. "" for a game with no moves yet; None when
    the stored PGN does not lead to the stored position or the start cannot be set up (the state then keeps replaying
    its PGN, as before the list). plies is games.state_version: it counts moves only (berserk and offers do not touch it);
    the stored copy may lag the PGN by a move, which only makes the replayed list the longer, correct one.
    """
    try:
        board = restore_board(board_fen, pgn, start_fen=initial_fen)
    except ValueError as exc:
        # A start position that cannot be set up (a corrupt initial_fen): the game still recovers, without the list,
        # as it did before the list was rebuilt (review of 42.13).
        logger.error("Cannot rebuild the move list of a recovered game: %s", exc)
        return None
    if board.move_stack:
        return " ".join(move.uci() for move in board.move_stack)
    return "" if plies == 0 else None


def recorded_end(game_id: int, result: str | None, termination: str | None) -> tuple[str, str]:
    """
    The (result, termination) a reconciliation records for a game finished in Redis. A pair the outcome registry refuses
    - a hash that lost its termination ("unknown"), or a result that is not a finished one - used to raise
    InvalidOutcome on every pass, every 30 s, forever, with the game stuck in progress (task 42.17). Such a pair is
    recorded as an adjudication instead: the result is kept when it is a finished one, otherwise a draw; logged as an
    error with the game id.
    """
    try:
        return str(result), validate_outcome(str(result), termination or "").value
    except InvalidOutcome:
        kept = result if result in FINISHED_RESULTS else GameResult.DRAW
        logger.error("Game %s: the stored end (%r, %r) is not a registered outcome; recorded as an adjudication (%s)",
                     game_id, result, termination, kept)
        return str(kept), Termination.ADJUDICATION.value


def recorded_pgn(headers: dict[str, str], initial_fen: str | None, line: list[str],
                 telemetry: list[JsonObject]) -> str | None:
    """
    The finished game's PGN: the Seven Tag Roster and the other headers as given, the moves of line (UCI) replayed from
    the start position (a 960 or odds start gets SetUp/FEN and Variant), and [%clk] after a move when the telemetry is
    exactly this line (task 35.19). None - a move of the line is not legal there: the caller keeps the stored record
    instead of writing a truncated one.
    """
    pgn_game = chess.pgn.Game()
    for name, value in headers.items():
        pgn_game.headers[name] = value
    if initial_fen:
        pgn_game.setup(board_from_fen(initial_fen))
    board = board_from_fen(initial_fen) if initial_fen else chess.Board()
    same_line = [str(m.get("notation")) for m in telemetry] == line
    node: chess.pgn.GameNode = pgn_game
    for index, uci in enumerate(line):
        try:
            move = chess.Move.from_uci(uci)
        except ValueError:
            return None
        if move not in board.legal_moves:
            return None
        board.push(move)
        node = node.add_variation(move)
        clock = telemetry[index].get("clock_after_ms") if same_line else None
        if clock is not None:
            node.set_clock(int(clock) / 1000)
    return str(pgn_game)


def finished_record(headers: dict[str, str], initial_fen: str | None, line: list[str], telemetry: list[JsonObject],
                    standard: bool) -> tuple[str | None, str | None]:
    """
    The opening code and the PGN of a finished game (recorded_pgn), computed together in one worker thread by
    _record_finish. The code is given only for a line from the standard start (standard; task 39.209) and goes into the
    ECO header; (eco, pgn), the pgn None when the line does not replay.
    """
    eco = openings.eco_code(line) if line and standard else None
    return eco, recorded_pgn({**headers, "ECO": eco or ""}, initial_fen, line, telemetry)


# A sorted set "game id -> the nearest clock check deadline (ms)"; maintained via next_timeout_deadline_ms.
GAME_DEADLINES_KEY = "game_deadlines"


def first_move_abort_ms(state: GameState) -> int:
    """
    How long the side to move may wait before its first move (the first two plies) before the game is aborted without a
    rating: FIRST_MOVE_ABORT_MS, or its own clock when that is shorter (task 42.4) - so the abort always comes before the
    flag, and a no-show on the first move is never a rated loss on time (15+0, a berserk 30+0 at 15 s).
    """
    mover = side_to_move(state)
    stored = state.get(f"{mover}_time_ms")
    clock = FIRST_MOVE_ABORT_MS if stored is None or stored == "" else int(stored)
    # The clock plus its lag allowance - the moment the flag would fall: a first move sent in time but delayed in the
    # network is still accepted, exactly as it was before (review of 42.4).
    return max(0, min(FIRST_MOVE_ABORT_MS, clock + lag_allowance_ms(state, mover)))


def next_timeout_deadline_ms(state: GameState) -> int:
    """
    The next moment (absolute ms) when a game may see a flag, abandonment or
    a first-move no-show -- the minimum of the applicable deadlines. Used only as the score in
    the sorted set GAME_DEADLINES_KEY so that check_timeouts_once does not iterate over all
    active games every 0.5 s but takes via ZRANGEBYSCORE only those whose deadline has come.
    It does not replace evaluate_clock_expiry -- that decides the outcome by the current state at the moment of
    the check itself, and this is only the planning of the next wake-up.
    """
    last_move_at = int(state.get("last_move_at", 0) or 0)
    mover = side_to_move(state)
    deadlines = [last_move_at + int(state.get(f"{mover}_time_ms", 0) or 0) + lag_allowance_ms(state, mover)]

    if int(state.get("state_version", 0) or 0) < 2:
        deadlines.append(last_move_at + first_move_abort_ms(state))

    for color in ("white", "black"):
        if state.get(f"{color}_disconnected") == "true":
            started_at = int(state.get(f"{color}_disconnect_started_at", 0) or 0)
            if started_at > 0:
                deadlines.append(started_at + abandon_timeout_ms(state))

    return min(deadlines)


async def release_live_slots(db: AsyncSession, game_id: int) -> None:
    """The game is over: its players' active_game_players rows go in the same transaction (task 35.6)."""
    await db.execute(delete(ActiveGamePlayer).where(ActiveGamePlayer.game_id == game_id))


def _log_task_failure(task: asyncio.Task[None]) -> None:
    """
    The done-callback of every background task (task 39.105): a failure the work did not catch itself is logged with the
    task's name - the game it belongs to - instead of asyncio's anonymous "exception was never retrieved".
    """
    if not task.cancelled() and (exc := task.exception()) is not None:
        logger.error("Background task %s failed", task.get_name(), exc_info=exc)


# The cleanup of a recorded game in Redis as one script (task 40.7, clear_game_state): one round trip, atomic. KEYS: the
# state hash, the command and move logs, the active games set, the clock deadlines and the pending finishes; ARGV[1]:
# the game id. Each player's user:{id}:current_game mark goes only while it still names this game (task 43.3: a player
# already in the next game keeps that link); the marks are named inside the script from the hash's white_id and
# black_id, which is safe on the single Redis instance this project runs (a cluster would need them in KEYS).
CLEAR_FINISHED_GAME_LUA = """
local players = redis.call('HMGET', KEYS[1], 'white_id', 'black_id')
for _, uid in ipairs(players) do
    if uid and uid ~= '' then
        local mark = 'user:' .. uid .. ':current_game'
        if redis.call('GET', mark) == ARGV[1] then
            redis.call('DEL', mark)
        end
    end
end
redis.call('DEL', KEYS[1], KEYS[2], KEYS[3])
redis.call('SREM', KEYS[4], ARGV[1])
redis.call('ZREM', KEYS[5], ARGV[1])
redis.call('ZREM', KEYS[6], ARGV[1])
return 1
"""


# The steps of recording a game's result, in order, each timed into regence_game_finish_phase_seconds (task 40.7,
# _record_finish): the Redis reads; the game row's lock (with taking a connection, when the caller's session holds none
# yet, and a lock wait); the players' locks; the rating, slot and move writes; building the PGN in a worker thread (the
# wait for a thread of the shared default executor included); the product events and arena points; the commit; the
# Redis cleanup.
FINISH_PHASES = ("redis_read", "game_lock", "player_locks", "writes", "replay", "events", "commit", "cleanup")


class GameStateManager:
    """
    The state of running games in Redis and their completion (details in the module description). The only instance --
    state_manager.
    """
    def __init__(self) -> None:
        self.redis = redis_client
        # game_id -> (failures in a row, do not check before, ms) -- for the timeout check
        self._timeout_failures: dict[int, tuple[int, int]] = {}
        # Redis/DB reconciliation (leader of the timeout loop only): 0 -- the first pass right at start.
        self._last_reconcile_ms = 0
        self._missing_state_seen: set[int] = set()
        self.clock: Clock = SystemClock()
        # The post-game follow-ups and the clock_sync sends after an outage (42.17) running in the background (task
        # 43.13, P2-05): kept so they are not collected, and awaited at shutdown (settle_followups). followups_inline -
        # run the post-game follow-ups in the caller instead (the test default). The timeout pass's game_over sends and
        # the follow-ups after them run there too (task 39.105).
        self._followups: set[asyncio.Task[None]] = set()
        # Whether an outage is still owed to some games, as this process last saw it (every beat reads it, task 39.208):
        # then a move pays its own game's share first - a holder that died mid-pass must not leave the games it never
        # reached to pay the outage from the mover's clock while its lock lives.
        self._outage_owed = False
        self.followups_inline = False
        # The games-table copy after a move, written behind the move (queue_db_copy, task 40.7): the newest copy of each
        # game still to write, with the moment it was queued; the games of the batch being written now; and whether the
        # process's one copy task runs - it writes every game's newest copy in one statement, so a copy replaced while it
        # waited is never written.
        self._db_copy_latest: dict[int, tuple[JsonObject, float]] = {}
        self._db_copy_running: set[int] = set()
        self._db_copy_task_on = False
        # The Redis/DB reconciliation the timeout loop runs as its own task (task 39.105): at most one at a time.
        self._reconcile_task: asyncio.Task[None] | None = None

    def _get_key(self, game_id: int) -> str:
        return f"game:{game_id}:state"

    async def initialize_game(
            self, game_id: int, white_id: int, black_id: int, base_time_ms: int, increment_ms: int,
            is_rated: bool = True, start_fen: str | None = None, white_time_ms: int | None = None,
            black_time_ms: int | None = None, arena: JsonObject | None = None, hourglass: bool = False,
            odds_kind: str | None = None, odds_giver: str | None = None,
    ) -> None:
        """
        Creates the state of a new game in Redis, adds it to active_games, game_deadlines and sets the players'
        user:{id}:current_game. Clocks -- base_time_ms for each side unless a custom time is passed (odds).
        arena -- an arena game (33.3): {"arena_id": ..., "berserk_allowed": bool, "early_draw_plies": int} -- goes into
        the game state.
        hourglass -- an "hourglass" clock (odds, 21.1). odds_kind and odds_giver ("white" / "black") -- odds with a giver
        (material, time, tempo), kept for the rematch (task 43.13, P2-07).
        """
        now_ms = self.clock.now_ms()
        state = {
            "white_id": str(white_id),
            "black_id": str(black_id),
            "is_rated": "1" if is_rated else "0",
            "board_fen": start_fen or STARTING_FEN,
            # A game from a position (odds): the PGN starts with the SetUp/FEN headers.
            "pgn": pgn_header(start_fen) if start_fen else "",
            # The game's moves in UCI, the history for repetitions (task 35.3); grows with every move.
            "moves_uci": "",
            "state_version": "0",
            "white_time_ms": str(white_time_ms if white_time_ms is not None else base_time_ms),
            "black_time_ms": str(black_time_ms if black_time_ms is not None else base_time_ms),
            "base_time_ms": str(base_time_ms),
            "increment_ms": str(increment_ms),
            "last_move_at": str(now_ms),
            "turn": starting_side(start_fen),      # Black when the start position says so (task 42.1)
            "status": "in_progress",
            "white_disconnected": "false",
            "black_disconnected": "false",
            "white_disconnect_started_at": "0",
            "black_disconnect_started_at": "0",
            "draw_offer": "",
            "rematch_offer": "",
            "hourglass": "1" if hourglass else "0",
        }
        if odds_kind and odds_giver in ("white", "black"):
            state["odds_kind"], state["odds_giver"] = odds_kind, odds_giver
        if arena:
            state["arena_id"] = str(arena["arena_id"])
            state["berserk_allowed"] = "1" if arena.get("berserk_allowed") else "0"
            state["early_draw_plies"] = str(int(arena.get("early_draw_plies") or 0))
        # One MULTI (task 39.209): a process dying between separate writes left a game without its deadline or its
        # players' links; the reconciliation repairs links of games that were created before this.
        async with self.redis.pipeline(transaction=True) as pipe:
            pipe.multi()
            pipe.hset(self._get_key(game_id), mapping=state)
            pipe.sadd("active_games", str(game_id))
            pipe.zadd(GAME_DEADLINES_KEY, {str(game_id): next_timeout_deadline_ms(state)})
            pipe.set(f"user:{white_id}:current_game", str(game_id))
            pipe.set(f"user:{black_id}:current_game", str(game_id))
            await pipe.execute()

    async def get_active_game_id(self, user_id: int) -> int | None:
        """
        The id of the game the player is playing now, or None. A stale link
        user:{id}:current_game (the game is already finished) is deleted along the way.
        """
        key = f"user:{int(user_id)}:current_game"
        raw = await self.redis.get(key)
        if not raw:
            return None
        game_id = int(raw)
        state = await self.get_game_state(game_id)
        if state and state.get("status") == "in_progress" and int(user_id) in (
                int(state["white_id"]), int(state["black_id"])):
            return game_id
        # Compare and delete in one transaction (task 51.6): a GET then a DELETE removed the link of a new game written
        # between the two, and the new game lost its player.
        await delete_if_equal(self.redis, key, raw)
        return None

    async def active_games_of(self, user_ids: Iterable[int]) -> dict[int, tuple[int, int]]:
        """
        {player id: (the live game they play, their opponent's id)} for a whole list in two Redis round trips -
        get_active_game_id for the status dots of a page (task 44.1); the opponent decides who may get the game id.
        Read-only: a stale link is skipped here and cleaned by get_active_game_id. A game whose hash is gone (a Redis
        restart before recovery) does not count; the next move restores it.
        """
        uids = list(dict.fromkeys(int(uid) for uid in user_ids))
        if not uids:
            return {}
        links = self.redis.pipeline(transaction=False)
        for uid in uids:
            links.get(f"user:{uid}:current_game")
        linked = [(uid, int(raw)) for uid, raw in zip(uids, await links.execute(), strict=True) if raw]
        if not linked:
            return {}
        states = self.redis.pipeline(transaction=False)
        for _, game_id in linked:
            states.hmget(self._get_key(game_id), "status", "white_id", "black_id")
        active: dict[int, tuple[int, int]] = {}
        for (uid, game_id), (status, white, black) in zip(linked, await states.execute(), strict=True):
            if status == "in_progress" and str(uid) in (white, black):
                active[uid] = (game_id, int(black if str(uid) == white else white))
        return active

    async def record_rtt(self, game_id: int, user_id: int, sample_ms: int) -> int | None:
        """
        Folds a measured round trip of the player into their side's smoothed {color}_rtt_ms (src/services/lag_probe.py);
        None - the game or the player is not there. Read and write are one WATCH/MULTI on the existing hash (task 39.10):
        a plain HSET after clear_game_state recreated game:{id}:state as a one-field stub without a TTL, and every later
        load of that game (rematch, chat, spectating) failed on the missing players.
        """
        from src.services import lag_probe
        key = self._get_key(game_id)
        async with self.redis.pipeline(transaction=True) as pipe:
            while True:
                try:
                    await pipe.watch(key)
                    raw = await pipe.hgetall(key)
                    if not raw:
                        await pipe.unwatch()
                        return None
                    state = _coerce_state(raw)
                    color = ("white" if state.get("white_id") == user_id
                             else "black" if state.get("black_id") == user_id else None)
                    if color is None:
                        await pipe.unwatch()
                        return None
                    previous = state.get(f"{color}_rtt_ms")
                    value = lag_probe.smoothed(None if previous in (None, "") else int(previous), sample_ms)
                    pipe.multi()
                    pipe.hset(key, f"{color}_rtt_ms", str(value))
                    await pipe.execute()
                    return value
                except WatchError:
                    continue

    async def get_game_state(self, game_id: int, *, recover: bool = True,
                             viewer_id: int | None = None) -> GameState | None:
        """
        The game state from Redis (numbers converted to int); if the hash is missing -- restoration from the DB or None.
        recover=False - Redis only (a refusal echoing the position must not do the database work, review of 11.12.2026);
        viewer_id - the player who asks: a finished game is restored only for its own players (_recover_state_from_db).
        """
        state = await self.redis.hgetall(self._get_key(game_id))
        if not state:
            return await self._recover_state_from_db(game_id, viewer_id) if recover else None
        return _coerce_state(state)

    async def claim_game_end(
            self,
            game_id: int,
            result: str,
            termination: str,
            status: str = "completed",
            guard: StateGuard | None = None,
            final_fields: Callable[[GameState], dict[str, str]] | None = None,
    ) -> JsonObject | None:
        """
        Atomically moves a game from in_progress to a final status (WATCH/MULTI).

        This is the only point of "capturing" a game's completion: of several concurrent
        claimants (resignation, draw, flag, abort, abandoned game) exactly one succeeds,
        and only it should call finish_game / abort_game and broadcast game_over.
        On capture the game enters the PENDING_FINISH_KEY registry (for reconciliation) and leaves game_deadlines.

        guard(state) -> bool -- an additional condition rechecked on the fresh state
        inside the transaction (for example, that the flag has indeed fallen and the draw offer is still in force).
        final_fields(state) -> fields written with the final status, computed on that same fresh state (a flag's final
        clocks, flag_final_clocks).

        Returns the game state at the moment of capture or None if the game was already finished by
        someone else or guard is not satisfied.
        """
        game_key = self._get_key(game_id)
        await self._pay_owed_outage(game_id)     # an abandonment or a flag is judged on clocks the outage no longer holds
        async with self.redis.pipeline(transaction=True) as pipe:
            while True:
                try:
                    await pipe.watch(game_key)
                    raw = await pipe.hgetall(game_key)
                    if not raw or raw.get("status") != "in_progress":
                        await pipe.unwatch()
                        return None

                    state = _coerce_state(raw)
                    if guard is not None and not guard(state):
                        await pipe.unwatch()
                        return None

                    ended_at = self.clock.now_ms()
                    pipe.multi()
                    pipe.hset(game_key, mapping={
                        **(final_fields(state) if final_fields is not None else {}),
                        "status": status,
                        "result": result,
                        "termination": termination,
                        "ended_at": str(ended_at),
                    })
                    pipe.zadd(PENDING_FINISH_KEY, {str(game_id): ended_at})
                    pipe.zrem(GAME_DEADLINES_KEY, str(game_id))
                    await pipe.execute()
                    return state
                except WatchError:
                    continue

    async def _recover_state_from_db(self, game_id: int, viewer_id: int | None = None) -> GameState | None:
        """
        Restores the game state hash in Redis from the games table (disconnects, draw and rematch offers are not
        saved); the move list moves_uci is replayed from the stored PGN (recovered_moves_uci, task 42.13). For a
        running game it sets active_games, the check deadline and the players' links anew; for a finished one -- the
        hash lifetime, the recorded result and termination and the mark DB_RECORDED_FIELD. All of it in one WATCH/MULTI
        and only while there is no hash (task 43.11): a restoration that lost the race reads the hash that is there, and
        one whose row changed meanwhile (an abort or a finish that cleared Redis) starts again from the final row.
        Returns the state or None if the game is not in the DB or a failure occurred.

        viewer_id - the player whose action asks (owner's review of 11.12.2026): a finished game is brought back only for
        its own players, so nobody can fill Redis with old games by naming ids; None - an internal caller, any game. The
        PGN replay runs in a thread (it is CPU work), and the database connection is not held across the Redis
        WATCH/MULTI: the row is read first, and the re-check inside the transaction takes its own short session.
        """
        try:
            async with AsyncSessionLocal() as db:
                db_game = await db.get(Game, game_id)
                if not db_game:
                    return None
                if (viewer_id is not None and db_game.status != GameStatus.IN_PROGRESS
                        and int(viewer_id) not in (db_game.white_player_id, db_game.black_player_id)):
                    return None

                now_ms = self.clock.now_ms()
                # The side to move of the stored position, not the turn column: a game created before task 42.1 with
                # Black to move from its start position has turn "w" there.
                turn_str = starting_side(db_game.board_fen) if db_game.board_fen else (
                    "white" if db_game.turn in ("w", "white") else "black")
                white_time = db_game.white_time_ms if db_game.white_time_ms is not None else db_game.base_time_ms
                black_time = db_game.black_time_ms if db_game.black_time_ms is not None else db_game.base_time_ms
                # A running game is recovered only after Redis lost it - an outage on our side. The mover's clock
                # starts again now (task 35.2): the remaining time is the one last copied to the database.
                last_move = now_ms if db_game.status == GameStatus.IN_PROGRESS or db_game.last_move_at is None \
                    else db_game.last_move_at

                status_map = {
                    GameStatus.IN_PROGRESS: "in_progress",
                    GameStatus.COMPLETED: "completed",
                    GameStatus.ABORTED: "aborted",
                    GameStatus.PENDING: "pending",
                }
                status_str = status_map.get(db_game.status, "completed")

                state = {
                    "white_id": str(db_game.white_player_id),
                    "black_id": str(db_game.black_player_id),
                    "is_rated": "1" if db_game.is_rated else "0",
                    "board_fen": db_game.board_fen or STARTING_FEN,
                    "pgn": db_game.pgn or (pgn_header(db_game.initial_fen) if db_game.initial_fen else ""),
                    "state_version": str(db_game.state_version or 0),
                    "white_time_ms": str(white_time),
                    "black_time_ms": str(black_time),
                    "base_time_ms": str(db_game.base_time_ms),
                    "increment_ms": str(db_game.increment_ms),
                    "last_move_at": str(last_move),
                    "turn": turn_str,
                    "status": status_str,
                    "white_disconnected": "false",
                    "black_disconnected": "false",
                    "white_disconnect_started_at": "0",
                    "black_disconnect_started_at": "0",
                    "hourglass": "1" if db_game.hourglass else "0",
                }
                # A finished game keeps its end time (task 39.216): the post-game chat is open for a while after it
                # (game_chat_log.chat_open), and the state of a finished game is usually this restored one - the
                # regular finish clears the hash at once.
                if status_str != "in_progress" and db_game.finished_at is not None:
                    state["ended_at"] = str(int(as_utc(db_game.finished_at).timestamp() * 1000))
                # A finished game carries its recorded end and the mark that it is recorded (DB_RECORDED_FIELD).
                if status_str in ("completed", "aborted"):
                    state[DB_RECORDED_FIELD] = "1"
                    if db_game.result:
                        state["result"] = db_game.result
                    if db_game.termination:
                        state["termination"] = db_game.termination
                # The odds with a giver, so a rematch of a restored (finished) game gives them again (re-audit 12.12).
                if db_game.odds_kind and db_game.odds_giver in ("white", "black"):
                    state["odds_kind"], state["odds_giver"] = db_game.odds_kind, db_game.odds_giver
                if status_str == "in_progress":
                    # An arena game: without these fields berserk would get the increment again after restoration.
                    from src.services import arena as arena_service
                    state.update(await arena_service.game_state_fields(db, game_id))
            # The session is closed: the replay and the Redis transaction below hold no database connection.
            moves_uci = await asyncio.to_thread(recovered_moves_uci, state["board_fen"], state["pgn"],
                                                db_game.initial_fen, db_game.state_version or 0)
            if moves_uci is not None:
                state["moves_uci"] = moves_uci
            # Written only while there is no hash, in one WATCH/MULTI (task 43.11): two restorations at once (a
            # reconnect, the pinger, reconciliation after Redis was lost) and a move between them - a plain HSET of
            # the later one wrote the older database row over the move. The loser reads the hash that is there.
            key = self._get_key(game_id)
            restart = False
            async with self.redis.pipeline(transaction=True) as pipe:
                while True:
                    try:
                        await pipe.watch(key)
                        if await pipe.exists(key):
                            await pipe.unwatch()
                            break
                        # The row may have changed since it was read: an abort or a finish committed meanwhile and
                        # cleared Redis - a running snapshot written now would be a ghost game holding both players.
                        fresh = await self._stored_status(game_id)
                        if fresh != db_game.status:
                            await pipe.unwatch()
                            restart = True
                            break
                        pipe.multi()
                        pipe.hset(key, mapping=state)
                        if status_str != "in_progress":
                            # A finished game is restored for the rematch and post-game chat --
                            # without a lifetime such hashes would accumulate in Redis indefinitely.
                            pipe.expire(key, FINISHED_STATE_TTL_S)
                        else:
                            pipe.sadd("active_games", str(game_id))
                            pipe.zadd(GAME_DEADLINES_KEY, {str(game_id): next_timeout_deadline_ms(state)})
                            pipe.set(f"user:{db_game.white_player_id}:current_game", str(game_id))
                            pipe.set(f"user:{db_game.black_player_id}:current_game", str(game_id))
                        await pipe.execute()
                        break
                    except WatchError:
                        continue
            if restart:
                return await self._recover_state_from_db(game_id, viewer_id)   # once more, from the final row
            raw = await self.redis.hgetall(key)
            return _coerce_state(raw) if raw else None
        except Exception as e:
            logger.error("Failed to recover game %s from DB: %s", game_id, e)
            return None

    @staticmethod
    async def _stored_status(game_id: int) -> GameStatus | None:
        """The game's status in the database now - in a short session of its own (the re-check inside a WATCH)."""
        async with AsyncSessionLocal() as db:
            status: GameStatus | None = await db.scalar(select(Game.status).where(Game.id == game_id))
            return status

    async def set_rematch_offer(self, game_id: int, value: str) -> bool:
        """
        Writes the rematch mark ("" - none) into the game hash only while the hash exists: a finished game's state
        expires after FINISHED_STATE_TTL_S, and a late offer must not recreate it as a stub with no players. False - gone.
        """
        key = self._get_key(game_id)
        async with self.redis.pipeline(transaction=True) as pipe:
            while True:
                try:
                    await pipe.watch(key)
                    if not await pipe.hgetall(key):
                        await pipe.unwatch()
                        return False
                    pipe.multi()
                    pipe.hset(key, "rematch_offer", value)
                    await pipe.execute()
                    return True
                except WatchError:
                    continue

    async def take_rematch_offer(self, game_id: int, accepter_id: int) -> int | None:
        """
        Atomically takes the opponent's rematch offer: returns the offerer and clears the mark in one transaction, so a
        double click, two tabs or accept racing decline start at most one rematch. None - no offer from the opponent.
        """
        key = self._get_key(game_id)
        async with self.redis.pipeline(transaction=True) as pipe:
            while True:
                try:
                    await pipe.watch(key)
                    offer = str((await pipe.hgetall(key)).get("rematch_offer") or "")
                    if not (offer.isascii() and offer.isdigit()) or int(offer) == accepter_id:
                        await pipe.unwatch()
                        return None
                    pipe.multi()
                    pipe.hset(key, "rematch_offer", "")
                    await pipe.execute()
                    return int(offer)
                except WatchError:
                    continue

    async def clear_game_state(self, game_id: int) -> None:
        """
        Removes the game from Redis after the result is written: the state, the command and move logs, the "player in game"
        marks (only while they still name this game, task 43.3; with the hash already gone there
        are no players to read, and a stale mark is overwritten by the player's next game), the clock check deadline and
        the reconciliation entry (PENDING_FINISH_KEY) - every caller has recorded the game first.

        All of it is one Lua script (CLEAR_FINISHED_GAME_LUA, task 40.7): one round trip instead of about twelve (a
        read, two WATCH/MULTI compare-and-deletes, a MULTI), and atomic - the state and the entry go together, all or
        nothing. Taken apart, a failure between them (MaxConnectionsError under the load test of 01.01.2027) left the
        entry with the state gone; a read then restored the finished game and the reconciliation announced it again
        (Sentry REGENCE-API-D). A failed call leaves both, and the entry retries the cleanup (review of #1008). Under a
        burst of finishes every round trip waited for the busy event loop: the cleanup took 275 ms on average in load
        run 7.
        """
        clear = self.redis.register_script(CLEAR_FINISHED_GAME_LUA)
        await clear(keys=[self._get_key(game_id), f"game:{game_id}:commands", f"game:{game_id}:moves", "active_games",
                          GAME_DEADLINES_KEY, PENDING_FINISH_KEY],
                    args=[str(game_id)])

    async def forget_current_game(self, user_id: object, game_id: int) -> None:
        """
        Removes user:{id}:current_game only while it still names this game (task 43.3): a player already in the next
        game keeps the link to it - a plain DELETE of an old game's cleanup used to cut it, and a reconnect found no game.
        One WATCH/MULTI: compare and delete together.
        """
        if user_id in (None, ""):
            return
        await delete_if_equal(self.redis, f"user:{user_id}:current_game", str(game_id))

    async def read_finished_game(self, game_id: int) -> tuple[dict[str, str], list[JsonObject]]:
        """
        The state hash and the move telemetry of a game whose end is claimed, in one round trip (task 40.7: a pipeline
        without a transaction - both are final once the end is claimed, nothing writes them meanwhile). The telemetry
        is not deleted here: it goes after the result is committed (clear_game_state), otherwise a failed commit would
        leave the retry without moves.
        """
        pipe = self.redis.pipeline(transaction=False)
        pipe.hgetall(self._get_key(game_id))
        pipe.lrange(f"game:{game_id}:moves", 0, -1)
        state, moves_raw = await pipe.execute()
        return state, [json.loads(m) for m in moves_raw]

    @staticmethod
    def move_rows(game_id: int, telemetry: list[JsonObject]) -> list[JsonObject]:
        """
        The moves rows of a finished game from its telemetry, as values for one bulk INSERT (task 40.7: forty ORM objects
        through the unit of work cost the event loop more than the rest of the finish), keeping only the keys that are
        columns of Move: a key a newer release writes into Redis must not break an older one after a rollback (cold
        audit, task 39.19).
        """
        columns = set(Move.__table__.columns.keys()) - {"id", "game_id"}
        return [{"game_id": game_id, **{key: value for key, value in m.items() if key in columns}} for m in telemetry]

    async def _mark_finished_in_db(self, game_id: int) -> None:
        """The game result is written to the DB -- reconciliation no longer needs to complete it."""
        await self.redis.zrem(PENDING_FINISH_KEY, str(game_id))

    async def process_atomic_move(
            self,
            game_id: int,
            user_id: int,
            command_id: str,
            move_str: str,
            expected_version: int | None = None,
            client_elapsed_ms: int | None = None,
            expected_ply: int | None = None,
            client_facts: JsonObject | None = None,
    ) -> JsonObject:
        """
        Applies a player's move (_apply_move) and records its metrics in one place (task 35.17): a refusal by its
        reason, an accepted move by the lag refunded to the mover. client_facts - what the client says about the move
        (time_taken_ms, window_blurred, is_premove) for its telemetry row (move_telemetry_row).
        """
        res = await self._apply_move(game_id, user_id, command_id, move_str, expected_version, client_elapsed_ms,
                                     expected_ply, client_facts)
        if res.get("status") == "error":
            MOVES_REJECTED.labels(bounded_label(res.get("reason"))).inc()
        elif "lag_credit_ms" in res:
            LAG_REFUND_MS.observe(int(res["lag_credit_ms"]))
        return res

    async def _apply_move(
            self,
            game_id: int,
            user_id: int,
            command_id: str,
            move_str: str,
            expected_version: int | None = None,
            client_elapsed_ms: int | None = None,
            expected_ply: int | None = None,
            client_facts: JsonObject | None = None,
    ) -> JsonObject:
        """
        Atomically (WATCH/MULTI) applies a player's move: command_id repeat, version, move order, legality,
        time deduction and the lag quota, the position change, removal of the opponent's draw offer, and the move's
        telemetry row (game:{id}:moves, task 39.19) - all in one transaction, so an accepted move always has its row.
        Returns a dict with status: "success" (move accepted), "game_over" (mate, draw or flag, the game is already
        closed in Redis but not in the DB), "ignored" (a player's command repeat; an outsider is refused first) or "error"
        with a code in reason; on a player refusal the current position is put into the response.
        expected_ply -- the half-move number the client made the move from (protocol v2, task 35.9): a move made on a
        board of another half-move is refused with ply_mismatch and the current position. None -- not checked.
        client_elapsed_ms -- the move thinking time by the client's clock: the difference from the server clock is lag, which
        is returned to the player within the quota (lag_credit_ms). None -- no refund.
        """
        game_key = self._get_key(game_id)
        cmd_key = f"game:{game_id}:commands"
        moves_key = f"game:{game_id}:moves"
        await self._pay_owed_outage(game_id)

        async with self.redis.pipeline(transaction=True) as pipe:
            while True:
                try:
                    await pipe.watch(game_key, cmd_key)

                    state = await pipe.hgetall(game_key)
                    # An outsider is refused before the repeat check (audit 39.82): a command id reaches spectators in
                    # move_made, and an acknowledged repeat carries the position - a watcher kid mode swept away from a
                    # child's game must not keep reading it that way.
                    if state and user_id not in (int(state.get("white_id", 0)), int(state.get("black_id", 0))):
                        await pipe.unwatch()
                        return {"status": "error", "reason": "not_your_turn"}

                    is_processed = await pipe.sismember(cmd_key, command_id)
                    if is_processed:
                        await pipe.unwatch()
                        return {"status": "ignored", "reason": "already_processed"}

                    if not state or state.get("status") != "in_progress":
                        await pipe.unwatch()
                        return {"status": "error", "reason": "game_inactive"}

                    current_version = int(state.get("state_version", 0))
                    if expected_version is not None and int(expected_version) != current_version:
                        await pipe.unwatch()
                        return _move_rejection("version_mismatch", state)
                    if expected_ply is not None and expected_ply != fen_ply(state.get("board_fen") or ""):
                        await pipe.unwatch()
                        return _move_rejection("ply_mismatch", state)

                    turn = state.get("turn", "white")
                    white_id = int(state["white_id"])
                    black_id = int(state["black_id"])

                    is_white_turn = turn in ("white", "w")
                    expected_player_id = white_id if is_white_turn else black_id

                    if user_id != expected_player_id:
                        await pipe.unwatch()
                        return _move_rejection("not_your_turn", state)

                    now_ms = self.clock.now_ms()
                    last_move_at = int(state["last_move_at"])
                    elapsed_ms = max(0, now_ms - last_move_at)

                    mover = "white" if is_white_turn else "black"
                    # Berserk (33.3) plays without an increment.
                    increment = 0 if is_berserk(state, mover) else int(state["increment_ms"])
                    white_time = int(state["white_time_ms"])
                    black_time = int(state["black_time_ms"])

                    lag_credit = lag_credit_ms(state, mover, elapsed_ms, client_elapsed_ms)
                    lag_used = int(state.get(f"{mover}_lag_ms") or 0) + lag_credit
                    remaining_after_move = (white_time if is_white_turn else black_time) - elapsed_ms + lag_credit
                    if remaining_after_move <= 0 and int(state.get("state_version", 0)) < 2:
                        # The first moves (task 42.4): a side whose clock ran out before its first move did not show up -
                        # the game is aborted by the timeout loop (its deadline has come), never finished as a rated flag.
                        await pipe.unwatch()
                        # With the position (review of 42.4): the client takes its shown move back, then gets the abort.
                        return _move_rejection("game_inactive", state)
                    if remaining_after_move <= 0:
                        # The flag fell before the move: finish the game in the same transaction so that
                        # check_timeouts_loop or another handler does not finish it again.
                        flag_result, flag_termination = flag_outcome(
                            state.get("board_fen"), "white" if is_white_turn else "black",
                        )
                        final_clocks = flag_final_clocks(state, mover)
                        pipe.multi()
                        pipe.hset(game_key, mapping={
                            "status": "completed",
                            "result": flag_result,
                            "termination": flag_termination,
                            **final_clocks,
                            "ended_at": str(now_ms),
                        })
                        pipe.zadd(PENDING_FINISH_KEY, {str(game_id): now_ms})
                        pipe.zrem(GAME_DEADLINES_KEY, str(game_id))
                        pipe.sadd(cmd_key, command_id)
                        await pipe.execute()
                        return {
                            "status": "game_over",
                            "result": flag_result,
                            "termination": flag_termination,
                            "white_id": white_id,
                            "black_id": black_id,
                            "white_time_ms": int(final_clocks["white_time_ms"]),
                            "black_time_ms": int(final_clocks["black_time_ms"]),
                            "elapsed_ms": elapsed_ms,
                        }

                    mover_time, waiting_time = clocks_after_move(
                        white_time if is_white_turn else black_time, black_time if is_white_turn else white_time,
                        elapsed_ms - lag_credit, increment, is_hourglass(state),
                    )
                    new_white_time, new_black_time = (
                        (mover_time, waiting_time) if is_white_turn else (waiting_time, mover_time)
                    )

                    current_fen = state.get("board_fen") or STARTING_FEN
                    current_pgn = state.get("pgn") or ""

                    # The UCI move list (task 35.3) is the history for repetitions; a state from before it has none.
                    moves_uci = state.get("moves_uci")
                    is_valid, move_data = engine.process_move(
                        current_fen, move_str, current_pgn, moves_uci=None if moves_uci is None else str(moves_uci))
                    new_history = None if move_data is None else move_data["new_moves_uci"]
                    history = {} if new_history is None else {"moves_uci": new_history}
                    if not is_valid or not move_data:
                        await pipe.unwatch()
                        return _move_rejection("illegal_move", state)

                    new_version = current_version + 1
                    new_turn = "black" if is_white_turn else "white"
                    telemetry_row = move_telemetry_row(
                        user_id, move_data, move_str, elapsed_ms,
                        new_white_time if is_white_turn else new_black_time, client_facts)

                    pipe.multi()
                    pipe.rpush(moves_key, json.dumps(telemetry_row))

                    if move_data["is_game_over"]:
                        updates = {
                            "status": "completed",
                            "result": move_data["result"],
                            "termination": move_data["termination"],
                            "state_version": str(new_version),
                            "board_fen": move_data["new_fen"],
                            "pgn": move_data["new_pgn"],
                            **history,
                            "last_move_at": str(now_ms),
                            "white_time_ms": str(new_white_time),
                            "black_time_ms": str(new_black_time),
                            "ended_at": str(now_ms),
                            f"{mover}_lag_ms": str(lag_used),
                        }
                        pipe.hset(game_key, mapping=updates)
                        pipe.zadd(PENDING_FINISH_KEY, {str(game_id): now_ms})
                        pipe.zrem(GAME_DEADLINES_KEY, str(game_id))
                        pipe.sadd(cmd_key, command_id)
                        await pipe.execute()
                        return {
                            "status": "game_over",
                            "result": move_data["result"],
                            "termination": move_data["termination"],
                            "move_data": move_data,
                            "state_version": new_version,
                            "white_time_ms": new_white_time,
                            "black_time_ms": new_black_time,
                            "white_id": white_id,
                            "black_id": black_id,
                            "elapsed_ms": elapsed_ms,
                            "lag_credit_ms": lag_credit,
                            "now_ms": now_ms,
                        }

                    updates = {
                        "state_version": str(new_version),
                        "turn": new_turn,
                        "board_fen": move_data["new_fen"],
                        "pgn": move_data["new_pgn"],
                        **history,
                        "last_move_at": str(now_ms),
                        "white_time_ms": str(new_white_time),
                        "black_time_ms": str(new_black_time),
                        f"{mover}_lag_ms": str(lag_used),
                    }
                    # A draw offer stays in force until the opponent answers with a move (FIDE 9.1.2):
                    # the move of the one who was offered declines it; the offerer's own move does not.
                    draw_offer = str(state.get("draw_offer") or "")
                    if draw_offer and draw_offer != str(user_id):
                        updates["draw_offer"] = ""

                    pipe.hset(game_key, mapping=updates)
                    pipe.zadd(GAME_DEADLINES_KEY, {str(game_id): next_timeout_deadline_ms({**state, **updates})})
                    pipe.sadd(cmd_key, command_id)
                    pipe.expire(cmd_key, 86400)

                    await pipe.execute()

                    return {
                        "status": "success",
                        "move_data": move_data,
                        "state_version": new_version,
                        "turn": new_turn,
                        "white_time_ms": new_white_time,
                        "black_time_ms": new_black_time,
                        "white_id": white_id,
                        "black_id": black_id,
                        "elapsed_ms": elapsed_ms,
                        "lag_credit_ms": lag_credit,
                        "now_ms": now_ms,
                    }

                except WatchError:
                    continue

    async def apply_berserk(self, game_id: int, user_id: int) -> JsonObject:
        """
        "Berserk" (33.3): before their first move a player of an arena game keeps half the base time and
        gives up the increment (for a win the arena gives an extra point -- src/services/arena.py). Atomic (WATCH/MULTI):
        a move made at the same moment either precedes berserk (then a refusal) or sees the new clocks already.

        Returns {"status": "ok", "color", "state"} with the fresh state or {"status": "error", "code"};
        a repeated berserk -- {"status": "ignored", "color", "state"} (the arena re-checks its own mark, task 39.207).
        """
        game_key = self._get_key(game_id)
        async with self.redis.pipeline(transaction=True) as pipe:
            while True:
                try:
                    await pipe.watch(game_key)
                    raw = await pipe.hgetall(game_key)
                    if not raw or raw.get("status") != "in_progress":
                        await pipe.unwatch()
                        return {"status": "error", "code": "game_not_in_progress"}
                    state = _coerce_state(raw)
                    if user_id not in (state["white_id"], state["black_id"]) or state.get("berserk_allowed") != "1":
                        await pipe.unwatch()
                        return {"status": "error", "code": "berserk_unavailable"}
                    color = "white" if user_id == state["white_id"] else "black"
                    if is_berserk(state, color):
                        await pipe.unwatch()
                        return {"status": "ignored", "color": color, "state": state}
                    now_ms = self.clock.now_ms()
                    half = int(state["base_time_ms"]) // 2
                    updates = {f"{color}_time_ms": str(half), f"{color}_berserk": "1"}
                    fresh = {**state, f"{color}_time_ms": half, f"{color}_berserk": "1"}
                    # Before one's own first move: the side that moved first has made none at version 0, the other
                    # none up to version 1 - whichever side started (task 42.1: a game from a position may start
                    # with Black).
                    moved = moves_made_by(state, color) > 0
                    if moved or live_clock_ms(fresh, color, now_ms) <= 0:
                        await pipe.unwatch()
                        return {"status": "error", "code": "berserk_too_late"}
                    pipe.multi()
                    pipe.hset(game_key, mapping=updates)
                    pipe.zadd(GAME_DEADLINES_KEY, {str(game_id): next_timeout_deadline_ms(fresh)})
                    await pipe.execute()
                    return {"status": "ok", "color": color, "state": fresh}
                except WatchError:
                    continue

    async def write_db_copies(self, db: AsyncSession, copies: dict[int, JsonObject]) -> set[int]:
        """
        Copies the state after a move of each game (position, move record, version, move order, clocks) into the games
        table in one transaction: from it a game is restored if it disappears from Redis. By the rules of every copy
        (_write_db_copy): the row is locked, and a row that holds a newer state_version or a finished game is left alone
        (the finish wrote the final state). The updates go as one executemany statement: four round trips for the whole
        batch instead of four per move (task 40.7).

        A row someone else holds is skipped, not waited for (SKIP LOCKED; review of #1954): a batch holding the rows of
        up to DB_COPY_BATCH_MAX games while it waited for one - a finish holding its game row - would hold up every other
        finish among them, and could join a lock cycle the single-row copy never could. The lock is FOR NO KEY UPDATE, as
        finish_game takes on users: an insert of a row that refers to the game (FOR KEY SHARE) does not conflict with it.
        Returns the ids skipped for a lock; the caller queues them again - a row a finish held is finished by then and
        is left alone.
        """
        rows = (await db.execute(
            select(Game.id, Game.status, Game.state_version)
            .where(Game.id.in_(sorted(copies))).order_by(Game.id)
            .with_for_update(skip_locked=True, key_share=True))).all()
        locked_out = set(copies) - {row[0] for row in rows}
        existing = set((await db.execute(select(Game.id).where(Game.id.in_(sorted(locked_out))))).scalars()) \
            if locked_out else set()
        params = []
        for game_id, status, row_version in rows:
            res = copies[game_id]
            version = res.get("state_version")
            if status in (GameStatus.COMPLETED, GameStatus.ABORTED):
                continue
            if version is not None and (row_version or 0) > int(version):
                continue
            move_data = res.get("move_data") or {}
            turn = res.get("turn")
            params.append({
                "b_id": game_id, "b_fen": move_data.get("new_fen"), "b_pgn": move_data.get("new_pgn"),
                "b_version": None if version is None else int(version),
                "b_turn": None if turn is None else ("w" if turn in ("white", "w") else "b"),
                **{f"b_{name}": None if res.get(name) is None else int(res[name])
                   for name in ("white_time_ms", "black_time_ms")},
                "b_last_move_at": None if res.get("now_ms") is None else int(res["now_ms"]),
            })
        if params:
            table = cast(Table, Game.__table__)
            # A field the copy does not carry keeps the row's value (None - leave as is, as _write_db_copy does).
            await db.execute(update(table).where(table.c.id == bindparam("b_id")).values(
                board_fen=func.coalesce(bindparam("b_fen", type_=table.c.board_fen.type), table.c.board_fen),
                pgn=func.coalesce(bindparam("b_pgn", type_=table.c.pgn.type), table.c.pgn),
                state_version=func.coalesce(bindparam("b_version", type_=table.c.state_version.type),
                                            table.c.state_version),
                turn=func.coalesce(bindparam("b_turn", type_=table.c.turn.type), table.c.turn),
                white_time_ms=func.coalesce(bindparam("b_white_time_ms", type_=table.c.white_time_ms.type),
                                            table.c.white_time_ms),
                black_time_ms=func.coalesce(bindparam("b_black_time_ms", type_=table.c.black_time_ms.type),
                                            table.c.black_time_ms),
                last_move_at=func.coalesce(bindparam("b_last_move_at", type_=table.c.last_move_at.type),
                                           table.c.last_move_at),
            ), params)
        await db.commit()
        # A game with no row at all is not retried (nothing to copy into), only one whose row was held.
        return existing

    async def queue_db_copy(self, game_id: int, res: JsonObject) -> None:
        """
        The games-table copy after an applied move (write_db_copies), written behind the move (task 40.7): the move is
        durable in Redis already (ADR-001), and the copy held the player's socket loop - their next message - while it
        waited for a database connection; the load test of 01.01.2027 saw the pool at its ceiling while 200 games
        finished. The process's one copy task gathers the copies for DB_COPY_BATCH_WINDOW_S and writes the newest copy of
        every game in one statement (load run 10: a statement per move was the largest share of the loop's socket
        writes); a copy that a newer one of the same game replaced while it waited is skipped (the newer one holds all it
        had, and an older version never overwrites a newer one anyway). A failed write queues its games for the catch-up
        (mark_db_sync_pending), as before. Returns at once (with followups_inline - the test default - after the write,
        without the window). The copies still waiting at shutdown are written with the follow-ups (settle_followups); a
        process killed before a copy is written leaves the games row behind Redis, as a kill between the broadcast and
        the copy always did - the state in Redis is the game.
        """
        queued = self._db_copy_latest.get(game_id)
        if queued is not None:
            DB_COPIES_SUPERSEDED.inc()
        # Two moves of one game can reach here in either order (two sockets): the newer version stays queued. The time
        # kept is the oldest unwritten state's, so regence_db_copy_seconds shows how long the row lagged, not the wait
        # of the copy that replaced it.
        if queued is None or int(res.get("state_version") or 0) >= int(queued[0].get("state_version") or 0):
            self._db_copy_latest[game_id] = (res, queued[1] if queued is not None else time.perf_counter())
        if self._db_copy_task_on:
            return
        self._db_copy_task_on = True
        await self._in_background(self._write_queued_db_copies(), f"{DB_COPY_TASK_PREFIX}batch")

    async def _write_queued_db_copies(self) -> None:
        """
        The process's copy task (queue_db_copy): after each window writes the newest queued copies, at most
        DB_COPY_BATCH_MAX games a statement, until none is left. Cancelled (a shutdown whose settle_followups ran out of
        time, src/main.py), it queues every game still owed a copy for the catch-up first - the catch-up copies the state
        from Redis, so the batch in flight and the copies queued behind it are not lost.
        """
        try:
            backlog = False
            while self._db_copy_latest:
                if not self.followups_inline and not backlog:
                    await asyncio.sleep(DB_COPY_BATCH_WINDOW_S)
                batch = {}
                for game_id in list(self._db_copy_latest)[:DB_COPY_BATCH_MAX]:
                    batch[game_id] = self._db_copy_latest.pop(game_id)
                self._db_copy_running = set(batch)
                held = await self._write_copy_batch({game_id: res for game_id, (res, _) in batch.items()})
                written_at = time.perf_counter()
                for game_id, (res, queued_at) in batch.items():
                    if game_id not in held:
                        DB_COPY_SECONDS.observe(written_at - queued_at)
                    elif game_id not in self._db_copy_latest:
                        # Its row was held (a finish, a berserk copy): queued again for the next batch, unless a
                        # newer copy of the game came meanwhile - that one carries all this one had.
                        self._db_copy_latest[game_id] = (res, queued_at)
                self._db_copy_running = set()
                # A backlog beyond one batch is written at once, not after another window.
                backlog = len(batch) == DB_COPY_BATCH_MAX
        except asyncio.CancelledError:
            owed = set(self._db_copy_latest) | self._db_copy_running
            self._db_copy_latest.clear()
            try:
                await asyncio.shield(self.mark_db_sync_pending(*owed))
            except Exception:
                logger.exception("Could not queue games %s for the database catch-up at a cancelled copy", sorted(owed))
            raise
        finally:
            self._db_copy_running = set()
            self._db_copy_task_on = False

    async def _write_copy_batch(self, copies: dict[int, JsonObject]) -> set[int]:
        """
        One batch in its own short session; returns the games whose row was held (to write again). A failure is logged
        and its games queued for the catch-up.
        """
        try:
            async with AsyncSessionLocal() as db:
                return (await self.write_db_copies(db, copies)) or set()
        except Exception:
            logger.exception("Could not copy games %s to the database after their moves; queued for catch-up",
                             sorted(copies))
            try:
                await self.mark_db_sync_pending(*copies)
            except Exception:
                logger.exception("Could not queue games %s for the database catch-up", sorted(copies))
            return set()

    async def copy_clock_to_db(self, db: AsyncSession, game_id: int, state: JsonObject) -> bool:
        """
        A clock change outside a move (berserk, task 42.17) into the games row, by the rules of every copy: under the
        row lock, and only while the row holds no newer state_version - a move copied meanwhile already carries it.
        """
        return await self._write_db_copy(db, game_id, {
            "state_version": state.get("state_version"),
            "white_time_ms": state.get("white_time_ms"),
            "black_time_ms": state.get("black_time_ms"),
        })

    @staticmethod
    async def _write_db_copy(db: AsyncSession, game_id: int, fields: JsonObject) -> bool:
        """
        Writes the given state fields (None - leave as is) into the games row under a row lock, unless the row already
        holds a newer state_version or the game is finished there; the same version is written again (the berserk copy of
        the clock, copy_clock_to_db, writes at the current version). True - the row holds the version now.
        """
        db_game = await db.get(Game, game_id, with_for_update=True, populate_existing=True)
        if not db_game:
            return False
        version = fields.get("state_version")
        if db_game.status in (GameStatus.COMPLETED, GameStatus.ABORTED):
            await db.rollback()
            return True  # finish_game wrote the final state; nothing older may replace it
        if version is not None and (db_game.state_version or 0) > int(version):
            await db.rollback()
            return True
        if fields.get("board_fen") is not None:
            db_game.board_fen = fields["board_fen"]
        if fields.get("pgn") is not None:
            db_game.pgn = fields["pgn"]
        if version is not None:
            db_game.state_version = int(version)
        if fields.get("turn") is not None:
            db_game.turn = "w" if fields["turn"] in ("white", "w") else "b"
        for name in ("white_time_ms", "black_time_ms", "last_move_at"):
            if fields.get(name) is not None:
                setattr(db_game, name, int(fields[name]))
        await db.commit()
        return True

    async def mark_db_sync_pending(self, *game_ids: int, now_ms: int | None = None) -> None:
        """Failed copies after moves: the games wait for the catch-up (each one's first failure time is kept)."""
        if not game_ids:
            return
        DB_SYNC_FAILURES.inc(len(game_ids))
        now_ms = self.clock.now_ms() if now_ms is None else now_ms
        await self.redis.zadd(DB_SYNC_PENDING_KEY, {str(game_id): now_ms for game_id in game_ids}, nx=True)

    async def sync_pending_games(self) -> int:
        """
        Catches up the games-table copies of games in DB_SYNC_PENDING_KEY from their Redis state (no more than
        DB_SYNC_BATCH per call). A game stays in the set while the copy fails; returns how many games left it.
        """
        pending = await self.redis.zrange(DB_SYNC_PENDING_KEY, 0, DB_SYNC_BATCH - 1)
        synced = 0
        for game_id_str in pending:
            try:
                if await self._sync_pending_game(game_id_str):
                    synced += 1
            except Exception:
                logger.exception("Catching up the database copy of game %s failed; will retry", game_id_str)
        DB_SYNC_PENDING.set(await self.redis.zcard(DB_SYNC_PENDING_KEY))
        return synced

    async def _sync_pending_game(self, game_id_str: str) -> bool:
        """One lagging game: Redis state -> games row; the set entry is removed only if Redis has not moved on meanwhile."""
        try:
            game_id = int(game_id_str)
        except (TypeError, ValueError):
            logger.error("Removing malformed id %r from %s", game_id_str, DB_SYNC_PENDING_KEY)
            await self.redis.zrem(DB_SYNC_PENDING_KEY, game_id_str)
            return False
        raw = await self.redis.hgetall(self._get_key(game_id))
        if not raw:
            # Nothing left to copy (the game finished and was cleared, or Redis lost it - then the set was lost too).
            await self.redis.zrem(DB_SYNC_PENDING_KEY, game_id_str)
            return True
        state = _coerce_state(raw)
        version = int(state.get("state_version") or 0)
        async with AsyncSessionLocal() as db:
            await self._write_db_copy(db, game_id, {
                "board_fen": state.get("board_fen"),
                "pgn": state.get("pgn"),
                "state_version": version,
                "turn": state.get("turn"),
                "white_time_ms": state.get("white_time_ms"),
                "black_time_ms": state.get("black_time_ms"),
                "last_move_at": state.get("last_move_at"),
            })
        return await self._clear_db_sync_pending(game_id, version)

    async def _clear_db_sync_pending(self, game_id: int, synced_version: int) -> bool:
        """Removes the set entry only if the game's Redis version is still the one just copied (WATCH)."""
        async with self.redis.pipeline() as pipe:
            try:
                await pipe.watch(self._get_key(game_id))
                current = await pipe.hget(self._get_key(game_id), "state_version")
                if current is not None and int(current) != synced_version:
                    return False  # a newer move arrived; the next pass copies it
                pipe.multi()
                pipe.zrem(DB_SYNC_PENDING_KEY, str(game_id))
                await pipe.execute()
                return True
            except WatchError:
                return False

    async def compensate_outage(self, wait: bool = True, notifier: GameNotifier | None = None) -> int:
        """
        Task 35.2: if the heartbeat is OUTAGE_MIN_MS or more behind now, the server was down (or the clock jumped forward):
        every running game's clock fields move forward by the gap, so nobody loses time to it. Then the heartbeat is
        written. One process at a time (OUTAGE_LOCK_KEY); the lock is taken under WATCH on the heartbeat, and a gap found
        is recorded in OUTAGE_PENDING_KEY in that same transaction (task 39.208), so no other write can hide it. A process
        that finds the lock taken:
        - wait (the start-up check) - waits until it is released, so it never serves moves before the clocks are fixed;
        - otherwise (a beat of heartbeat_loop) - only writes the heartbeat and goes on: the holder has already recorded the
          gap, and a lock left behind by a Redis drop inside the critical section (it lives OUTAGE_LOCK_TTL_MS) must not
          stop every beat and turn its own lifetime into a false outage (task 39.39).
        The holder pays every recorded outage, oldest first, and removes each once its pass went over every game: a
        holder that died or lost Redis mid-pass leaves the rest to the next one, which moves the games still behind by that
        outage alone (each game records up to when it was moved, OUTAGE_COMPENSATED_TO_FIELD, task 39.53 - never twice).
        With a notifier, both players and the spectators of every shifted game get a clock_sync event once the lock is
        released (task 42.17): the screens kept counting down through the outage, and a shift changes no state_version,
        so nothing else would correct them before the next move. The sends run in the background (settle_followups
        awaits them), so they never delay a beat; a failed send is logged and changes nothing.
        A game moved in a cut-short pass gets no clock_sync (the pass raised before the sends); its next move corrects it.
        Returns the compensated time in ms (0 - none).
        """
        now_ms = self.clock.now_ms()
        token = f"{WORKER_ID}:{now_ms}"
        acquired = await self._take_outage_lock(token, now_ms)
        if not acquired:
            if not wait:
                await self.redis.set(HEARTBEAT_KEY, now_ms)
                self._outage_owed = bool(await self.redis.llen(OUTAGE_PENDING_KEY))
                return 0
            for _ in range(int(OUTAGE_LOCK_TTL_MS / 1000 / OUTAGE_LOCK_POLL_S)):
                if not await self.redis.exists(OUTAGE_LOCK_KEY):
                    break
                await asyncio.sleep(OUTAGE_LOCK_POLL_S)
            # Once more after the wait (task 39.208): a holder that died left what it owed, and a start must not serve
            # moves before it is paid.
            return await self.compensate_outage(wait=False, notifier=notifier)
        compensated = 0
        shifted: dict[int, GameState] = {}
        try:
            owed = await self.redis.lrange(OUTAGE_PENDING_KEY, 0, -1)
            # The holder's own moves pay their game's share first while its pass runs (task 39.208): its earlier beats
            # may all have failed (Redis was gone), so nothing else told this process.
            self._outage_owed = self._outage_owed or bool(owed)
            for entry in owed:
                since_ms, until_ms = _owed_outage(entry)
                game_ids = await self.redis.smembers("active_games")
                moved = 0
                for game_id_str in game_ids:
                    try:
                        state = await self._shift_game_clock(int(game_id_str), since_ms, until_ms)
                    except REDIS_GONE_ERRORS:
                        raise                # owed still, no heartbeat: the next beat moves the games left behind
                    except Exception:
                        logger.exception("Could not compensate the outage for game %s; skipped", game_id_str)
                        continue
                    if state is not None:
                        shifted[int(game_id_str)] = state
                        moved += 1
                await self.redis.lrem(OUTAGE_PENDING_KEY, 1, entry)
                compensated += until_ms - since_ms
                logger.warning("Server outage of %s ms: clocks of %s of %s running games moved forward",
                               until_ms - since_ms, moved, len(game_ids))
            self._outage_owed = bool(await self.redis.llen(OUTAGE_PENDING_KEY))
            # The time now, not at the start: the pass itself was served time, and a stale beat would read as an outage.
            await self.redis.set(HEARTBEAT_KEY, self.clock.now_ms())
        finally:
            # Only our own lock (task 51.6): one that expired and was taken by another process between a GET and a DELETE
            # would have been removed, letting a third one shift the clocks twice.
            await delete_if_equal(self.redis, OUTAGE_LOCK_KEY, token)
        if notifier is not None and shifted:
            # In the background, kept with the follow-ups (awaited at shutdown): a slow socket must never delay the next
            # beat - a beat later than OUTAGE_MIN_MS would read as a new outage and shift the clocks again (task 39.39).
            task = asyncio.create_task(self._send_clock_sync(notifier, list(shifted.items())), name="clock_sync")
            self._followups.add(task)
            task.add_done_callback(self._followups.discard)
        return compensated

    async def _pay_owed_outage(self, game_id: int, *, check: bool = False) -> None:
        """
        Moves one game's clocks for every outage still owed (task 39.208), before a move or a timeout judges them: a
        holder that died mid-pass leaves the games it never reached to the next holder, and until then a move would
        charge the outage to the mover and the timeout pass would flag them. Idempotent - each game's mark says how far it
        was moved. Skipped when this process saw nothing owed at its last beat, unless check (the timeout pass reads the
        list itself: flagging a game is final).
        """
        if not (check or self._outage_owed):
            return
        for entry in await self.redis.lrange(OUTAGE_PENDING_KEY, 0, -1):
            since_ms, until_ms = _owed_outage(entry)
            await self._shift_game_clock(game_id, since_ms, until_ms)

    async def _take_outage_lock(self, token: str, now_ms: int) -> bool:
        """
        Takes the compensation lock unless another process holds it; under WATCH on the heartbeat, so a gap it shows is
        recorded as owed (OUTAGE_PENDING_KEY) in the same transaction as the lock - nothing written in between can hide
        it, and a holder that dies after this leaves it to the next one (task 39.208). Whether the lock was taken.
        """
        async with self.redis.pipeline(transaction=True) as pipe:
            while True:
                try:
                    await pipe.watch(OUTAGE_LOCK_KEY, HEARTBEAT_KEY, OUTAGE_PENDING_KEY)
                    if await pipe.exists(OUTAGE_LOCK_KEY):
                        await pipe.unwatch()
                        return False
                    last = await pipe.get(HEARTBEAT_KEY)
                    owed = await pipe.lindex(OUTAGE_PENDING_KEY, -1)
                    # A gap starts no earlier than the end of the last outage still owed: a pass cut short before it wrote
                    # the heartbeat left the heartbeat at that outage's start, and the time is owed once. An end ahead of
                    # now is left by a wall clock stepped back: it says nothing about this gap.
                    owed_until = _owed_outage(owed)[1] if owed else 0
                    since = (max(int(last), owed_until if owed_until <= now_ms else 0)
                             if last is not None else None)
                    pipe.multi()
                    pipe.set(OUTAGE_LOCK_KEY, token, px=OUTAGE_LOCK_TTL_MS)
                    if since is not None and now_ms - since >= OUTAGE_MIN_MS:
                        pipe.rpush(OUTAGE_PENDING_KEY, f"{since}:{now_ms}")
                    await pipe.execute()
                    return True
                except WatchError:
                    continue

    async def _send_clock_sync(self, notifier: GameNotifier, shifted: list[tuple[int, GameState]]) -> None:
        """The clock_sync event of every shifted game to both players and its spectators; a failed send is only logged."""
        now_ms = self.clock.now_ms()
        for game_id, state in shifted:
            event = clock_sync_event(game_id, state, now_ms)
            try:
                for user_id in (int(state["white_id"]), int(state["black_id"])):
                    await notifier.send_personal_message(event, user_id)
                await notifier.broadcast_to_spectators(game_id, event)
            except Exception:
                logger.exception("Could not send the compensated clocks of game %s", game_id)

    async def _shift_game_clock(self, game_id: int, since_ms: int, until_ms: int) -> GameState | None:
        """
        Moves the clock timestamps of one running game forward by the owed outage since_ms .. until_ms
        and re-plans its deadline (WATCH/MULTI). Each moment moves only by the part of the outage after it and after the
        game's mark (OUTAGE_COMPENSATED_TO_FIELD: an earlier pass already moved it up to there, task 39.53): a game
        already moved is never moved twice, and a clock started after the outage (a move served while a dead holder's
        lock was still alive, task 39.208) is not moved at all. Returns the shifted state, or None when the game is not
        running or has nothing left to move.
        """
        key = self._get_key(game_id)
        async with self.redis.pipeline() as pipe:
            while True:
                try:
                    await pipe.watch(key)
                    raw = await pipe.hgetall(key)
                    if not raw or raw.get("status") != "in_progress":
                        return None
                    done = int(raw.get(OUTAGE_COMPENSATED_TO_FIELD) or 0)
                    # A mark ahead of now is left by a wall clock stepped back (NTP): it says nothing about this outage.
                    # One between this outage's end and now is a later outage already paid: nothing is left of this one.
                    start_ms = max(since_ms, done) if done <= self.clock.now_ms() else since_ms
                    shifted = {
                        name: str(int(raw[name]) + until_ms - max(start_ms, int(raw[name])))
                        for name in CLOCK_TIMESTAMP_FIELDS
                        if 0 < int(raw.get(name) or 0) < until_ms and start_ms < until_ms
                    }
                    if not shifted:
                        return None
                    shifted[OUTAGE_COMPENSATED_TO_FIELD] = str(until_ms)
                    pipe.multi()
                    pipe.hset(key, mapping=shifted)
                    pipe.zadd(GAME_DEADLINES_KEY, {str(game_id): next_timeout_deadline_ms({**raw, **shifted})})
                    await pipe.execute()
                    return _coerce_state({**raw, **shifted})
                except WatchError:
                    continue

    async def check_redis_durability(self) -> bool:
        """
        Startup check (task 35.1): in production Redis must write every change to disk before replying
        (REQUIRED_REDIS_PERSISTENCE), otherwise an acknowledged move can be lost in a crash. A mismatch is logged as an
        error (the server still starts: refusing to serve would hurt players more); False - the setting is not as required
        or cannot be read (managed Redis may forbid CONFIG).
        """
        try:
            actual = {key: (await self.redis.config_get(key)).get(key) for key in REQUIRED_REDIS_PERSISTENCE}
        except Exception:
            logger.warning("Could not read the Redis persistence settings (CONFIG GET); move durability is unverified")
            return False
        if actual != REQUIRED_REDIS_PERSISTENCE:
            log = logger.error if settings.is_production else logger.info
            log("Redis persistence is %s, required %s: an acknowledged move can be lost in a crash",
                actual, REQUIRED_REDIS_PERSISTENCE)
            return False
        return True

    async def check_redis_memory_cap(self) -> bool:
        """
        Startup check (review of 11.12.2026): production Redis has a memory cap (maxmemory > 0) and evicts nothing
        (REQUIRED_REDIS_EVICTION_POLICY) - without a cap the kernel kills the container at its limit, with an evicting
        policy a game state could vanish. A mismatch is logged as an error in production; the server still starts.
        """
        try:
            cap = int((await self.redis.config_get("maxmemory")).get("maxmemory", 0))
            policy = (await self.redis.config_get("maxmemory-policy")).get("maxmemory-policy")
        except Exception:
            logger.warning("Could not read the Redis memory settings (CONFIG GET); the memory cap is unverified")
            return False
        if cap <= 0 or policy != REQUIRED_REDIS_EVICTION_POLICY:
            log = logger.error if settings.is_production else logger.info
            log("Redis maxmemory is %s with policy %s, required a cap (> 0) with %s: without a cap the kernel kills "
                "Redis at the container limit, an evicting policy can drop a game state", cap, policy,
                REQUIRED_REDIS_EVICTION_POLICY)
            return False
        return True

    async def finish_game(self, db: AsyncSession, game_id: int, result: str, termination: str,
                          final_pgn: str | None = None) -> JsonObject:
        """
        Records the result and runs the follow-up work at once (finish_game_deferred + its follow-up). Used by tests
        and by any caller that broadcasts nothing itself; a caller that broadcasts the result uses finish_game_deferred.
        """
        updates, followup = await self.finish_game_deferred(db, game_id, result, termination, final_pgn)
        await followup()
        return updates

    async def finish_game_deferred(self, db: AsyncSession, game_id: int, result: str, termination: str,
                                   final_pgn: str | None = None) -> tuple[JsonObject, Callable[[], Awaitable[None]]]:
        """
        Records the result (_record_finish) and returns it with the follow-up work still to run: the anti-cheat
        assessment, the next Swiss round and queuing the analysis (_after_finish, in its own session). A caller that
        broadcasts the result sends the last move and game_over FIRST and only then calls the follow-up (task 39.11):
        the opponent must not wait seconds to see the mate while the clock runs, and the next round's match_found must
        not arrive before game_over. The follow-up starts the work in the background and returns at once (task 43.13,
        P2-05): run in the socket's message loop, it held the player's next messages - pong included - behind it.
        Counts a failed record (task 35.17): the transaction with the result and the ratings rolled back, the game stays
        in games:pending_finish and the reconciliation retries it.
        """
        try:
            updates = await self._record_finish(db, game_id, result, termination, final_pgn)
        except Exception as exc:
            GAME_RECORD_FAILURES.labels("constraint" if isinstance(exc, IntegrityError) else "error").inc()
            raise
        rated = bool(updates.pop("_rated", False))
        recorded = bool(updates.pop("_recorded", False))

        async def followup() -> None:
            # Only for a result recorded now: a repeated call (a game already recorded, or none) has nothing to follow.
            if not recorded:
                return
            await self._in_background(self._after_finish(game_id, rated), f"followup:{game_id}")
        return updates, followup

    async def _in_background(self, work: Coroutine[Any, Any, None], name: str) -> None:
        """
        Starts work as a background task kept in _followups (awaited at shutdown by settle_followups) and returns at once;
        with followups_inline (the test default) awaits it here instead. The work logs its own failures.
        """
        if self.followups_inline:
            await work
            return
        task = asyncio.create_task(work, name=name)
        self._followups.add(task)
        task.add_done_callback(self._followups.discard)
        task.add_done_callback(_log_task_failure)

    @staticmethod
    async def _deliver_game_over(manager: GameNotifier | None, game_id: int, player_ids: tuple[int, int],
                                 payload: JsonObject, then: Callable[[], Awaitable[None]]) -> None:
        """
        game_over to both players at once and then to the spectators; after it `then` - the follow-up that must come after
        game_over, such as the next Swiss round (task 39.11) - even if a send failed. The two sends run together (task
        39.105): a stuck tab holds a send up to WS_SEND_TIMEOUT_S, and it used to hold the other player's game_over behind
        it. A failed send is logged - the result is already recorded. Without a connection manager only `then` runs.
        """
        try:
            if manager is not None:
                sends = await asyncio.gather(*(manager.send_personal_message(payload, uid) for uid in player_ids),
                                             return_exceptions=True)
                for uid, outcome in zip(player_ids, sends, strict=True):
                    if isinstance(outcome, BaseException):
                        logger.error("game_over of game %s to player %s failed: %s", game_id, uid, outcome)
                if hasattr(manager, "broadcast_to_spectators"):
                    await manager.broadcast_to_spectators(game_id, payload)
        except Exception:
            logger.exception("game_over of game %s to its spectators failed", game_id)
        finally:
            await then()

    async def settle_followups(self) -> None:
        """Waits for the post-game follow-ups and clock_sync sends still running (a shutdown, tests)."""
        while self._followups:
            await asyncio.gather(*list(self._followups), return_exceptions=True)

    async def _after_finish(self, game_id: int, rated: bool) -> None:
        """
        The work that may wait until the result is broadcast: the team league's standing and the telemetry anti-cheat
        (rated games), the next Swiss round (17.2) and queuing the analysis. Its own session: the caller's one is
        released before network I/O. Each step is logged and skipped on failure - the result is already recorded (a
        background task must never fail silently, task 43.13).
        """
        from src.services import arena as arena_service
        if rated:
            # After the commit, so the raised version never hides this game (TD-36). Its own short session: a failed
            # read cannot leave the steps below in a broken transaction.
            try:
                async with AsyncSessionLocal() as league_db:
                    await league.note_game_finished(league_db, game_id)
            except Exception as league_err:
                logger.error("League standing refresh failed after game %s: %s", game_id, league_err)
        async with AsyncSessionLocal() as db:
            if rated:
                try:
                    await evaluate_game_telemetry(db, game_id)
                except Exception as ac_err:
                    logger.error("Telemetry anti-cheat evaluation failed for game %s: %s", game_id, ac_err)
            # A Swiss between humans (17.2): the next round -- when the players are already free.
            try:
                await arena_service.advance_after_game(db, game_id)
            except Exception as arena_err:
                logger.error("Arena round advance failed after game %s: %s", game_id, arena_err)
        # We do not wait for the broker: publishing runs in a thread.
        try:
            schedule_game_analysis_in_background(game_id)
        except Exception as analysis_err:
            logger.error("Scheduling the analysis failed after game %s: %s", game_id, analysis_err)

    @staticmethod
    async def _after_abort(game_id: int) -> None:
        """
        The next Swiss or match round after an aborted game (task 42.14): a first-move no-show in the round's last game
        used to leave the round standing until somebody opened the arena page. Called after game_over is broadcast and
        the players are free, in its own session, like _after_finish; a failure is logged - the abort is recorded.
        """
        from src.services import arena as arena_service
        try:
            async with AsyncSessionLocal() as db:
                await arena_service.advance_after_game(db, game_id)
        except Exception as arena_err:
            logger.error("Arena round advance failed after aborted game %s: %s", game_id, arena_err)

    def _finish_time(self) -> datetime.datetime:
        """games.finished_at by the injected clock, not the machine's or the database's (task 39.46): naive when the
        column has no time zone (SQLite in tests)."""
        now_utc = clock_datetime(self.clock)
        return now_utc if getattr(Game.__table__.c.finished_at.type, "timezone", False) else now_utc.replace(tzinfo=None)

    async def _record_finish(self, db: AsyncSession, game_id: int, result: str, termination: str,
                             final_pgn: str | None = None) -> JsonObject:
        """
        Records the game result in the DB: ratings by time-control category (if the game is rated), moves with telemetry,
        PGN, ECO, product events, arena points, then the Redis cleanup (after the commit; its failure is logged, never
        raised - the result is recorded). The anti-cheat assessment, the next Swiss round
        and queuing the analysis are not here: they run after the broadcast (finish_game_deferred, _after_finish).
        Returns the changes and the players' new ratings (for an already recorded game -- only the changes).

        Call only after a successful claim_game_end (or from the game_over branch of process_atomic_move,
        which captures completion in its own transaction). Additionally, in case of a race between
        processes or loss of the Redis state, the game and player rows are locked
        (SELECT ... FOR UPDATE) and re-read from the DB bypassing the session's identity map, so
        a repeated call will not credit the rating a second time. The locks hold no network I/O and no heavy CPU work
        on the event loop (task 42.15): the Redis state and the telemetry are read before the first lock, and the opening
        code and the replay of the game for its PGN run in a worker thread (task 40.7). Each step of a recorded finish is
        timed into regence_game_finish_phase_seconds (task 40.7), phases FINISH_PHASES.

        The (result, termination) pair is checked against the outcome registry first (task 35.3): a pair it does not
        allow is a programming error and raises InvalidOutcome before anything is written (the database CHECK is the
        second line). A legacy code such as "agreement" left in a Redis state is written as its registry code.
        """
        reason = validate_outcome(result, termination)
        # Each step of a recorded finish is timed (task 40.7, regence_game_finish_phase_seconds), so a load test names the
        # step a slow finish waits in; reported at the end, so a finish that records nothing (no row, already recorded) or
        # fails is not timed.
        phases = PhaseTimer(GAME_FINISH_PHASE_SECONDS)
        # Redis first, before any row lock (task 42.15): the state and the telemetry are final once the end is claimed,
        # and network I/O must not run while the game and both players are locked (bug class 3).
        state, moves_telemetry = await self.read_finished_game(game_id)
        phases.lap("redis_read")
        db_game = await db.get(Game, game_id, with_for_update=True, populate_existing=True)
        phases.lap("game_lock")
        if not db_game:
            # Nothing can ever record this result (task 39.216): the game's row was never committed. Its pending entry
            # goes now - left, every reconciliation pass "finished" it again and re-sent game_over, forever - and its
            # state lives on only FINISHED_STATE_TTL_S, like a finished game restored from the database.
            logger.error("Game %s finished in Redis has no row in the database; its pending finish is dropped", game_id)
            await self._mark_finished_in_db(game_id)
            await self.redis.expire(self._get_key(game_id), FINISHED_STATE_TTL_S)
            return {}

        if db_game.status in (GameStatus.COMPLETED, GameStatus.ABORTED):
            await db.commit()  # release the lock
            # The result is already recorded (a repeated call or reconciliation after a failure between the commit and
            # the Redis cleanup) -- it is enough to remove the leftover state and its entry (clear_game_state).
            await self.clear_game_state(game_id)
            return {
                "white_delta": db_game.white_rating_delta or 0,
                "black_delta": db_game.black_rating_delta or 0
            }

        # We lock the players in a fixed order (by id) so that games of one player finishing in parallel
        # do not lose a rating update and do not deadlock. FOR NO KEY UPDATE (as the cheater ledger): rows that only
        # reference a player (awards, notifications) do not wait for it (task 39.111).
        locked_users: dict[int, User] = {}
        for uid in sorted({db_game.white_player_id, db_game.black_player_id}):
            locked = await db.get(User, uid, with_for_update={"key_share": True}, populate_existing=True)
            if locked is None:  # games.*_player_id are foreign keys: a missing user row means a broken database
                raise LookupError(f"game {game_id}: player {uid} has no users row")
            locked_users[uid] = locked
        white_user = locked_users[db_game.white_player_id]
        black_user = locked_users[db_game.black_player_id]
        phases.lap("player_locks")

        # The rating and the number of games played -- separately per time-control category of this
        # game (bullet/blitz/rapid/classical), not one overall count.
        category = classify_time_control(db_game.base_time_ms, db_game.increment_ms)
        white_initial = white_user.rating_for(category)
        black_initial = black_user.rating_for(category)
        delta_w = delta_b = 0
        new_w = white_initial
        new_b = black_initial

        if db_game.is_rated:
            white_games_count = white_user.games_played_for(category)
            black_games_count = black_user.games_played_for(category)

            new_w, delta_w, new_b, delta_b = elo_calculator.calculate_new_ratings(
                white_initial,
                black_initial,
                result,
                white_games=white_games_count,
                black_games=black_games_count,
            )
            # A bot keeps its measured rating (house bots in arenas, task 41.36, owner decision 06.12.2026): the human's
            # rating moves against it as against anyone, the bot's does not drift away from its calibration.
            if white_user.is_bot:
                new_w, delta_w = white_initial, 0
            if black_user.is_bot:
                new_b, delta_b = black_initial, 0
            setattr(white_user, f"{category}_rating", new_w)
            setattr(black_user, f"{category}_rating", new_b)
            setattr(white_user, f"{category}_games_played", white_games_count + 1)
            setattr(black_user, f"{category}_games_played", black_games_count + 1)
            # The ledger rows commit with the result: a second application of this game is refused by the database
            # (task 35.4, UNIQUE(game_id, user_id, kind)).
            rating_ledger.record_game(db, db_game, category, white_initial, delta_w, black_initial, delta_b)

        db_game.result = result
        db_game.termination = reason.value
        await release_live_slots(db, game_id)

        if result == GameResult.WHITE_WINS:
            db_game.winner_id = white_user.id
        elif result == GameResult.BLACK_WINS:
            db_game.winner_id = black_user.id

        db_game.white_initial_rating = white_initial
        db_game.black_initial_rating = black_initial
        db_game.white_rating_delta = delta_w
        db_game.black_rating_delta = delta_b

        if state:
            if state.get("state_version"):
                db_game.state_version = int(state["state_version"])
            if state.get("board_fen"):
                db_game.board_fen = state["board_fen"]
            # Present, not truthy (task 39.251): a flagged side's clock is 0 and must reach the row.
            for side in ("white_time_ms", "black_time_ms"):
                if state.get(side) not in (None, ""):
                    setattr(db_game, side, int(state[side]))
            # The side to move and the last move's time too (task 40.7): the game-ending move queues no copy of its own
            # (websockets._make_move) - the finish writes the whole final state from Redis in one locked transaction.
            # The side to move comes from the final position: a game-ending move leaves the state's "turn" unchanged.
            fen_fields = str(state.get("board_fen") or "").split()
            if len(fen_fields) > 1 and fen_fields[1] in ("w", "b"):
                db_game.turn = fen_fields[1]
            if state.get("last_move_at"):
                db_game.last_move_at = int(state["last_move_at"])
            if not final_pgn:
                final_pgn = state.get("pgn")

        # The PGN date and the finish time by the injected clock, like every other time of a game (task 39.46; the finish
        # time was the database's now() until the cold audit of 16.12): a test that moves the clock sees both move.
        today_str = clock_datetime(self.clock).strftime("%Y.%m.%d")
        db_game.status = GameStatus.COMPLETED
        db_game.finished_at = self._finish_time()
        db_game.pgn_date = today_str
        db_game.site = "Regence"

        if moves_telemetry:
            # An ORM bulk INSERT: rows of different key sets (telemetry of two releases) go in batches by key set, and the
            # columns' own defaults fill the missing keys, as Move(**row) did.
            await db.execute(insert(Move), self.move_rows(game_id, moves_telemetry))

        # The record is built from the authoritative move line - the game state's moves_uci (task 35.3), or for a state
        # from before it the telemetry list. The telemetry only adds [%clk], and only when it is the same line move for
        # move: after a Redis loss the list holds just the moves made since the recovery (review 03.12.2026, C-01).
        phases.lap("writes")
        line = str((state or {}).get("moves_uci") or "").split() or [
            str(m.get("notation")) for m in moves_telemetry if m.get("notation")]
        recorded = None
        # An opening code names a line from the standard start (task 39.209): a game with odds, Chess960 or from a set
        # position has none - "Ruy Lopez" without a queen, or B00 for a 960 start, used to reach the PGN and games.eco.
        try:
            standard = not db_game.initial_fen or is_standard_start(board_from_start_fen(db_game.initial_fen))
        except ValueError:   # a stored start that no longer validates: no opening code, never a failed finish
            standard = False
        eco: str | None = None
        if line:
            headers = {
                "Event": "Regence Rated Game" if db_game.is_rated else "Regence Casual Game",
                "Site": "Regence", "Date": today_str, "Round": "-",
                "White": white_user.username, "Black": black_user.username,
                "WhiteElo": str(white_initial), "BlackElo": str(black_initial), "Result": result,
                "ECO": "",         # filled by finished_record with the opening code, in the same place
                "TimeControl": f"{db_game.base_time_ms // 1000}+{db_game.increment_ms // 1000}",
                "Termination": PGN_TERMINATION[reason],
            }
            # The opening code and the replay of the whole game are CPU work: in one worker thread, not on the event loop
            # (task 42.15, class 1; the opening code joined it in task 40.7 - it was the finish's largest CPU step left on
            # the loop).
            eco, recorded = await asyncio.to_thread(finished_record, headers, db_game.initial_fen, line, moves_telemetry,
                                                    standard)
            if recorded is None:
                logger.error("Game %s: the move line does not replay from the start; keeping the stored record", game_id)
        if recorded is not None:
            db_game.pgn = recorded
            db_game.eco = eco
        elif final_pgn:
            db_game.pgn = final_pgn  # no replayable line: the record the game kept itself is never truncated
            from src.db.seed import extract_pgn_metadata
            meta = await asyncio.to_thread(extract_pgn_metadata, final_pgn, fallback_result=result)
            if meta["pgn_date"]:
                db_game.pgn_date = meta["pgn_date"]
            if meta["site"]:
                db_game.site = meta["site"]
            if meta["eco"]:
                db_game.eco = meta["eco"]

        # The PGN step is timed on its own (review of task 40.7): its worker thread comes from the default executor shared
        # with bots, imports and the arenas, so a finish may wait there for a thread while it holds the row locks.
        phases.lap("replay")
        # The result's own writes are flushed first, outside the events' savepoint: a refusal of them (the ledger's
        # UNIQUE - the second line against a double rating) must fail the finish as itself, not be logged as "product
        # event not recorded" (review of task 40.7).
        await db.flush()
        # Both players' "game finished" in one statement (task 40.7: two savepoints were six round trips under the locks).
        await product_metrics.record_events(
            db, [player.id for player in (white_user, black_user) if not player.is_bot], product_metrics.GAME_FINISHED)
        # An arena game (17.2): points and streaks of participants -- in the same transaction as the game result. The
        # half-moves are counted on the authoritative line, not the telemetry (task 39.12): after a Redis loss the
        # telemetry holds only the moves since the recovery, and a long draw would count as an early one - no points.
        from src.services import arena as arena_service
        # The berserk marks of the game state too (task 39.207, berserked_sides).
        await arena_service.on_game_finished(db, game_id, result, termination=reason.value, plies=len(line),
                                             berserked=berserked_sides(state))
        phases.lap("events")
        await db.commit()
        phases.lap("commit")
        # The result is committed: from here a failure must not report "the record failed" (audit 39.84) - the retry
        # would take the already-recorded branch and the follow-up (anti-cheat, analysis) would never run. A leftover
        # state stays in the pending registry; the reconciliation clears it through that branch. The registry entry goes
        # with the state, in one script (clear_game_state; review of #1008): never before a failed clear.
        try:
            await self.clear_game_state(game_id)
        except Exception:
            logger.exception("Game %s is recorded, but its Redis cleanup failed; the reconciliation will clear it", game_id)
        phases.lap("cleanup")
        # Metrics after the commit must never fail a recorded finish (audit 39.84: the retry would skip the follow-up) - a
        # multiprocess metrics file that cannot grow is logged, not raised.
        try:
            GAMES_FINISHED.labels(bounded_label(reason.value)).inc()
            phases.report()
        except Exception:
            logger.exception("Game %s is recorded, but its finish metrics failed", game_id)

        # The anti-cheat, the next Swiss round and the analysis run after the broadcast (finish_game_deferred).
        return {
            "white_delta": delta_w,
            "black_delta": delta_b,
            "white_new_rating": new_w,
            "black_new_rating": new_b,
            "_rated": bool(db_game.is_rated),
            "_recorded": True,
        }

    async def handle_player_disconnect(self, user_id: int, manager: GameNotifier) -> None:
        """
        A player disconnected during the game: a mark and the disconnect moment are set in the state, the opponent is told
        how long remains to wait before the disconnected player loses. The clocks keep running. Only the first leave of
        an absence counts (audit 39.84): a second one (the board taken down, then the socket closed) neither restarts the
        abandon wait and the claim window nor tells the opponent again.
        manager -- the connection manager (connection_manager) through which the message to the opponent goes.
        """
        game_id_str = await self.redis.get(f"user:{user_id}:current_game")
        if not game_id_str:
            return
        game_id = int(game_id_str)
        state = await self.get_game_state(game_id)
        if not state or state["status"] != "in_progress":
            return

        white_id, black_id = int(state["white_id"]), int(state["black_id"])
        color = "white" if user_id == white_id else "black"
        opponent_id = black_id if color == "white" else white_id

        now_ms = self.clock.now_ms()
        fresh = await self._update_if_in_progress(game_id, {
            f"{color}_disconnected": "true",
            f"{color}_disconnect_started_at": str(now_ms),
            # The departure's own id (task 39.209): a return clears only the departure it read. Not the start moment -
            # an outage compensation shifts that one (CLOCK_TIMESTAMP_FIELDS), and the return would then skip.
            f"{color}_departure": uuid.uuid4().hex,
        }, unless=lambda current: current.get(f"{color}_disconnected") == "true")
        if fresh is None:
            return

        await manager.send_personal_message(
            {
                "event": "opponent_disconnected",
                "game_id": game_id,
                "max_wait_ms": abandon_wait_ms(fresh, color, now_ms),
                # From this moment the remaining player may claim a win or a draw (task 41.4).
                "claim_after_ms": claim_after_ms(fresh),
            },
            opponent_id,
        )

    async def handle_player_reconnect(self, user_id: int, manager: GameNotifier) -> None:
        """
        A player returned to the game: the disconnect mark is cleared, the opponent gets a notification. The clocks are not
        touched -- they ran all this time. The mark is cleared only while it is the one read (an `unless` guard, task
        39.209): two parallel returns tell the opponent once, and a departure landing in between is not wiped out.
        """
        game_id_str = await self.redis.get(f"user:{user_id}:current_game")
        if not game_id_str:
            return
        game_id = int(game_id_str)
        state = await self.get_game_state(game_id)
        if not state or state["status"] != "in_progress":
            return

        white_id, black_id = int(state["white_id"]), int(state["black_id"])
        color = "white" if user_id == white_id else "black"
        opponent_id = black_id if color == "white" else white_id

        if state.get(f"{color}_disconnected") == "true":
            # We do not touch the clocks: they have run from last_move_at anyway while the player was offline.
            # Previously last_move_at was shifted here, and if it was the opponent's move, their clock
            # effectively stood still for the whole time of the disconnect.
            seen = state.get(f"{color}_departure", "")

            def not_the_mark_we_read(current: GameState) -> bool:
                # Only the departure this return read is cleared (task 39.209): a parallel return cleared it already
                # (the opponent is told once), or the player left again meanwhile - a newer departure stays. Compared by
                # the departure's id, never by its start moment: an outage compensation shifts that (Opus review).
                return (current.get(f"{color}_disconnected") != "true"
                        or current.get(f"{color}_departure", "") != seen)

            fresh = await self._update_if_in_progress(game_id, {
                f"{color}_disconnected": "false",
                f"{color}_disconnect_started_at": "0",
                f"{color}_departure": "",
            }, unless=not_the_mark_we_read)
            if fresh is not None:
                await manager.send_personal_message(
                    {"event": "opponent_reconnected", "game_id": game_id}, opponent_id,
                )

    async def update_if_in_progress(self, game_id: int, updates: JsonObject) -> GameState | None:
        """Updates the fields of a running game; None if it is already finished (see _update_if_in_progress)."""
        return await self._update_if_in_progress(game_id, updates)

    async def _update_if_in_progress(
            self, game_id: int, updates: JsonObject, unless: StateGuard | None = None) -> GameState | None:
        """
        Atomically (WATCH/MULTI) updates the game fields only while it is in_progress.
        A plain hset after clear_game_state would recreate a "stub" of the hash without white_id and so on.
        It also recalculates the deadline in game_deadlines (disconnect marks, berserk and so on change).
        unless(state) -> bool: when true on the state read inside the transaction, nothing is written (a mark already set).
        Returns the state before the update, or None if the game is no longer running or `unless` held.
        """
        game_key = self._get_key(game_id)
        async with self.redis.pipeline(transaction=True) as pipe:
            while True:
                try:
                    await pipe.watch(game_key)
                    raw = await pipe.hgetall(game_key)
                    if not raw or raw.get("status") != "in_progress" or (unless is not None and unless(_coerce_state(raw))):
                        await pipe.unwatch()
                        return None
                    str_updates = {k: str(v) for k, v in updates.items()}
                    pipe.multi()
                    pipe.hset(game_key, mapping=str_updates)
                    pipe.zadd(GAME_DEADLINES_KEY, {str(game_id): next_timeout_deadline_ms({**raw, **str_updates})})
                    await pipe.execute()
                    return _coerce_state(raw)
                except WatchError:
                    continue

    async def _hold_timeouts_leadership(self) -> bool:
        """
        The timeout loop is run by only one worker (the leader). Leadership is a key with a TTL; the leader
        renews it every iteration, and when the leader crashes the key expires and another takes it.
        Even if for a moment there are two leaders, there will be no double completion of a game:
        it is protected by claim_game_end. If Redis is unavailable, returns True: the pass is run anyway.
        """
        try:
            if await self.redis.set(TIMEOUTS_LEADER_KEY, WORKER_ID, nx=True, px=TIMEOUTS_LEADER_TTL_MS):
                return True
            # Renewed only while still ours, in one transaction (task 51.6): a GET then a PEXPIRE extended the key of a
            # worker that took it over after ours expired between the two, and both ran the loop.
            return await pexpire_if_equal(self.redis, TIMEOUTS_LEADER_KEY, WORKER_ID, TIMEOUTS_LEADER_TTL_MS)
        except Exception as exc:
            logger.warning("Timeouts leadership check failed, running loop anyway: %s", exc)
            return True

    def clock_loops(self, manager: GameNotifier) -> list[Coroutine[Any, Any, None]]:
        """
        The loops every API process runs once the start-up outage check is done (src/main.py lifespan): the heartbeat and
        the timeout pass - two tasks, so a slow pass never delays a beat (task 39.39).
        """
        return [self.heartbeat_loop(manager), self.check_timeouts_loop(manager)]

    async def heartbeat_loop(self, notifier: GameNotifier | None = None) -> None:
        """
        An endless loop of every API process, every HEARTBEAT_EVERY_S: the heartbeat, with the outage check
        (compensate_outage). It is not a step of the timeout pass, so a slow pass is never taken for an outage (task 39.39);
        while Redis is unreachable the beats fail, and the first beat after it returns compensates the gap. A failing run is
        logged on its first beat and then every HEARTBEAT_LOG_EVERY beats, not twice a second.
        """
        failures = 0
        while True:
            try:
                await self.compensate_outage(wait=False, notifier=notifier)
                if failures:
                    logger.info("Heartbeat restored after %s failed beats", failures)
                failures = 0
            except Exception as exc:
                # A failed beat may mean Redis is gone, and an outage owed once it is back (task 39.208): until a beat
                # says otherwise, a move pays its game's share first (a list read per move only while beats fail).
                self._outage_owed = True
                if failures % HEARTBEAT_LOG_EVERY == 0:
                    logger.warning("Heartbeat failed (%s in a row), the next beat retries: %s", failures + 1, exc)
                failures += 1
            await asyncio.sleep(HEARTBEAT_EVERY_S)

    async def check_timeouts_loop(self, manager: GameNotifier) -> None:
        """
        An endless loop, every TIMEOUT_TICK_S: if this process is the leader, it checks games whose deadline has come (flag,
        no-show, abandoned game) and periodically reconciles Redis with the database. The heartbeat is not its job
        (heartbeat_loop). The reconciliation runs as its own task (task 39.105): it reads every running game one by one, and
        the flags of the next ticks used to wait behind it. A reconciliation still running when the loop stops is cancelled
        with it and awaited, so it never runs on after the loop - lifespan closes Redis next.
        """
        try:
            while True:
                try:
                    if await self._hold_timeouts_leadership():
                        await self.check_timeouts_once(manager)
                        await self.sync_pending_games()
                        self._start_reconciliation(manager)
                except Exception:
                    # Only failures of the pass itself get here (Redis unavailable and so on);
                    # errors of individual games are isolated in check_timeouts_once.
                    logger.exception("Error in check_timeouts_loop")

                await asyncio.sleep(TIMEOUT_TICK_S)
        finally:
            if self._reconcile_task is not None and not self._reconcile_task.done():
                self._reconcile_task.cancel()
                await asyncio.gather(self._reconcile_task, return_exceptions=True)

    def _start_reconciliation(self, manager: GameNotifier) -> None:
        """Starts _maybe_reconcile as its own task, unless the last one is still running (one at a time)."""
        if self._reconcile_task is not None and not self._reconcile_task.done():
            return
        self._reconcile_task = asyncio.create_task(self._reconcile_logged(manager), name="reconcile")

    async def _reconcile_logged(self, manager: GameNotifier) -> None:
        """_maybe_reconcile with its failure logged: it runs as a task, and a task must never fail silently."""
        try:
            await self._maybe_reconcile(manager)
        except Exception:
            logger.exception("Redis/DB reconciliation failed")

    async def check_timeouts_once(self, manager: GameNotifier, now_ms: int | None = None) -> None:
        """
        One pass: flags, abandoned games, first-move no-shows -- but not over all active
        games, only those whose deadline (GAME_DEADLINES_KEY) has already come. With hundreds of
        simultaneous games most are not close to a flag, and a full iteration over active_games
        every 0.5 s does not scale; ZRANGEBYSCORE fetches exactly those whose time has come.

        Each game is processed in its own try: previously an exception on one "broken"
        game (a damaged state, a DB failure in finish_game) aborted the whole pass, and on every
        tick everything repeated -- flags and aborts stopped working in all games at once.
        A game that fails over and over is postponed with a growing pause, but not dropped:
        on a temporary DB failure otherwise all running games would be lost.

        At most TIMEOUT_PASS_MAX_GAMES games, the oldest deadlines first (task 39.105): the rest wait for the next tick. The
        pass only claims and records; the game_over sends and the follow-ups after them run in the background, so a stuck
        tab or a Swiss round to pair never holds the flags of other games.
        """
        now_ms = self.clock.now_ms() if now_ms is None else now_ms
        due_game_ids = await self.redis.zrangebyscore(GAME_DEADLINES_KEY, 0, now_ms, start=0, num=TIMEOUT_PASS_MAX_GAMES)

        # Failure counters of games that are no longer active (finished another way) are not needed.
        # active_games, not due_game_ids: a game with a deadline that has not come yet must not
        # lose its accumulated backoff just because it was not examined on this tick.
        for stale_id in list(self._timeout_failures):
            if not await self.redis.sismember("active_games", str(stale_id)):
                del self._timeout_failures[stale_id]

        for game_id_str in due_game_ids:
            try:
                game_id = int(game_id_str)
            except (TypeError, ValueError):
                logger.error("Removing malformed id %r from %s", game_id_str, GAME_DEADLINES_KEY)
                await self.redis.zrem(GAME_DEADLINES_KEY, game_id_str)
                continue

            failure = self._timeout_failures.get(game_id)
            if failure and now_ms < failure[1]:
                await self._postpone_deadline(game_id_str, failure[1], now_ms)
                continue  # the pause after repeated failures has not passed yet

            try:
                await self._check_game_timeout(game_id, game_id_str, manager, now_ms)
            except Exception:
                self._record_timeout_failure(game_id, now_ms)
                await self._postpone_deadline(game_id_str, self._timeout_failures[game_id][1], now_ms)
            else:
                self._timeout_failures.pop(game_id, None)

    async def _postpone_deadline(self, game_id_str: str, retry_at_ms: int, now_ms: int) -> None:
        """
        Moves a failing game's deadline towards the end of its pause (task 39.105), so the pass, limited to
        TIMEOUT_PASS_MAX_GAMES, does not spend its places on games it skips. At most TIMEOUT_RETRY_BASE_MS ahead: the pause
        lives only in this leader's memory, and a leader that takes over (this one failing for its own reasons, a broken
        database pool) must check the game within a second, not wait out a pause it cannot see. Only later (GT) and only
        for a game still listed (XX): a later deadline a move set stays, and a finished game is not put back. A failure
        is logged - the in-memory pause still skips the game.
        """
        try:
            await self.redis.zadd(GAME_DEADLINES_KEY, {game_id_str: min(retry_at_ms, now_ms + TIMEOUT_RETRY_BASE_MS)},
                                  xx=True, gt=True)
        except Exception:
            logger.exception("Could not postpone the deadline of game %s", game_id_str)

    async def _maybe_reconcile(self, manager: GameNotifier) -> None:
        """Runs the Redis/DB reconciliation no more often than once per RECONCILE_INTERVAL_MS."""
        now_ms = self.clock.now_ms()
        if now_ms - self._last_reconcile_ms < RECONCILE_INTERVAL_MS:
            return
        # We mark the time before the pass: a failed reconciliation must not repeat every half second.
        self._last_reconcile_ms = now_ms
        await self.reconcile_unfinished_games(now_ms, manager=manager)
        # Challenges of players gone with a crashed worker (task 43.13, P2-02).
        from src.services.connection_manager import manager as connections
        from src.services.matchmaker import matchmaker
        try:
            await matchmaker.prune_absent_challengers(connections.is_user_online)
        except Exception:
            logger.exception("Pruning the lobby challenges of absent players failed")

    def _record_timeout_failure(self, game_id: int, now_ms: int) -> None:
        """Counts a game check failure and postpones the next attempt (exponentially, no longer than TIMEOUT_RETRY_MAX_MS)."""
        TIMEOUT_CHECK_FAILURES.inc()
        count = self._timeout_failures.get(game_id, (0, 0))[0] + 1
        delay_ms = min(TIMEOUT_RETRY_MAX_MS, TIMEOUT_RETRY_BASE_MS * 2 ** (count - 1))
        self._timeout_failures[game_id] = (count, now_ms + delay_ms)
        # The full stack -- on the first failure and then occasionally, so as not to flood the log every half second.
        if count == 1 or count % TIMEOUT_FAILURE_LOG_EVERY == 0:
            logger.exception(
                "Timeout check failed for game %s (%s in a row), next attempt in %s ms",
                game_id, count, delay_ms,
            )

    async def _check_game_timeout(self, game_id: int, game_id_str: str, manager: GameNotifier, now_ms: int) -> None:
        """
        Check of one game whose deadline has come: a first-move no-show (first_move_abort_ms) -- abort, otherwise a flag or
        an abandoned game by evaluate_clock_expiry -- capture, writing the result and broadcasting game_over to players and
        spectators.
        """
        await self._pay_owed_outage(game_id, check=True)     # an outage still owed to it is no flag (task 39.208)
        state = await self.get_game_state(game_id)
        if not state or state["status"] != "in_progress":
            await self.redis.srem("active_games", game_id_str)
            await self.redis.zrem(GAME_DEADLINES_KEY, game_id_str)
            return

        if (int(state.get("state_version", 0)) < 2
                and now_ms - int(state.get("last_move_at", now_ms)) >= first_move_abort_ms(state)):
            async with AsyncSessionLocal() as db:
                await self.check_first_move_abort_timeout(db, game_id, manager=manager)
            return

        white_id, black_id = int(state["white_id"]), int(state["black_id"])
        decision = evaluate_clock_expiry(state, now_ms)
        if not decision:
            # The deadline in GAME_DEADLINES_KEY has come, but on the fresh state the outcome did not fire
            # (for example, a move and our tick crossed) -- we move it to a future moment,
            # otherwise this game would land in ZRANGEBYSCORE on every tick for nothing.
            await self.redis.zadd(GAME_DEADLINES_KEY, {game_id_str: next_timeout_deadline_ms(state)})
            return

        game_result, winner_id, reason = decision

        # The decision is rechecked on the fresh state inside the transaction: the player may
        # have managed to move, reconnect or resign while we were reading the state.
        def _still_expired(fresh: GameState) -> bool:
            return evaluate_clock_expiry(fresh, now_ms) == decision

        def _flag_clocks(fresh: GameState) -> dict[str, str]:
            return flag_final_clocks(fresh, side_to_move(fresh))

        claimed = await self.claim_game_end(game_id, game_result, reason, guard=_still_expired,
                                            final_fields=_flag_clocks if reason in FLAG_TERMINATIONS else None)
        if not claimed:
            return

        logger.info("Game %s ended. Result: %s, Reason: %s", game_id, game_result, reason)

        async with AsyncSessionLocal() as db:
            rating_updates, followup = await self.finish_game_deferred(db, game_id, game_result, termination=reason)

        game_over_payload = {
            "event": "game_over",
            "game_id": game_id,
            "reason": reason,
            "winner_id": winner_id,
            "result": game_result,
        }
        game_over_payload.update(rating_updates)

        # game_over and then the follow-up, off the pass (task 39.105): the next due game does not wait for these players.
        await self._in_background(
            self._deliver_game_over(manager, game_id, (white_id, black_id), game_over_payload, followup),
            f"game_over:{game_id}")

    async def abort_game(self, db: AsyncSession, game_id: int, guard: StateGuard | None = None) -> JsonObject:
        """
        Aborts a game on move 1 (up to 2 plies) without a rating change.
        guard(state) -> bool -- an additional condition atomically rechecked on capture.
        Returns {"status": "aborted", ...} with the players' ids and ratings or {"status": "error", "code"}.
        """
        state = await self.get_game_state(game_id)
        if not state or state.get("status") != "in_progress":
            return {"status": "error", "reason": "Game is not in progress", "code": "game_not_in_progress"}

        state_version = int(state.get("state_version", 0))
        if state_version >= 2:
            return {"status": "error", "reason": "Cannot abort game after move 1", "code": "abort_too_late"}

        white_id = int(state["white_id"])
        black_id = int(state["black_id"])

        def _abort_allowed(fresh: GameState) -> bool:
            if int(fresh.get("state_version", 0)) >= 2:
                return False
            return guard(fresh) if guard is not None else True

        claimed = await self.claim_game_end(
            game_id, "*", Termination.ABORTED, status="aborted", guard=_abort_allowed,
        )
        if not claimed:
            return {"status": "error", "reason": "Game is not in progress", "code": "game_not_in_progress"}

        await self.redis.srem("active_games", str(game_id))
        await self.forget_current_game(white_id, game_id)
        await self.forget_current_game(black_id, game_id)

        # An arena game (33.1): an abort before the first moves is a no-show by the one whose turn it was (voluntary abort in
        # an arena is forbidden at entry, only the first-move timeout comes here). The side to move, not "White first":
        # a game from a position may start with Black (task 42.1).
        no_show = side_to_move(state)
        w_rating, b_rating, counted_no_show = await self._finalize_abort_in_db(db, game_id, white_id, black_id,
                                                                                no_show=no_show,
                                                                                berserked=berserked_sides(state))
        # The record is in the database: the state, the command and move logs go (task 43.3 - an abort used to leave them
        # in Redis for ever). Not before the record: a failure in between is finished by reconciliation from that state.
        await self.clear_game_state(game_id)

        return {
            "status": "aborted",
            "result": "*",
            "termination": Termination.ABORTED,
            # An arena game's no-show (the side that did not move), as the arena counted it: the other side wins by
            # no-show there (owner's decision of 12.12.2026, task 46.5) - the screens say so instead of "aborted".
            # None outside an arena.
            "no_show": counted_no_show,
            "white_id": white_id,
            "black_id": black_id,
            "white_delta": 0,
            "black_delta": 0,
            "white_new_rating": w_rating,
            "black_new_rating": b_rating,
        }

    async def _finalize_abort_in_db(self, db: AsyncSession, game_id: int, white_id: int, black_id: int,
                                    no_show: str | None = None,
                                    berserked: tuple[str, ...] = ()) -> tuple[int, int, str | None]:
        """
        Writes a game abort to the DB (idempotently). Called after a successful capture of
        completion with the status aborted -- from abort_game or from reconciliation after a failure.
        Returns the players' current ratings (an abort does not change them) and the no-show side the arena counted now
        (None - not an arena game, or the abort was already recorded): the one source of the "win by no-show" words.
        """
        counted_no_show: str | None = None

        db_game = await db.get(Game, game_id, with_for_update=True, populate_existing=True)
        white_user = await db.get(User, white_id)
        black_user = await db.get(User, black_id)

        category = classify_time_control(db_game.base_time_ms, db_game.increment_ms) if db_game else "blitz"
        w_rating = white_user.rating_for(category) if white_user else 1200
        b_rating = black_user.rating_for(category) if black_user else 1200

        if db_game and db_game.status not in (GameStatus.COMPLETED, GameStatus.ABORTED):
            db_game.status = GameStatus.ABORTED
            await release_live_slots(db, game_id)
            db_game.result = "*"
            db_game.termination = Termination.ABORTED
            db_game.white_rating_delta = 0
            db_game.black_rating_delta = 0
            db_game.finished_at = self._finish_time()
            # Arena: a no-show -- a loss for the one who did not make the first move (abort_game and reconciliation both
            # pass the side to move); no side given -- a game without points.
            from src.services import arena as arena_service
            # The berserk marks too (task 39.217): a no-show closed the game, but the berserk counts in the statistics.
            if await arena_service.on_game_aborted(db, game_id, no_show, berserked) and no_show in ("white", "black"):
                counted_no_show = no_show
        await db.commit()  # and releases the lock if the game was already finished
        await self._mark_finished_in_db(game_id)
        return w_rating, b_rating, counted_no_show

    # --- Redis and DB reconciliation ------------------------------------------------------------

    async def reconcile_unfinished_games(self, now_ms: int | None = None, manager: GameNotifier | None = None) -> JsonObject:
        """
        Completes games stuck between Redis and the DB.

        1. A game finished in Redis (claim_game_end / mate / flag on a move) but the result is not written
           to the DB: the process crashed or the DB was unavailable between these steps. Without reconciliation the game
           would stay in_progress in the DB forever with no rating, and the timeout loop no longer sees it.
           Such games lie in PENDING_FINISH_KEY; we take those that hang longer than RECONCILE_GRACE_MS
           (the regular handler would have finished long before) and run them through the
           idempotent finish_game / _finalize_abort_in_db.
        2. A game in_progress in the DB but its state is missing in Redis (Redis restarted without
           persistence) or it dropped out of active_games: we restore the state so that
           moves and clocks work. The state must be absent on two passes in a row --
           otherwise one could catch a just-created game before initialize_game.
        """
        now_ms = self.clock.now_ms() if now_ms is None else now_ms
        report: dict[str, list[int]] = {"finished": [], "aborted": [], "restored": [], "failed": []}

        overdue = await self.redis.zrangebyscore(PENDING_FINISH_KEY, 0, now_ms - RECONCILE_GRACE_MS)
        for game_id_str in overdue:
            game_id = int(game_id_str)
            try:
                outcome = await self._finish_pending_game(game_id, manager)
            except Exception:
                logger.exception("Reconciliation could not finish game %s; will retry", game_id)
                report["failed"].append(game_id)
                continue
            if outcome:
                report[outcome].append(game_id)

        async with AsyncSessionLocal() as db:
            rows = await db.execute(select(Game.id).where(Game.status == GameStatus.IN_PROGRESS))
            db_in_progress = [row[0] for row in rows.all()]

        active = {str(gid) for gid in await self.redis.smembers("active_games")}
        missing_now: set[int] = set()
        for game_id in db_in_progress:
            raw = await self.redis.hgetall(self._get_key(game_id))
            if not raw:
                if game_id in self._missing_state_seen:
                    if await self._recover_state_from_db(game_id):
                        report["restored"].append(game_id)
                else:
                    missing_now.add(game_id)
            elif raw.get("status") == "in_progress":
                if str(game_id) not in active:
                    await self.redis.sadd("active_games", str(game_id))
                    report["restored"].append(game_id)
                # The game is active but has no deadline (deploying this scheme onto already running
                # games, or the deadline was lost for another reason) -- without it the flag would
                # never fire for it until the next move/disconnect.
                if await self.redis.zscore(GAME_DEADLINES_KEY, str(game_id)) is None:
                    await self.redis.zadd(GAME_DEADLINES_KEY, {str(game_id): next_timeout_deadline_ms(raw)})
                # A player's link to the running game (task 39.209): lost, the player looked free to the lobby and their
                # reconnect found no game. NX: a link to another game is never overwritten (a stale one is dropped by
                # get_active_game_id, and a player holds one live game at a time).
                for uid in (raw.get("white_id"), raw.get("black_id")):
                    if uid:
                        await self.redis.set(f"user:{uid}:current_game", str(game_id), nx=True)
            elif raw.get("status") in ("completed", "aborted"):
                # Finished in Redis but absent from the registry of unfinished ones (for example, captured
                # before the registry appeared) -- we put it into the reconciliation queue.
                ended_at = int(raw.get("ended_at") or now_ms)
                await self.redis.zadd(PENDING_FINISH_KEY, {str(game_id): ended_at}, nx=True)
        self._missing_state_seen = missing_now

        if any(report.values()):
            logger.warning("Reconciliation report: %s", report)
        return report

    async def _finish_pending_game(self, game_id: int, manager: GameNotifier | None = None) -> str | None:
        """
        Completes one game from the reconciliation registry by its result in Redis and notifies the players.
        Returns "finished", "aborted" or None if there is nothing to complete (the registry entry was removed) - also
        for a hash restored from its recorded row (DB_RECORDED_FIELD): the result is in the database already.
        """
        raw = await self.redis.hgetall(self._get_key(game_id))
        status = raw.get("status") if raw else None
        if raw and raw.get(DB_RECORDED_FIELD):
            # Restored from its recorded row: nothing to record and nothing to announce again.
            logger.info("Game %s is recorded already: its pending finish is dropped", game_id)
            await self.redis.zrem(PENDING_FINISH_KEY, str(game_id))
            return None

        if status == "completed":
            result, termination = recorded_end(game_id, raw.get("result"), raw.get("termination"))
            async with AsyncSessionLocal() as db:
                rating_updates, followup = await self.finish_game_deferred(db, game_id, result, termination=termination)
            # The regular handler did not manage to broadcast the result -- we tell the players ourselves
            # (the client survives a repeated game_over, but without it the game "hangs" on the screen); in the
            # background, like the timeout pass (task 39.105).
            await self._in_background(self._deliver_game_over(manager, game_id, (int(raw["white_id"]), int(raw["black_id"])), {
                "event": "game_over", "game_id": game_id, "reason": termination, "result": result,
                **rating_updates,
            }, followup), f"game_over:{game_id}")
            return "finished"
        if status == "aborted":
            white_id, black_id = int(raw["white_id"]), int(raw["black_id"])
            # The no-show is the side to move in the claimed state, as in abort_game (task 51.6): without it an arena
            # first-move no-show finished here closed without the winner's points and without counting the no-show.
            async with AsyncSessionLocal() as db:
                w_rating, b_rating, counted_no_show = await self._finalize_abort_in_db(
                    db, game_id, white_id, black_id, no_show=side_to_move(raw), berserked=berserked_sides(raw))
            await self.clear_game_state(game_id)
            # game_over, then the next round - in the background, like the timeout pass (task 39.105).
            await self._in_background(self._deliver_game_over(manager, game_id, (white_id, black_id), {
                "event": "game_over", "game_id": game_id, "reason": "aborted", "result": "*",
                "white_delta": 0, "black_delta": 0,
                "white_new_rating": w_rating, "black_new_rating": b_rating,
                # An arena no-show is a win for the other side (task 46.5); None outside an arena.
                "no_show": counted_no_show,
            }, partial(self._after_abort, game_id)), f"game_over:{game_id}")
            return "aborted"

        # No state (Redis lost) or the game is in_progress again -- nothing to complete:
        # the result is unknown, the game will be restored if necessary by the second part of the reconciliation.
        await self.redis.zrem(PENDING_FINISH_KEY, str(game_id))
        return None

    async def check_first_move_abort_timeout(self, db: AsyncSession, game_id: int, manager: GameNotifier | None = None,
                                             timeout_ms: int | None = None) -> bool:
        """
        Checks whether timeout_ms (by default first_move_abort_ms: 30 s, or the mover's clock when shorter - task 42.4)
        has expired for the first 2 plies of a game; if it has -- aborts the game (abort_game), broadcasts game_over and
        then advances a Swiss or match round the game closed (_after_abort, task 42.14) - both in the background (task
        39.105): called from the timeout pass, pairing a whole round held every other game's flag. Returns True if the
        game was aborted.
        """
        state = await self.get_game_state(game_id)
        if not state or state.get("status") != "in_progress":
            return False

        if int(state.get("state_version", 0)) >= 2:
            return False

        now_ms = self.clock.now_ms()
        last_move_at = int(state.get("last_move_at", now_ms))
        if now_ms - last_move_at < (timeout_ms if timeout_ms is not None else first_move_abort_ms(state)):
            return False

        def _still_idle(fresh: GameState) -> bool:
            window = timeout_ms if timeout_ms is not None else first_move_abort_ms(fresh)
            return self.clock.now_ms() - int(fresh.get("last_move_at", 0)) >= window

        res = await self.abort_game(db, game_id, guard=_still_idle)
        if res.get("status") != "aborted":
            return False
        payload = {
            "event": "game_over",
            "game_id": game_id,
            "reason": "aborted",
            "result": "*",
            "white_delta": 0,
            "black_delta": 0,
            "white_new_rating": res["white_new_rating"],
            "black_new_rating": res["black_new_rating"],
        }
        if res.get("no_show"):
            payload["no_show"] = res["no_show"]   # an arena win by no-show, not just an abort (task 46.5)
        await self._in_background(
            self._deliver_game_over(manager, game_id, (res["white_id"], res["black_id"]), payload,
                                    partial(self._after_abort, game_id)),
            f"abort:{game_id}")
        return True


state_manager = GameStateManager()
