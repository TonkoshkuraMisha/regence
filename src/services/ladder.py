# --- FILE: src/services/ladder.py ---
"""
The club ladder (task 10.4): opponents from weak to strong -- all workshop archetypes (with opponents for
beginners) and all historical bots, ordered by measured strength (src/services/bots/calibration.py), and a separate
player rating in games against them. Progress is a set of passed rungs (the ladder_beaten table, by the opponent's key,
not by number): a new opponent takes its place in the ladder by strength and shifts no one's progress. The current rung is
the first
unpassed one above the strongest passed one (current_index).

Game fairness is checked by the server, not the client. A ladder game is opened by POST /api/v1/bots/ladder/start
(src/api/ladder.py) -- a session in Redis under the key "<scope>:session:<player id>" for LADDER_SESSION_TTL_S. While it is
open (the checks are called by src/api/bots.py):
* a request for an engine move for the player's side (/bots/move, /bots/custom-move) or a position analysis -- a hint;
* a request for a position that has already occurred (the ply does not grow) -- a takeback;
* moves for the opponent by a different bot or a changed config -- opponent substitution;
* at the save (task 43.5): a bot move that is not the reply the server gave for that position (every reply is kept in
  the session, LadderSession.replies) -- bot_move_unverified; the player's win on the bot's time before the bot's base
  time could have run -- time_win_too_early.
Such a game is saved to the archive but does not change the rating or the ladder rung -- the player is shown the reason.
The time control is the server's too (task 39.141): the start keeps the hall's control in the session (no shorter than
LADDER_MIN_BASE_MS), a save with another control is refused as another opponent's (409 ladder_game_mismatch), and a win
on the bot's time is judged by the session's base, never by the save request's. A session without a control (a tab from
before the release, or one the older API rewrote during an update) counts as before, except a win on time: it never does.
The clocks themselves still run in the client: the kept control only bounds how early the bot's flag may be claimed.
Every change of an open session is one WATCH/MULTI on its key (_update, task 39.54): a bot move request racing an
analysis request used to read the session before the analysis marked it and write it back without the mark, so a
client could time its requests to lose the mark; a request that keeps losing the race is refused (FairSessionBusyError,
503) rather than served without its mark.
A new game while the previous one is unfinished counts the previous one as a loss (otherwise unsuccessful
games could simply be abandoned) - once: forfeit_abandoned takes the old session from Redis in one step (GETDEL) before
writing the loss (task 45.6). A previous game with no move of the player is cancelled instead, as "Cancel" would
(task 44.7; Black's opponent moving first is not the player's move, task 39.142). Each session carries the id of the
game it was opened for (session_id, task 39.158): "Cancel" names it, so a cancel from one tab never removes the session
of a game another tab has started since.
A save counts the game once (task 39.232): after the game's row is inserted it claims the session (claim_session, a
compare-and-delete of the same game in one WATCH/MULTI), and only the claimant changes the rating; a second save of the
same game, or a save that a new start's forfeit overtook, is refused (409 ladder_game_missing) and writes nothing; so
is a save that names another game's session_id (a stale tab after a newer start, task 39.237). A failure after the claim
and before the commit puts the session back (restore_session, only into an empty slot).

The same mechanism guards a tournament game (task A.2): the session has its own scope (SCOPES) -- "ladder" or
"tournament" -- the move and analysis checks apply to both. A tournament game session is opened by
tournaments.start_player_game. Whatever closes a tournament game - a save, a forfeit, a withdrawal, a start that finds
its game closed meanwhile - takes back only the session of the games it closed (clear_game_session, tasks 39.153 and
39.154): a player can play several tournaments and has one tournament session.

The ladder rating is the player's ladder_rating and ladder_games fields (User); the module is also called by
src/api/profile.py and
src/services/account.py (erasing progress on account deletion).
"""

import asyncio
import json
import logging
import random
import time
import uuid
from collections.abc import Callable, Collection
from dataclasses import asdict, dataclass, field, fields
from typing import Literal

import chess
from redis.asyncio.client import Pipeline
from redis.exceptions import WatchError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from src.core.errors import DomainError
from src.db import redis as redis_module
from src.models.ladder import LadderBeaten
from src.models.user import User
from src.services import elo
from src.services.bots.archetypes import ARCHETYPES, ARCHETYPES_BY_ID, Archetype
from src.services.bots.calibration import strength_of
from src.services.bots.personality import BotPersonalityConfig

# Lifetime of a fair game session in Redis (seconds): a game does not last longer, an abandoned one disappears by itself.
# The clock of the fair session (task 39.236): a session's started_at and the save's time-win check (src/api/bots.py)
# both read it, so a test that moves it moves both - a start on the global clock and a check on a test one disagreed.
wall_clock = time.time
LADDER_SESSION_TTL_S = 4 * 3600

# The time control a ladder game may be started with (task 39.141): the hall's own bounds (TimeControlPicker - the
# bullet 1+0 preset and the manual option's 1..240 minutes and 0..180 seconds). The minimum is the rule that matters: a
# shorter base would let a client set the bot's clock to a second and claim at once that it flagged.
LADDER_MIN_BASE_MS = 60_000
LADDER_MAX_BASE_MS = 240 * 60_000
LADDER_MAX_INCREMENT_MS = 180_000


@dataclass(frozen=True)
class Rung:
    """
    A ladder rung: the opponent's key, its kind, id, strength and a flag that the strength is measured by calibration
    (otherwise -- declared).
    """
    key: str  # "morphy" or "archetype:rusher"
    kind: str  # "historical" | "archetype"
    id: str  # the bot or archetype id: the client takes the name in the player's language from the catalogue
    rating: int
    measured: bool


@dataclass
class LadderSession:
    """
    A fair game session in Redis: the opponent and the player's colour, the greatest ply and the position of the move request
    (to catch a takeback),
    the "game with a hint" reason and the tournament game id (for the "tournament" scope).
    """
    rung_key: str  # the opponent key: a bot id, "archetype:<id>" or "custom:other"
    color: str  # the player's colour
    started_at: float
    max_ply: int = -1
    last_fen: str | None = None
    assisted: str | None = None
    tournament_game_id: int | None = None
    # The bot's replies the server gave, by the ply of the position it was asked about (task 43.5): a counted game's
    # bot moves must be among these - the client cannot put moves of its own into the bot's mouth. A list: a repeated
    # request for the same position (a retry, React's double effect) may get another reply from a bot with variety,
    # and the client may play either.
    replies: dict[str, list[str]] = field(default_factory=dict)
    # The time control the game was started with (task 39.141, from the ladder start request; a tournament game's is in
    # its row): a ladder save must carry the same, and a win on the bot's time is judged by this base. None - a session
    # without one (started by a client from before the release, or rewritten by the older API during an update).
    base_time_ms: int | None = None
    increment_ms: int | None = None
    # The id of the game this session was opened for (task 39.158): random, written by open_session and returned by the
    # ladder start, so "Cancel" names its game. None - a session a release from before it wrote, or one an older API
    # rewrote during an update (_load drops what it does not know); a cancel takes such a session as the named game's.
    session_id: str | None = None


# A game's session id as open_session writes it (uuid4 hex) - the pattern a cancel's id must match.
SESSION_ID_PATTERN = r"^[0-9a-f]{32}$"

# The session scope: "ladder" -- a ladder game, "tournament" -- a tournament game; the Redis key depends on it.
Scope = str
SCOPES: tuple[Scope, ...] = ("ladder", "tournament")


def rungs() -> list[Rung]:
    """
    Ladder rungs -- all historical bots and all workshop archetypes, including opponents for beginners (task 7 of
    the plan of 18.11: a single ladder from about 350 to 2400) -- in ascending strength: measured if the bot is calibrated,
    otherwise declared.
    """
    from src.api.bots import AVAILABLE_BOTS

    items = [
        Rung(str(b["id"]), "historical", str(b["id"]), *_strength(str(b["id"]), int(str(b["rating"]))))
        for b in AVAILABLE_BOTS
    ]
    items += [Rung(a.key, "archetype", a.id, *_strength(a.key, a.config.target_elo)) for a in ARCHETYPES]
    return sorted(items, key=lambda r: (r.rating, r.key))


def _strength(key: str, declared: int) -> tuple[int, bool]:
    """The opponent's strength: (rating, whether measured by calibration); without a measurement -- the declared one."""
    s = strength_of(key, declared)
    return s.rating, s.measured


def current_index(items: list[Rung], beaten: set[str]) -> int:
    """
    The current rung: the first unpassed one above the strongest passed one. This way an opponent added below an already
    passed one
    does not throw the player back (it is visible as "skipped" and stays available). All passed -- the last rung.
    """
    top = max((i for i, r in enumerate(items) if r.key in beaten), default=-1)
    return next((i for i in range(top + 1, len(items)) if items[i].key not in beaten), len(items) - 1)


RungStatus = Literal["beaten", "current", "skipped", "locked"]


def rung_status(index: int, rung: Rung, current: int, beaten: set[str]) -> RungStatus:
    """beaten -- passed; current -- the current one; skipped -- weaker than the current but not passed; locked -- ahead."""
    if rung.key in beaten:
        return "beaten"
    if index == current:
        return "current"
    return "skipped" if index < current else "locked"


async def beaten_keys(db: AsyncSession, user_id: int) -> set[str]:
    """The player's passed rungs (the ladder_beaten table)."""
    return set((await db.execute(select(LadderBeaten.rung_key).where(LadderBeaten.user_id == user_id))).scalars())


async def current_rung(db: AsyncSession, user: User) -> tuple[int, Rung]:
    """The player's current rung and its number in rungs()."""
    items = rungs()
    index = current_index(items, await beaten_keys(db, user.id))
    return index, items[index]


def opponent_key(bot_id: str, config: BotPersonalityConfig | None) -> str:
    """The key of the opponent for whom a move was requested: a historical id, an archetype (by config match) or "custom"."""
    if bot_id != "custom":
        return bot_id
    for archetype in ARCHETYPES:
        if config is not None and config == archetype.config:
            return archetype.key
    return "custom:other"


def _key(user_id: int, scope: Scope = "ladder") -> str:
    """The Redis key of the player's session in the scope scope."""
    return f"{scope}:session:{user_id}"


def _load(raw: str | bytes) -> LadderSession:
    """
    A stored session. Keys this release does not know are dropped (task 39.141): during an update the old and the new
    API serve side by side for a few seconds, and a session written by the newer one - with a field added since - must
    not make the older one's read fail (TypeError, a 500 for the player's bot move). Its re-write then loses that field,
    which every field added later must allow (the time control of 39.141, base_time_ms and increment_ms, does: without it
    a win on the bot's time simply does not count - never judged by the client's control instead). The other way round,
    this release reading a session an older one wrote works only because every field added later has a default (as
    max_ply, tournament_game_id and the time control do): a new field without one breaks it.
    """
    known = {item.name for item in fields(LadderSession)}
    return LadderSession(**{name: value for name, value in json.loads(raw).items() if name in known})


async def get_session(user_id: int, scope: Scope = "ladder") -> LadderSession | None:
    """The player's open session in the scope scope or None."""
    raw = await redis_module.redis_client.get(_key(user_id, scope))
    if not raw:
        return None
    return _load(raw)


async def _store(user_id: int, session: LadderSession, scope: Scope = "ladder") -> None:
    """Writes the session to Redis and extends its lifetime to LADDER_SESSION_TTL_S."""
    await redis_module.redis_client.set(_key(user_id, scope), json.dumps(asdict(session)), ex=LADDER_SESSION_TTL_S)


async def take_session(user_id: int, scope: Scope = "ladder") -> LadderSession | None:
    """
    Reads and removes the player's session in one step (Redis GETDEL): of two callers at once only one gets it - the
    claim before an effect that must happen once (the forfeit of an abandoned game, task 45.6).
    """
    raw = await redis_module.redis_client.getdel(_key(user_id, scope))
    if not raw:
        return None
    return _load(raw)


# The highest ply a bot is asked about while the player has made no move of their own (task 44.7): White's first bot
# request comes only after White's first move (ply 1), Black's opponent moves first (ply 0). Ladder and tournament games
# start from the standard position, so a session with max_ply <= NO_PLAYER_MOVE_MAX_PLY holds no move of the player.
NO_PLAYER_MOVE_MAX_PLY = 0
# How many times a cancel re-reads the session when a bot move request changed it between the read and the delete.
ABORT_ATTEMPTS = 3


async def abort_unstarted(user_id: int, scope: Scope = "ladder", tournament_game_id: int | None = None,
                          session_id: str | None = None) -> LadderSession | None:
    """
    Cancels the player's game in this scope while they have made no move of their own (owner decision of 08.12.2026,
    task 44.7: if no move has been made, a game can always be cancelled): the session is removed under WATCH, so a bot
    move request racing the cancel either lands first (then the player may have moved: refused) or finds no session.
    Returns the removed session, None when there was none - or, with tournament_game_id, when the session is another
    game's (task 39.156): the check is under the same WATCH, so a session a start of another game wrote meanwhile is never
    removed. With session_id the same holds for a ladder game (task 39.158): a session with another id is another game's,
    and None is returned; a session without one (see LadderSession.session_id) is taken as the named game's. Without
    session_id (a client from before 39.158) the open session is cancelled, whichever game it is. abort_too_late when
    the player has already moved - then the session stays and the usual rules apply (a restart is a forfeit).
    """
    key = _key(user_id, scope)
    for _ in range(ABORT_ATTEMPTS):
        async with redis_module.redis_client.pipeline(transaction=True) as pipe:
            raw = await _watched(pipe, key)
            if not raw:
                return None
            session = _load(raw)
            if tournament_game_id is not None and session.tournament_game_id != tournament_game_id:
                return None
            if session_id is not None and session.session_id not in (None, session_id):
                return None
            if session.max_ply > NO_PLAYER_MOVE_MAX_PLY:
                raise DomainError("abort_too_late")
            pipe.multi()
            pipe.delete(key)
            try:
                await pipe.execute()
            except WatchError:
                continue                                  # a bot move request changed it: decide on the fresh session
            return session
    raise DomainError("abort_too_late")


async def in_fair_session(user_id: int) -> bool:
    """Whether the player has an open session in any scope (a ladder or a tournament game) - one round trip."""
    return any(await redis_module.redis_client.mget([_key(user_id, scope) for scope in SCOPES]))


async def clear_session(user_id: int, scope: Scope = "ladder") -> None:
    """Closes the player's session in the scope scope (the game is over or abandoned)."""
    await redis_module.redis_client.delete(_key(user_id, scope))


async def clear_game_session(user_id: int, tournament_game_ids: Collection[int]) -> bool:
    """
    Closes the player's tournament session only while it is still the session of one of these games (task 39.153): what
    closed them takes back their session, never the one a start of another game wrote (task 39.154). One WATCH/MULTI
    (_apply), so a session written between the read and the removal is decided afresh. Returns whether the session was
    removed.
    """
    removed = await _apply(user_id, "tournament",
                           lambda session: "remove" if session.tournament_game_id in tournament_game_ids else "keep")
    return removed == "remove"


def same_game(session: LadderSession, other: LadderSession) -> bool:
    """
    Whether two reads of a session are of the same game: the id the start gave it (task 39.158) and the moment it opened.
    The marks, the ply and the replies a later request adds do not make it another game.
    """
    return (session.session_id, session.started_at, session.rung_key) == (other.session_id, other.started_at,
                                                                           other.rung_key)


async def claim_session(user_id: int, read: LadderSession) -> LadderSession | None:
    """
    Takes the player's ladder session for a save that has checked the game against `read` (task 39.232): removed in one
    WATCH/MULTI only while it is still the same game (same_game), so of two saves of one game - or a save and a new start
    that forfeits the game (forfeit_abandoned, GETDEL) - exactly one gets it and counts the game. Returns the fresh session
    (with every mark a later request added), None when it is gone or another game's: the game is not counted again.
    """
    taken: list[LadderSession] = []

    def step(session: LadderSession) -> SessionStep:
        if not same_game(session, read):
            return "keep"
        taken[:] = [session]
        return "remove"

    return taken[0] if await _apply(user_id, "ladder", step) == "remove" else None


async def restore_session(user_id: int, session: LadderSession) -> None:
    """
    Puts a claimed session back after the save that claimed it failed before its commit (task 39.232), so the repeat of
    the save (task 41.44) still finds the game open. Only into an empty slot (SET NX): a game the player has started since
    keeps its own session. Its lifetime starts again (LADDER_SESSION_TTL_S), as every change of a session extends it.
    """
    await redis_module.redis_client.set(_key(user_id, "ladder"), json.dumps(asdict(session)), ex=LADDER_SESSION_TTL_S,
                                        nx=True)


async def open_session(
        user_id: int, rung: Rung | str, color: str, scope: Scope = "ladder", tournament_game_id: int | None = None,
        base_time_ms: int | None = None, increment_ms: int | None = None,
) -> LadderSession:
    """
    Opens a fair game session (rung -- a rung or an opponent key), replacing the previous one in this scope; base_time_ms
    and increment_ms - the time control the game starts with (a ladder game's, task 39.141), None - not given.
    """
    key = rung if isinstance(rung, str) else rung.key
    session = LadderSession(rung_key=key, color=color, started_at=wall_clock(), tournament_game_id=tournament_game_id,
                            base_time_ms=base_time_ms, increment_ms=increment_ms, session_id=uuid.uuid4().hex)
    await _store(user_id, session, scope)
    return session


logger = logging.getLogger(__name__)

# How many times a session change is retried when another request of the same player changed the session between the
# read and the write, and the pause between attempts (seconds, times the attempt number, with jitter).
UPDATE_ATTEMPTS = 5
UPDATE_BACKOFF_S = 0.02


class FairSessionBusyError(RuntimeError):
    """
    A session change lost the race UPDATE_ATTEMPTS times: the hint or move is refused (503 game_session_busy, src/main.py)
    rather than served without its mark - the fair-play check fails closed.
    """


async def _watched(pipe: Pipeline, key: str) -> str | None:
    """WATCH the session key and read it - the read a racing write invalidates (the integration test holds it here)."""
    await pipe.watch(key)
    raw = await pipe.get(key)
    return raw.decode() if isinstance(raw, bytes) else raw


# What a step decides about the fresh session (_apply): leave it as it is, write it back changed, or remove it.
SessionStep = Literal["keep", "write", "remove"]


async def _apply(user_id: int, scope: Scope, step: Callable[[LadderSession], SessionStep]) -> SessionStep | None:
    """
    Decides about the fresh session of the scope in one WATCH/MULTI (task 39.54): step may change the session it is
    given and says what to do with it - keep, write (its lifetime extended) or remove. A concurrent write retries the
    step on the session that write left, so a mark another request set is never written over and a session another
    request wrote is never removed unseen. Returns the step done, None when there was no session.
    """
    key = _key(user_id, scope)
    async with redis_module.redis_client.pipeline(transaction=True) as pipe:
        for attempt in range(UPDATE_ATTEMPTS):
            try:
                raw = await _watched(pipe, key)
                if not raw:
                    await pipe.unwatch()
                    return None
                session = _load(raw)
                decided = step(session)
                if decided == "keep":
                    await pipe.unwatch()
                    return decided
                pipe.multi()
                if decided == "write":
                    pipe.set(key, json.dumps(asdict(session)), ex=LADDER_SESSION_TTL_S)
                else:
                    pipe.delete(key)
                await pipe.execute()
                return decided
            except WatchError:
                await asyncio.sleep(random.uniform(0, UPDATE_BACKOFF_S * (attempt + 1)))  # noqa: S311 - jitter, not a secret
    logger.warning("fair-play session change lost the race %d times, request refused: %s", UPDATE_ATTEMPTS, key)
    raise FairSessionBusyError(key)


async def _update(user_id: int, scope: Scope, change: Callable[[LadderSession], bool]) -> None:
    """
    Applies change to the fresh session of the scope (_apply) and extends its lifetime; change returns whether to write.
    No session - nothing to change.
    """
    await _apply(user_id, scope, lambda session: "write" if change(session) else "keep")


def _assist(session: LadderSession, reason: str) -> bool:
    """Marks the game as "with a hint"; the first reason is kept. Always written (the lifetime is extended)."""
    if session.assisted is None:
        session.assisted = reason
    return True


async def note_analysis(user_id: int | None) -> None:
    """An engine position analysis during a ladder or tournament game -- a hint."""
    if user_id is None:
        return
    for scope in SCOPES:
        await _update(user_id, scope, lambda session: _assist(session, "engine_analysis"))


async def note_bot_move_request(user_id: int | None, board: chess.Board, requested_key: str) -> None:
    """A bot move request during a ladder or tournament game: a hint, a takeback or opponent substitution."""
    if user_id is None:
        return
    for scope in SCOPES:
        await _update(user_id, scope, lambda session: _note_move(session, board, requested_key))


def _note_move(session: LadderSession, board: chess.Board, requested_key: str) -> bool:
    """
    Parses a bot move request: for the player -- a hint, the wrong opponent -- substitution, a position no newer than the
    previous -- a takeback; otherwise remembers the ply and the position. Returns whether the session changed.
    """
    player_to_move = (board.turn == chess.WHITE) == (session.color == "white")
    if player_to_move:
        return _assist(session, "engine_hint")
    if requested_key != session.rung_key:
        return _assist(session, "opponent_swapped")
    if board.ply() == session.max_ply and board.fen() == session.last_fen:
        # A repeat of the same request (a retry after a connection failure, React's double effect) -- not a takeback.
        return False
    if board.ply() <= session.max_ply:
        return _assist(session, "takeback")
    session.max_ply = board.ply()
    session.last_fen = board.fen()
    return True


async def note_bot_reply(user_id: int | None, board: chess.Board, requested_key: str, uci: str) -> None:
    """The bot's reply the server gave for this position, kept in the player's ladder or tournament session (task 43.5)."""
    if user_id is None:
        return
    for scope in SCOPES:
        await _update(user_id, scope, lambda session: _note_reply(session, board, requested_key, uci))


def _note_reply(session: LadderSession, board: chess.Board, requested_key: str, uci: str) -> bool:
    """Remembers the reply for the bot's own turn against this session's opponent; anything else is not this game's."""
    player_to_move = (board.turn == chess.WHITE) == (session.color == "white")
    if player_to_move or requested_key != session.rung_key or board.ply() > MAX_REPLY_PLY:
        return False
    given = session.replies.setdefault(str(board.ply()), [])
    if uci in given:
        return False
    given.append(uci)
    return True


# Why a counted game's result is not taken as the board says (task 43.5) - the same mark as a hint or a takeback:
# a tournament loss, a ladder game without a climb.
UNVERIFIED_BOT_MOVE = "bot_move_unverified"
# The session keeps replies only up to this ply: a real game never gets there, and a client sending made-up deep
# positions cannot grow the session without bound (a move past it is simply unverified).
MAX_REPLY_PLY = 1000
UNEARNED_TIME_WIN = "time_win_too_early"


def unverified_bot_move(session: LadderSession, moves_uci: list[str], player_color: str) -> bool:
    """
    Whether a bot move of the submitted game is not the reply the server gave for that position (from the standard
    start, as ladder and tournament games are): a forged move, or one the bot was never asked for.
    """
    board = chess.Board()
    for uci in moves_uci:
        bot_turn = (board.turn == chess.WHITE) != (player_color == "white")
        if bot_turn and uci not in session.replies.get(str(board.ply()), []):
            return True
        try:
            board.push_uci(uci)
        except ValueError:
            return True
    return False


def time_win_possible(session: LadderSession, bot_base_ms: int | None, now: float) -> bool:
    """
    A bot can lose on time only once its whole base time could have run: not before bot_base_ms have passed since the
    game's session opened (the bot's clock cannot run faster than the wall clock) - an instant "the bot flagged" claim is
    refused. bot_base_ms is the server's, never the save request's (task 39.141): a ladder session's or a tournament
    game's; None - the server does not know it (a session without a control), so a win on the bot's time never counts.
    """
    return bot_base_ms is not None and (now - session.started_at) * 1000 >= bot_base_ms


def control_matches(session: LadderSession, base_time_ms: int, increment_ms: int) -> bool:
    """
    Whether a saved game's time control is the one its ladder session was started with (task 39.141). A session without
    one has nothing to compare: its game counts as before, except a win on the bot's time (time_win_possible).
    """
    return session.base_time_ms is None or (session.base_time_ms, session.increment_ms) == (base_time_ms, increment_ms)


def expected_score(rating: int, opponent: int) -> float:
    """The player's expected result by the Elo formula (0..1)."""
    return elo.expected_score(rating, opponent)


# Why a game was not counted for the ladder: codes, the text in the player's language is in the client catalogue
# (ladder.reasons).
LADDER_REASONS = ("engine_analysis", "engine_hint", "opponent_swapped", "takeback", "bot_move_unverified",
                  "time_win_too_early")


@dataclass
class LadderOutcome:
    """
    The game result for the player: whether counted (counted, otherwise reason), the change and the new rating, the rung and
    the promotion.
    """

    counted: bool
    reason: str | None  # one of LADDER_REASONS
    delta: int
    rating: int
    step: int
    promoted: bool
    opponent: str  # the rung key: "morphy" or "archetype:rusher"


async def apply_result(db: AsyncSession, user: User, rung: Rung, score: float, assisted: str | None) -> LadderOutcome:
    """
    Changes the player's rating and marks the rung as passed (without commit). score -- the player's points: 1, 1/2 or 0. A
    rung is credited by a win over the current opponent; a game with a hint (assisted) changes nothing. The player's row is
    read again under its lock first (task 39.232). Each game reaches it once: a save claims the game's session
    (claim_session), a new start takes it (forfeit_abandoned).
    """
    items = rungs()
    beaten = await beaten_keys(db, user.id)
    current = current_index(items, beaten)
    if assisted:
        return LadderOutcome(False, assisted, 0, user.ladder_rating, current, False, rung.key)
    # The rating is a read-modify-write of the player's row: read it fresh under the row's lock (task 39.232; FOR NO KEY
    # UPDATE, like every users lock), so a ladder result committed since the row was loaded is not written over.
    await db.refresh(user, with_for_update={"key_share": True})
    # The ladder's own Elo (elo.LADDER): more mobile for the first games.
    k = elo.LADDER.k_factor(user.ladder_rating, user.ladder_games)
    delta = round(k * (score - expected_score(user.ladder_rating, rung.rating)))
    # Never below the ladder's floor.
    user.ladder_rating = elo.LADDER.bounded(user.ladder_rating + delta)
    user.ladder_games += 1
    promoted = score == 1.0 and items[current].key == rung.key and rung.key not in beaten
    if promoted:
        db.add(LadderBeaten(user_id=user.id, rung_key=rung.key))
        beaten.add(rung.key)
        current = current_index(items, beaten)
    return LadderOutcome(True, None, delta, user.ladder_rating, current, promoted, rung.key)


async def forfeit_abandoned(db: AsyncSession, user: User) -> LadderOutcome | None:
    """
    The player opens a new ladder game: a started game they abandoned (a move of the player was made, max_ply above
    NO_PLAYER_MOVE_MAX_PLY) counts as a loss, written and committed here. None - nothing to forfeit (no session, no move
    of the player yet, an unknown rung). A game without the player's move is cancelled by the new start, as abort_unstarted
    cancels it (task 44.7): playing Black, the opponent's first move (max_ply 0) used to take ladder rating (cold audit
    23.12.2026, task 39.142). The old session is taken (take_session) before the loss is written (task 45.6): two starts
    at once, or a start retried after the new session failed to open, forfeit the game once; if writing the loss fails,
    the game goes unforfeited rather than twice.
    """
    previous = await take_session(user.id)
    if previous is None or previous.max_ply <= NO_PLAYER_MOVE_MAX_PLY:
        return None
    found = find_rung(previous.rung_key)
    if found is None:
        return None
    outcome = await apply_result(db, user, found[1], score=0.0, assisted=previous.assisted)
    await db.commit()
    return outcome


def find_rung(key: str) -> tuple[int, Rung] | None:
    """The rung by key and its number in rungs(); None -- there is no such opponent."""
    for index, rung in enumerate(rungs()):
        if rung.key == key:
            return index, rung
    return None


def archetype_for(rung: Rung) -> Archetype | None:
    """The workshop archetype for an archetype rung; for a historical bot None."""
    return ARCHETYPES_BY_ID[rung.id] if rung.kind == "archetype" else None
