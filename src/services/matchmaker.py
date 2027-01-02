# --- FILE: src/services/matchmaker.py ---
"""
Lobby, auto-matching, private invitations and the start of PvP games.

Invariants:
- a player cannot take part in two games at once: before the start the active game of both is checked,
  and the players themselves are reserved in Redis while the game is being created
  (SET NX), so that two tabs / two workers do not start two games in parallel;
- the rating is taken from the DB at the moment of matching, not from the user object cached by a
  long-lived WebSocket session;
- the rating range of a challenge is respected: auto-matching pairs only mutually suitable players,
  and with manual acceptance the accepting player's rating must fall within the challenge range; the range of a
  waiting challenge widens with its wait (task 35.14, src/services/matchmaking_rules.py);
- players blocked either way are never paired: not by auto-matching, not by accepting a lobby challenge, not by an
  invitation link (task 35.14, src/services/contact_rules.py);
- colours are drawn from the matchmaker's own random source (Matchmaker.rng), so tests fix them with a seed;
- a closing account (deletion requested, account_state.open_account) starts no game: its lobby challenge and its links
  are dead (tasks 42.11, 51.4);
- no database transaction is open while a start talks to the players (task 51.4): everything is read and committed
  before match_found and the pings are sent, so a slow socket never holds a pool connection;
- the fair-play flag takes a rated challenge down in one transaction under WATCH and tells the player's tabs
  (challenge_withdrawn, task 39.189); a casual challenge stays, even one published while the flag was being set.

Atomicity between workers is provided by Redis: a challenge or an invitation is "captured" by the one
whose DELETE of the key returned 1.

Where the data lives. Redis:
- ``queue:{base_ms}:{inc_ms}`` and ``queue:{base_ms}:{inc_ms}:casual`` -- challenge queues of one time control
  (ZSET: player -> rating at the moment of publication); rated and friendly ones are separate;
- ``queue:prefs:{user_id}`` -- the player's challenge parameters (HASH); a player has at most one challenge;
- ``active_queues`` -- names of the queues that have challenges (SET): the lobby list is built from it; an empty queue is
  pruned under WATCH on leave and on a lobby read (task 42.5 - it used to grow without bound);
- ``matchmaking:reserve:{user_id}`` -- the player's reservation while a game starts (lives RESERVATION_TTL_MS);
- ``invite:{code}`` -- an invitation by link (JSON, lives INVITE_TTL_S); ``target_ids`` in it -- the players it was sent
  to as a direct challenge (address_invite): an accept by one of them rechecks contact_rules.may_invite (task 51.5);
- ``invites_by:{user_id}`` -- the author's live link codes (ZSET, score - the moment the link dies): past INVITE_MAX_LIVE
  the oldest are withdrawn (task 39.108); an accepted or withdrawn link leaves it at once, an expired one on the next link.
PostgreSQL: the game record is created in ``games``; players' ratings are read from ``users`` by time control
category (src/services/rating.classify_time_control). The lobby list a signed-in viewer reads carries, on each rated
challenge of another player, what it would give the viewer for a win, a draw and a loss (add_lobby_stakes, task 53.13).
The state of a running game in Redis is created by src/services/game_state.py (``initialize_game``). Player actions come
from src/api/websockets.py.
"""

import asyncio
import functools
import hashlib
import hmac
import json
import logging
import random
import secrets
import string
import time
import uuid
from collections.abc import AsyncIterator, Awaitable, Callable, Collection, Iterable
from contextlib import asynccontextmanager
from contextvars import ContextVar
from typing import TYPE_CHECKING, Any

import chess
from redis.exceptions import WatchError
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from src.core import constant_time
from src.core.config import settings
from src.core.errors import DomainError
from src.core.observability import GAME_START_PHASE_SECONDS, PhaseTimer
from src.core.types import JsonObject
from src.db.redis import delete_hash_if_field_equal, delete_if_equal, hset_if_absent, pexpire_if_equal
from src.db.session import AsyncSessionLocal, end_reads
from src.models.active_game import ActiveGamePlayer
from src.models.game import Game, GameStatus
from src.models.user import RatingCategory, User
from src.services import account_state, contact_rules, drain, kid_mode, lag_probe, player_marks
from src.services.game_engine import game_variant, starting_side
from src.services.matchmaking_rules import widened
from src.services.odds import pgn_header
from src.services.rating import classify_time_control, rated_game, rating_stakes

if TYPE_CHECKING:  # types only: both modules import this one on use
    from src.services.connection_manager import ConnectionManager
    from src.services.game_state import GameStateManager

logger = logging.getLogger(__name__)
# The table whose primary key refuses a second live game of a player (task 35.6): its violation means "busy".
LIVE_SLOT_KEY = "active_game_players"

# The player's reservation while a game starts: released right after the start; the TTL is needed so that a crashed process
# does not
# block the player for longer than 15 seconds.
RESERVATION_TTL_MS = 15_000
# How long a join waits for a start already holding the player's reservation (another channel's accept, an invitation, a
# rematch) to finish, and how often it looks (audit 39.85): a start takes well under this; a reservation held longer is
# treated as no start, as before.
START_SETTLE_S = 2.0
# How old the previous pass's sightings of queue entries without a challenge may be (task 39.217): two passes of the
# leader's reconciliation (game_state.RECONCILE_INTERVAL_MS, 30 s; tests/test_matchmaker_paths.py keeps them in step).
SIGHTING_MAX_AGE_S = 60.0
# Refusals of an acceptance that stay true for the rest of a join (task 39.217): the second look skips such candidates.
# players_busy and challenge_gone are left out on purpose - they pass when a start in progress settles (a failed start
# puts its challenge back), and the second look exists to try those again after START_SETTLE_S.
LASTING_REFUSALS = frozenset({"opponent_in_game", "player_not_found", "rating_out_of_range", "own_challenge",
                              "self_play"})
START_SETTLE_POLL_S = 0.05
INVITE_TTL_S = 900  # an invitation by link is valid for 15 minutes
# The most links one author keeps alive at once (task 39.108): past it the oldest is withdrawn, nothing is refused. It
# bounds what one account holds in Redis, which runs without eviction - a full memory stops the games' state too.
INVITE_MAX_LIVE = 20
# How many times address_invite rereads a link another client wrote between its read and its write (WATCH/MULTI).
INVITE_ADDRESS_ATTEMPTS = 3
# How many times a withdrawal re-reads a link that changed under its compare-and-delete (task 39.210): an addressing by the
# author's other tab rewrites the value; the delete then follows the newer one.
INVITE_CANCEL_ATTEMPTS = 3
UNBOUNDED_MAX_RATING = 10_000  # the upper bound of the "unlimited" range (above any rating)

# The allowed time control of a game between humans: from 15 seconds to 3 hours per game, increment up to 3 minutes per move.
MIN_BASE_TIME_MS = 15_000
MAX_BASE_TIME_MS = 3 * 60 * 60 * 1000
MAX_INCREMENT_MS = 180_000


# The invitation link code: length and alphabet (letters and digits, without characters resembling "-" and "_").
INVITE_CODE_LENGTH = 8
INVITE_CODE_ALPHABET = string.ascii_letters + string.digits



def _reserve_key(user_id: int) -> str:
    """The player's reservation while a game starts (``matchmaking:reserve:{user_id}``, see the module description)."""
    return f"matchmaking:reserve:{int(user_id)}"

class MatchmakingError(DomainError):
    """An expected matchmaking refusal: a code from the registry src/core/errors.py and its parameters."""


def default_rating_window(rating: int) -> tuple[int, int]:
    """
    The default range if the client did not send its own: rating +- MATCHMAKING_DEFAULT_RATING_RANGE (setting
    src/core/config.py; 0, the default, means no limit).
    """
    spread = int(settings.MATCHMAKING_DEFAULT_RATING_RANGE)
    if spread <= 0:
        return 0, UNBOUNDED_MAX_RATING
    return max(0, rating - spread), rating + spread


def normalize_rating_window(min_rating: int | None, max_rating: int | None, rating: int) -> tuple[int, int]:
    """
    The opponent rating range for a challenge: the client's bounds, a missing one from the default range; negative
    values are raised to 0, swapped bounds are put in order.
    """
    default_min, default_max = default_rating_window(rating)
    lo = default_min if min_rating is None else max(0, int(min_rating))
    hi = default_max if max_rating is None else max(0, int(max_rating))
    return (lo, hi) if lo <= hi else (hi, lo)


def validate_time_control(base_time_ms: int, increment_ms: int) -> tuple[int, int]:
    """A time control in milliseconds; outside MIN_BASE_TIME_MS...MAX_INCREMENT_MS -- refusal invalid_time_control."""
    base_ms, inc_ms = int(base_time_ms), int(increment_ms)
    if not MIN_BASE_TIME_MS <= base_ms <= MAX_BASE_TIME_MS or not 0 <= inc_ms <= MAX_INCREMENT_MS:
        raise MatchmakingError("invalid_time_control")
    return base_ms, inc_ms


# A player's own cancel of their challenge (withdraw) is remembered this long: a failed start that took the challenge
# meanwhile does not put it back (review of #840).
WITHDRAWN_TTL_S = 60


def _withdrawn_key(uid: int) -> str:
    return f"queue:withdrawn:{int(uid)}"


# The event a player's tabs get when the server takes their lobby challenge down on its own (task 39.189: the fair-play
# flag withdraws a rated one). Not queue_left, the answer to the tab's own leave_queue: a late answer to an earlier cancel
# would end a search the tab has started since.
CHALLENGE_WITHDRAWN_EVENT = "challenge_withdrawn"
# How many times the flag's withdrawal reads a challenge again after it changed under the WATCH; a challenge still
# changing after that is being replaced by the player, and a new one is casual (rated_game reads the flag).
WITHDRAW_ATTEMPTS = 3


def _queue_name(base_ms: int, inc_ms: int, rated: bool) -> str:
    """Rated and friendly challenges lie in different queues and are never paired with each other."""
    return f"queue:{base_ms}:{inc_ms}" if rated else f"queue:{base_ms}:{inc_ms}:casual"


def _prefs_rated(prefs: JsonObject) -> bool:
    """Whether a challenge is rated by its parameters from Redis; a challenge without the ``rated`` field counts as rated."""
    return str(prefs.get("rated", "1")) != "0"


def _prefs_queue(prefs: JsonObject) -> str:
    """
    The queue a challenge belongs to by its own parameters (queue:prefs:{id}). An entry found in another queue is a ghost
    (task 39.220): two tabs publishing different challenges at the same moment interleave join_queue's separate writes,
    and the player stays listed in the first tab's queue with the second tab's parameters.
    """
    return _queue_name(int(prefs.get("base_time_ms", 180000)), int(prefs.get("increment_ms", 0)), _prefs_rated(prefs))


# Hex characters of a lobby challenge ticket (task 39.214a): 96 bits, not guessable, short in a URL.
TICKET_CHARS = 24


def challenge_ticket(user_id: int, published_at: str) -> str:
    """
    The opaque handle of one lobby challenge (task 39.214a, external review of 27.12): an HMAC of the challenger and the
    challenge's publication time under SECRET_KEY. A hidden child's lobby row carries it instead of the user id, so a
    stranger can accept the challenge (the openness rule) without a number that follows the child from challenge to
    challenge: every new challenge has a new publication time and so a new ticket; a challenge put back after a failed
    start keeps its row and its ticket.
    """
    message = f"lobby-challenge:{int(user_id)}:{published_at}".encode()
    return hmac.new(settings.SECRET_KEY.encode(), message, hashlib.sha256).hexdigest()[:TICKET_CHARS]


def add_lobby_stakes(rows: list[JsonObject], viewer: User) -> list[JsonObject]:
    """
    The lobby's challenges with what accepting each would give the viewer (task 53.13): a row gets "stakes", the
    viewer's rating change for a win, a draw and a loss in the challenge's category (rating.rating_stakes), when the
    game would be rated - the challenge asks for it and the viewer carries no fair-play flag (rated_game; a flagged
    challenger's challenge is published as casual already) - the challenge is someone else's, and its rating is shown.
    A child the viewer may not see has no rating in the row, and stakes would give it away: call this after
    kid_mode.mask_hidden_players. Changes the rows in place and returns them.

    The row carries the challenger's rating and rated flag as published with the challenge; the game reads both fresh
    at its start, so a rating moved meanwhile shifts the real change by a point or two, and a challenger flagged after
    publishing gets a casual game (the follow-up is recorded under task 53.13 in ToDo.md).
    """
    for row in rows:
        if row.get("rating") is None or row.get("hidden") or row.get("user_id") == viewer.id:
            continue
        if not rated_game(bool(row.get("rated")), viewer):
            continue
        category = row["category"]
        row["stakes"] = rating_stakes(viewer.rating_for(category), viewer.games_played_for(category), row["rating"])
    return rows


def _ratings_compatible(rating_a: int, window_a: tuple[int, int], rating_b: int, window_b: tuple[int, int]) -> bool:
    """Mutual match: each player's rating falls within the other's range (bounds inclusive)."""
    return window_a[0] <= rating_b <= window_a[1] and window_b[0] <= rating_a <= window_b[1]



CHESS960_POSITIONS = 960  # the starting placements of Fischer chess, numbered 0-959
VARIANTS = ("standard", "chess960")  # game variants by invitation; an unknown value is replaced with standard


def chess960_start(number: int | None = None) -> str:
    """
    The starting position of a Fischer game (21.3) in Shredder-FEN: random of 960 or by number. The random number comes
    from the system's secure source (secrets), not the module random, whose sequence can be reconstructed from what it
    gave out before - a player must not be able to predict the next placement (task 42.17).
    """
    from src.services.game_engine import fen_of

    board = chess.Board.from_chess960_pos(secrets.randbelow(CHESS960_POSITIONS) if number is None else number)
    return fen_of(board)


def _odds_start(invite: JsonObject, creator_id: int, white_id: int) -> JsonObject | None:
    """
    The starting position and time of a game with odds or a Fischer game from an invitation -- when colours are already
    assigned.
    A 960 game has no odds and no rating; the placement is chosen by the server at the moment of the start (one for both
    players).
    "Hourglass" -- ordinary position and time, the hourglass flag changes how the clock runs (src/services/game_state.py).
    """
    from src.services.odds import HOURGLASS, odds_fen, odds_times

    if invite.get("variant") == "chess960":
        base_ms = int(invite.get("base_time_ms", 180000))
        return {"start_fen": chess960_start(), "white_time_ms": base_ms, "black_time_ms": base_ms, "kind": "chess960"}
    kind = invite.get("odds_kind") or ""
    if not kind:
        return None
    creator_white = creator_id == white_id
    giver_white = creator_white if invite.get("odds_giver", "creator") == "creator" else not creator_white
    giver = chess.WHITE if giver_white else chess.BLACK
    white_ms, black_ms = odds_times(kind, giver, int(invite.get("base_time_ms", 180000)))
    return {"start_fen": odds_fen(kind, giver), "white_time_ms": white_ms, "black_time_ms": black_ms, "kind": kind,
            "hourglass": kind == HOURGLASS, "giver": "white" if giver_white else "black"}



# The steps of a game's start, timed into regence_game_start_phase_seconds (task 40.7, load run 11). Each name means one
# kind of work on every path: invite - the drain check, the acceptor's not-in-game check, taking a private invitation and
# its contact checks (Redis and PostgreSQL); challenge - accept_challenge up to the take of the challenge: reservations,
# the challenger's preferences, the acceptor's rating, the block and account reads and the take (Redis and PostgreSQL);
# reserve - start_pvp_game's drain check, reservations and not-in-game checks (Redis only); accounts - both accounts read
# open; queues - both players off the queues and other games' spectator lists; create - the game row and its commit;
# redis_state - the live state in Redis; notify - match_found and the lag-probe pings to both players. An arena round's
# game (launch_prepared_game) reports queues, redis_state and notify only: its row is committed with the whole round. A
# start refused on the way reports nothing.
START_PHASES = ("invite", "challenge", "reserve", "accounts", "queues", "create", "redis_state", "notify")
_start_phases: ContextVar[PhaseTimer | None] = ContextVar("start_phases", default=None)


def _start_lap(phase: str) -> None:
    """Notes the time since the start's previous step under phase, when a start is being timed."""
    timer = _start_phases.get()
    if timer is not None:
        timer.lap(phase)


def _timed_start[**P, R](start: Callable[P, Awaitable[R]]) -> Callable[P, Awaitable[R]]:
    """
    Times a start's steps (START_PHASES): the outermost timed call owns the timer and reports it when the start
    succeeds; a start that calls another (an invitation starts through start_pvp_game) laps into the same timer. The
    timer is closed when its start ends, so a task begun inside the start (it copies the context) never laps into it
    later, and a start that task makes times itself. The report never fails a start that succeeded: the game exists
    and match_found is sent by then (audit 39.254, as the finish guards its own metrics).
    """
    @functools.wraps(start)
    async def timed(*args: P.args, **kwargs: P.kwargs) -> R:
        outer = _start_phases.get()
        if outer is not None and not outer.closed:
            return await start(*args, **kwargs)
        timer = PhaseTimer(GAME_START_PHASE_SECONDS)
        token = _start_phases.set(timer)
        try:
            result = await start(*args, **kwargs)
            try:
                timer.report()
            except Exception:
                logger.exception("A game started through %s, but its start-phase metrics failed", start.__qualname__)
            return result
        finally:
            timer.close()
            _start_phases.reset(token)
    return timed


class Matchmaker:
    """Manager of open challenges, automatic pairing and private links."""

    def __init__(self, rng: random.Random | None = None, clock: Callable[[], float] = time.time):
        # The random source of colours and Fischer positions (a seeded one in tests) and the clock of challenge waits.
        self.rng = rng or random.SystemRandom()
        self.clock = clock
        # Queue entries the last prune pass found without a challenge row (task 39.206): dropped if the next sees them so.
        self._entries_without_settings: set[tuple[str, int]] = set()
        self._sightings_at = 0.0   # self.clock() of the pass that made them (task 39.217)

    def _waiting_window(self, prefs: JsonObject) -> tuple[int, int]:
        """A published challenge's rating window, widened by how long it has waited (matchmaking_rules.widened)."""
        window = (int(prefs.get("min_rating", 0)), int(prefs.get("max_rating", UNBOUNDED_MAX_RATING)))
        published = float(prefs.get("published_at", self.clock()))
        return widened(window, self.clock() - published, UNBOUNDED_MAX_RATING)

    @property
    def redis(self) -> Any:
        from src.db.redis import redis_client
        return redis_client

    @property
    def _state_manager(self) -> GameStateManager:
        from src.services.game_state import state_manager
        return state_manager

    # ------------------------------------------------------------------ helpers

    @asynccontextmanager
    async def _session(self, db: AsyncSession | None) -> AsyncIterator[AsyncSession]:
        """The calling code's session, and if none was passed -- its own short one, closed on exit."""
        if db is not None:
            yield db
        else:
            async with AsyncSessionLocal() as session:
                yield session

    async def _fresh_user(self, session: AsyncSession, user_id: int) -> User | None:
        """Re-reads the user from the DB bypassing the identity map (the rating may have changed)."""
        return await session.get(User, int(user_id), populate_existing=True)

    @staticmethod
    async def _fresh_users(session: AsyncSession, *user_ids: int) -> dict[int, User]:
        """The players by id, re-read from the DB bypassing the identity map, in one query (task 40.7); a missing id is
        absent from the answer."""
        rows = await session.scalars(select(User).where(User.id.in_({int(uid) for uid in user_ids}))
                                     .execution_options(populate_existing=True))
        return {user.id: user for user in rows}

    async def _fresh_rating(self, session: AsyncSession, user_id: int, category: RatingCategory) -> int | None:
        user = await self._fresh_user(session, user_id)
        return user.rating_for(category) if user else None

    @staticmethod
    async def _account_open(session: AsyncSession, user_id: int) -> bool:
        """Whether the account exists and is open: not deleted, no deletion requested (account_state.open_account)."""
        found = await session.scalar(select(User.id).where(User.id == int(user_id), *account_state.open_account()))
        return found is not None

    @staticmethod
    async def _accounts_open(session: AsyncSession, user_ids: Iterable[int]) -> bool:
        """Whether every one of the accounts exists and is open (_account_open), read in one query (task 40.7)."""
        wanted = {int(uid) for uid in user_ids}
        found = await session.scalars(select(User.id).where(User.id.in_(wanted), *account_state.open_account()))
        return set(found) == wanted

    async def _author_open(self, user_id: int, db: AsyncSession | None) -> bool:
        """Whether the account is open, read in the caller's session (or a short own one) - after a refused start."""
        async with self._session(db) as session:
            return await self._account_open(session, user_id)

    async def busy_ids(self, session: AsyncSession, *user_ids: int) -> set[int]:
        """
        The players among user_ids a live game holds now - the Redis current-game key (game_state.py) or a live slot
        (active_game_players), the two checks prepare_round_game refuses on - each confirmed by the database: the game is
        still in progress there. A stale Redis key whose game has finished never makes a free player forfeit. Used after a
        refused round start to tell the busy side from the free one (arena._score_unplayed, P2-13).
        """
        held = {uid: game_id for uid in user_ids if (game_id := await self._state_manager.get_active_game_id(uid))}
        slots = (await session.execute(
            select(ActiveGamePlayer.user_id, ActiveGamePlayer.game_id).where(ActiveGamePlayer.user_id.in_(user_ids))
        )).all()
        candidates = {(uid, game_id) for uid, game_id in [*held.items(), *slots]}
        live = set((await session.scalars(select(Game.id).where(
            Game.id.in_({game_id for _, game_id in candidates}), Game.status == GameStatus.IN_PROGRESS))).all())
        return {uid for uid, game_id in candidates if game_id in live}

    async def _ensure_not_in_game(self, user_id: int, *, is_self: bool) -> None:
        """
        Refusal if the player has a running game (key user:{id}:current_game, game_state.py): self_in_game -- when
        it is the requester himself, opponent_in_game -- when it is his opponent.
        """
        if await self._state_manager.get_active_game_id(user_id) is not None:
            if is_self:
                raise MatchmakingError("self_in_game")
            raise MatchmakingError("opponent_in_game")

    @staticmethod
    async def _claim_live_slots(session: AsyncSession, game_id: int, *user_ids: int) -> None:
        """
        Adds the active_game_players rows of a new game. A row left by a game that is no longer in progress (a crash between
        the game's end and the row's removal) is removed first, so a stale row never locks a player out; a row of a game
        still in progress stays and the commit fails with the primary key - the player is busy.
        """
        # Both players' rows in one read (task 40.7); in id order: two starts that share players then take their rows in the
        # same order and cannot deadlock (review of 42.2 - an arena round and a normal start at once).
        held = {row.user_id: row for row in await session.scalars(
            select(ActiveGamePlayer).where(ActiveGamePlayer.user_id.in_(set(user_ids))))}
        for user_id in sorted(user_ids):
            existing = held.get(user_id)
            if existing is not None:
                live = await session.get(Game, existing.game_id)
                if live is None or live.status != GameStatus.IN_PROGRESS:
                    await session.delete(existing)
                    await session.flush()
            session.add(ActiveGamePlayer(user_id=user_id, game_id=game_id))

    async def _reserve_players(self, *user_ids: int) -> str:
        """
        Reserves the players while a game starts (SET NX with a common token); if someone is busy -- rolls back the already
        taken reservations and refuses with players_busy. Returns the token for ``_release_players``.
        """
        token = uuid.uuid4().hex
        reserved: list[int] = []
        for uid in sorted({int(u) for u in user_ids}):
            ok = await self.redis.set(_reserve_key(uid), token, nx=True, px=RESERVATION_TTL_MS)
            if not ok:
                await self._release_players(token, *reserved)
                raise MatchmakingError("players_busy")
            reserved.append(uid)
        return token

    @asynccontextmanager
    async def holding(self, user_id: int) -> AsyncIterator[Callable[[], Awaitable[bool]]]:
        """
        Holds the player's start reservation for a change no game may start during (task 39.214: closing the account).
        A reserved start in progress refuses it with players_busy; while it is held, every start that reserves (the
        lobby, invites, rematches, arena "Play") refuses with players_busy. Yields still_held(): whether the reservation
        is still this holder's - it lapses after RESERVATION_TTL_MS, and a start may have reserved since, so a holder
        slower than that checks before it commits (task 39.218). The check renews the reservation in the same step
        (compare and PEXPIRE), so it cannot lapse between a True answer and the holder's commit. The starts without a
        reservation (rounds, correspondence, simuls) meet the closing on the account lock instead
        (account_state.lock_open_accounts).
        """
        token = await self._reserve_players(user_id)

        async def still_held() -> bool:
            return await pexpire_if_equal(self.redis, _reserve_key(user_id), token, RESERVATION_TTL_MS)

        try:
            yield still_held
        finally:
            await self._release_players(token, user_id)

    async def _settled_game(self, user_id: int, db: AsyncSession | None = None) -> int | None:
        """
        The player's live game once a start holding their reservation has finished (it sets the game, then releases the
        reservation), waiting at most START_SETTLE_S; None - no game, the start failed or none was running. The caller's
        session ends its read transaction first (task 39.88, class 3): the wait must not hold a pool connection idle in a
        transaction for up to START_SETTLE_S. The callers (the lobby join over the socket and over HTTP) have only read by
        then: end_reads commits, so a caller with pending writes would have them committed here.
        """
        if db is not None:
            await end_reads(db)
        for _ in range(round(START_SETTLE_S / START_SETTLE_POLL_S)):
            if await self.redis.get(_reserve_key(user_id)) is None:
                break
            await asyncio.sleep(START_SETTLE_POLL_S)
        return await self._state_manager.get_active_game_id(user_id)

    async def is_engaged(self, user_id: int) -> bool:
        """Whether the player has a live game or is being started into one right now (their reservation is held)."""
        if await self._state_manager.get_active_game_id(int(user_id)) is not None:
            return True
        return await self.redis.get(_reserve_key(user_id)) is not None

    async def _release_players(self, token: str, *user_ids: int) -> None:
        """
        Releases the reservation, but only one's own (by token): an expired reservation already taken by another start is not
        touched.
        """
        for uid in {int(u) for u in user_ids}:
            await delete_if_equal(self.redis, _reserve_key(uid), token)   # compare and delete at once

    # ------------------------------------------------------------------ lobby

    async def join_queue(
            self,
            user_id: int,
            username: str,
            rating: int,
            base_time_ms: int,
            increment_ms: int,
            min_rating: int | None = None,
            max_rating: int | None = None,
            db: AsyncSession | None = None,
            rated: bool = True,
            provisional: bool = False,
    ) -> int | None:
        """
        Immediately pairs with a suitable challenge from the lobby (the nearest by rating, with mutually
        suitable ranges) or publishes its own challenge. Returns game_id or None.
        rating must be fresh (the calling code re-reads the user from the DB); provisional - that rating is still
        provisional (rating.is_provisional), shown as "?" beside it in the lobby (task 46.6).

        Candidates are taken only from the queue of the same time control and the same type (rated / friendly).
        A candidate's rating is the one with which they published the challenge. Publishing a new challenge removes the
        player's previous
        challenge: a player has at most one challenge in the lobby. After publishing, the lobby is read once more (task
        39.206, external review 27.12): two players asking at the same moment each read it before the other's challenge
        was there, and both waited on each other; now one accepts the other's (the reservation lets only one of two
        crossing acceptances through, and the other gets that game).
        """
        await drain.ensure_accepting_games()  # no new live game while the server drains (task 35.10)
        uid = int(user_id)
        rating = int(rating)
        base_ms, inc_ms = validate_time_control(base_time_ms, increment_ms)
        window = normalize_rating_window(min_rating, max_rating, rating)
        queue_name = _queue_name(base_ms, inc_ms, rated)

        await self._ensure_not_in_game(uid, is_self=True)

        refused: set[int] = set()      # candidates the first look lost for good: the second look skips them (39.217)
        matched = await self._accept_a_waiting_challenge(uid, rating, window, queue_name, db, refused=refused)
        if matched is not None:
            return matched

        # The client joins over the socket and over HTTP at once (audit 39.85): while the other channel is starting a
        # game for this player (their reservation is held), a challenge published here would be a ghost in the lobby.
        # The start is waited for: a game it made answers self_in_game, a start that failed leaves the join to go on.
        if await self._settled_game(uid, db) is not None:
            raise MatchmakingError("self_in_game")
        await self.leave_queue(uid)
        await self.redis.delete(_withdrawn_key(uid))      # a new challenge: an earlier cancel no longer applies
        # The row first, then the queue entry (Opus review of 39.220): the leader's prune drops an entry whose row is
        # missing or names another queue under WATCH on that row, so it never sees this entry before its row - a drop
        # that read the old or no row either aborts on this write or ran before the entry existed.
        await self.redis.hset(f"queue:prefs:{uid}", mapping={
            "user_id": str(uid),
            "username": str(username),
            "rating": str(rating),
            "min_rating": str(window[0]),
            "max_rating": str(window[1]),
            "base_time_ms": str(base_ms),
            "increment_ms": str(inc_ms),
            "rated": "1" if rated else "0",
            "provisional": "1" if provisional else "0",
            # When the challenge was published: its rating window widens with the wait (task 35.14).
            "published_at": str(self.clock()),
        })
        # The challenge, then the queue's listing (review of 42.5): _prune_queue watches the queue, so a prune that lands
        # between the two writes either sees the challenge or is overtaken by the SADD - the player is never hidden.
        await self.redis.zadd(queue_name, {str(uid): rating})
        await self.redis.sadd("active_queues", queue_name)
        # A cancel that came between the mark's delete and these writes (the HTTP fallback while the socket joins) found
        # no challenge to take down; its mark says so - the challenge just published goes (task 39.206).
        if await self.redis.exists(_withdrawn_key(uid)):
            await self.leave_queue(uid)
            return await self._settled_game(uid, db)     # an acceptor may have taken it just before: that game stands
        # Write, then check: a start that began after the check above (or accepted this very challenge) holds the
        # reservation or has set the player's game by now - it is waited for, and if it made a game the challenge is
        # taken down and the caller gets that game, as for a match found here.
        started = await self._settled_game(uid, db)
        if started is not None:
            await self.leave_queue(uid)
            return started
        # Look again (task 39.206): a player who asked at the same moment published after this one's read. One of two
        # crossing acceptances gets both reservations; the other is refused and finds the game it is now in. A cancel
        # arriving meanwhile (the socket's and the HTTP leave go together) is read before each acceptance.
        async def cancelled() -> bool:
            return bool(await self.redis.exists(_withdrawn_key(uid)))

        try:
            started = await self._accept_a_waiting_challenge(uid, rating, window, queue_name, db, cancelled,
                                                             refused=refused)
        except MatchmakingError as err:
            if err.code != "self_in_game":
                raise
            started = None
        if started is None:
            started = await self._settled_game(uid, db)
        if started is not None:
            await self.leave_queue(uid)
            return started
        logger.info(
            "User %s (%s) published %s challenge in lobby (%s+%s)",
            uid, username, "rated" if rated else "casual", base_ms, inc_ms,
        )
        return None

    async def _accept_a_waiting_challenge(self, uid: int, rating: int, window: tuple[int, int], queue_name: str,
                                          db: AsyncSession | None,
                                          cancelled: Callable[[], Awaitable[bool]] | None = None,
                                          refused: set[int] | None = None) -> int | None:
        """
        Accepts the nearest suitable challenge waiting in the queue: same time control and type, ranges suiting both,
        nobody blocked either way; the next candidate when one was taken meanwhile or its player is busy. The game id, or
        None when none could be accepted or the player cancelled (cancelled, read before each acceptance). self_in_game
        (the player already has a live game) is raised; a start of theirs in progress refuses with players_busy.
        refused - the candidates this join already lost for good (LASTING_REFUSALS): skipped, and each new such loss is
        added (task 39.217); a candidate lost to a start in progress is tried again.
        """
        candidates: list[tuple[int, int]] = []
        waiting = [int(cand_raw) for cand_raw in await self.redis.zrange(queue_name, 0, -1)]
        skip = {uid} | (refused or set())
        for cand_id, prefs in (await self._challenges_of(cand for cand in waiting if cand not in skip)).items():
            # No challenge, or a ghost whose parameters name another queue (task 39.220): its game would have the other
            # time control, which this player did not ask for.
            if not prefs or _prefs_queue(prefs) != queue_name:
                continue
            cand_rating = int(prefs.get("rating", 0))
            if _ratings_compatible(rating, window, cand_rating, self._waiting_window(prefs)):
                candidates.append((abs(cand_rating - rating), cand_id))
        if candidates:
            async with self._session(db) as session:
                blocked = await contact_rules.blocked_among(session, uid, (c[1] for c in candidates))
            candidates = [c for c in candidates if c[1] not in blocked]

        from src.services.connection_manager import manager
        for _, cand_id in sorted(candidates):
            if cancelled is not None and await cancelled():
                return None
            try:
                matched_game_id = await self.accept_challenge(cand_id, uid, manager, self._state_manager, db=db,
                                                              queue_name=queue_name)
            except MatchmakingError as err:
                if err.code == "self_in_game":
                    raise
                if refused is not None and err.code in LASTING_REFUSALS:
                    refused.add(cand_id)
                continue  # the challenge was taken in the meantime, the opponent is busy and so on -- try the next one
            if matched_game_id is not None:
                return matched_game_id
        return None

    async def prune_absent_challengers(self, is_online: Callable[[int], Awaitable[bool]]) -> list[int]:
        """
        Takes down the lobby challenges of players with no live connection anywhere (task 43.13, P2-02), and queue
        entries left without a challenge row or with another queue's row (_drop_entries_without_settings, tasks 39.206
        and 39.220; not in the returned list): a
        challenge is removed when its player's last socket closes, but a worker that crashed ran no cleanup, and its
        players' challenges stayed in the lobby for good - an acceptor got a game against nobody. Run by the leader's pass
        (game_state._maybe_reconcile); presence goes stale PRESENCE_STALE_MS after a crash. Returns the removed players.
        """
        removed = []
        for player in await self.get_queue_players():
            uid = int(player["user_id"])
            if not await is_online(uid):
                await self.leave_queue(uid)
                removed.append(uid)
        if removed:
            logger.info("Lobby challenges of absent players removed: %s", removed)
        await self._drop_entries_without_settings()
        return removed

    async def _drop_entries_without_settings(self) -> None:
        """
        Queue entries with no challenge row (task 39.206): a worker that died between join_queue's writes left a queue
        entry that the lobby skips and nothing removed. Also ghosts, entries whose row names another queue (task 39.220:
        two tabs publishing at once). Such an entry is only dropped when the previous pass saw it so too - a publication
        or a leave in progress has finished by then (passes are RECONCILE_INTERVAL_MS apart). The drop itself re-reads
        the row under WATCH, and join_queue writes the row before the entry, so a join publishing meanwhile either
        aborts the drop with its row or adds its entry after the drop. Sightings older than SIGHTING_MAX_AGE_S are
        forgotten (task 39.217): a process that lost the leader's pass and won it back hours later must not take its old
        sightings for the previous pass, or an entry being published right now would be dropped.
        """
        now = self.clock()
        if now - self._sightings_at > SIGHTING_MAX_AGE_S:
            self._entries_without_settings = set()
        self._sightings_at = now
        seen_now: set[tuple[str, int]] = set()
        for queue_name in await self.redis.smembers("active_queues"):
            members = [int(raw) for raw in await self.redis.zrange(queue_name, 0, -1)]
            for uid, prefs in (await self._challenges_of(members)).items():
                if not prefs or _prefs_queue(prefs) != queue_name:
                    seen_now.add((queue_name, uid))
        for queue_name, uid in seen_now & self._entries_without_settings:
            await self._drop_stray_entry(queue_name, uid)
        self._entries_without_settings = seen_now - self._entries_without_settings

    async def _drop_stray_entry(self, queue_name: str, uid: int) -> None:
        """
        Removes a player's entry from a queue when their challenge row is still missing or still names another queue,
        atomically: WATCH on the row, so a join_queue that deletes or rewrites it between the read and the removal aborts
        the removal. A join's entry comes after its row, so an entry added after the read is never the one removed.
        """
        prefs_key = f"queue:prefs:{uid}"
        async with self.redis.pipeline(transaction=True) as pipe:
            await pipe.watch(prefs_key)
            prefs = await pipe.hgetall(prefs_key)
            if prefs and _prefs_queue(prefs) == queue_name:
                await pipe.unwatch()
                return
            pipe.multi()
            pipe.zrem(queue_name, str(uid))
            try:
                await pipe.execute()
            except WatchError:
                logger.debug("Challenge of user %s changed while its stray entry in %s was dropped; kept", uid,
                             queue_name)
                return
        logger.info("Stray queue entry removed: user %s in %s (%s)", uid, queue_name,
                    "another queue's challenge" if prefs else "no challenge")

    async def withdraw(self, user_id: int) -> None:
        """The player cancels their own challenge (the lobby's "Cancel"): remembered for WITHDRAWN_TTL_S, then left."""
        await self.redis.set(_withdrawn_key(user_id), "1", ex=WITHDRAWN_TTL_S)
        await self.leave_queue(user_id)

    async def withdraw_rated_challenge(self, user_id: int) -> bool:
        """
        Takes a player's rated lobby challenge out of the lobby; a casual one stays. Called when the fair-play flag is
        set (moderation.resolve, mark_cheater): the challenge was published rated before the flag, so the lobby would
        show "rated" while the game would start casual (rated_game at the start). The player may publish again, and a
        new challenge is casual. Returns whether a challenge was withdrawn.

        The read and the removal are one transaction under WATCH on the challenge (task 39.189): the old read, then
        leave_queue, took down whatever was there by then, so a casual challenge the player published in between went
        too. Unlike leave_queue it does not sweep the other queues: a casual challenge listed elsewhere stays, and a
        stray rated row without settings is never listed (get_queue_players skips it), while any game the flagged
        player starts is casual anyway (rated_game). The player's tabs are told (CHALLENGE_WITHDRAWN_EVENT, with the
        challenge's terms): their page showed "Your challenge" and waited for an opponent who would never come.
        """
        uid = int(user_id)
        key = f"queue:prefs:{uid}"
        for _ in range(WITHDRAW_ATTEMPTS):
            async with self.redis.pipeline(transaction=True) as pipe:
                await pipe.watch(key)
                prefs = await pipe.hgetall(key)
                if not prefs or not _prefs_rated(prefs):
                    await pipe.unwatch()
                    return False
                queue_name = _prefs_queue(prefs)
                pipe.multi()
                pipe.zrem(queue_name, str(uid))
                pipe.delete(key)
                try:
                    await pipe.execute()
                except WatchError:
                    continue    # the player changed the challenge meanwhile: read it again
            await self._prune_queue(queue_name)
            await self._tell_withdrawn(uid, prefs)
            return True
        logger.warning("The rated challenge of player %s kept changing during the flag's withdrawal; left as it is",
                       uid)
        return False

    async def _tell_withdrawn(self, uid: int, prefs: JsonObject) -> None:
        """The player's tabs learn that the server withdrew their rated challenge, and on which terms (task 39.189)."""
        from src.services.connection_manager import manager

        await manager.send_personal_message({
            "event": CHALLENGE_WITHDRAWN_EVENT,
            "rated": True,      # only a rated challenge is withdrawn; the client matches its search by it
            "base_time_ms": int(prefs.get("base_time_ms", 180000)),
            "increment_ms": int(prefs.get("increment_ms", 0)),
        }, uid)

    async def leave_queue(self, user_id: int) -> None:
        """
        Removes a player's challenge from the lobby: from the queue of their time control, from the challenge settings and --
        in case of
        inconsistency -- from all active queues.
        """
        uid = int(user_id)
        prefs = await self.redis.hgetall(f"queue:prefs:{uid}")
        if prefs:
            queue_name = _prefs_queue(prefs)
            await self.redis.zrem(queue_name, str(uid))
            await self.redis.delete(f"queue:prefs:{uid}")
            await self._prune_queue(queue_name)

        # A player is in at most one queue; the set holds only queues with someone waiting (task 42.5), so this walk is
        # bounded by the challenges in the lobby.
        # The removals go in one pipeline (task 40.7): a game's start calls this for both players, once per listed queue.
        active_queues = list(await self.redis.smembers("active_queues"))
        if not active_queues:
            return
        pipe = self.redis.pipeline(transaction=False)
        for qn in active_queues:
            pipe.zrem(qn, str(uid))
        removed = await pipe.execute()
        for qn, hit in zip(active_queues, removed, strict=True):
            if hit:
                await self._prune_queue(qn)

    async def _prune_queue(self, queue_name: str) -> None:
        """
        Drops a queue with no challenge left from active_queues (task 42.5: nothing ever removed one, and with any base and
        increment allowed the set grew without bound - every leave and every lobby read walked all of it). Under WATCH on
        the queue: a challenge published into it meanwhile aborts the removal, so a waiting player is never unlisted.
        """
        async with self.redis.pipeline(transaction=True) as pipe:
            await pipe.watch(queue_name)
            if int(await pipe.zcard(queue_name) or 0) > 0:
                await pipe.unwatch()
                return
            pipe.multi()
            pipe.srem("active_queues", queue_name)
            try:
                await pipe.execute()
            except WatchError:
                logger.debug("Queue %s got a challenge while being pruned; it stays listed", queue_name)

    async def _challenges_of(self, user_ids: Iterable[int]) -> dict[int, dict[str, str]]:
        """
        The challenge settings (queue:prefs:{id}) of the given players, in their order, read in one pipelined round trip
        (audit 39.85: one HGETALL per waiting challenge on every lobby entry and refresh). A player without a challenge
        maps to an empty dict. Not a transaction: each challenge is read as it stands, as the one-by-one reads did.
        """
        ids = list(dict.fromkeys(user_ids))
        if not ids:
            return {}
        pipe = self.redis.pipeline(transaction=False)
        for uid in ids:
            pipe.hgetall(f"queue:prefs:{uid}")
        replies = await pipe.execute()
        return dict(zip(ids, replies, strict=True))

    async def get_queue_players(self) -> list[JsonObject]:
        """
        Returns the list of all active challenges in the lobby (one per player): walks the queues from ``active_queues``
        and reads the challenge parameters from ``queue:prefs:{user_id}``; a queue entry without parameters is skipped.
        Each row carries the time-control ``category`` (``classify_time_control``) for the lobby filter and the
        challenge's ``ticket`` (``challenge_ticket``), the handle the lobby accepts it by (task 39.214a).
        """
        players = []
        seen: set[int] = set()
        active_queues = await self.redis.smembers("active_queues")
        for queue_name in active_queues:
            user_ids = await self.redis.zrange(queue_name, 0, -1)
            if not user_ids:
                await self._prune_queue(queue_name)      # an empty queue left listed (by the code before task 42.5)
                continue
            for uid, prefs in (await self._challenges_of(int(u_id) for u_id in user_ids if int(u_id) not in seen)).items():
                if prefs:
                    seen.add(uid)
                    base_time_ms = int(prefs.get("base_time_ms", 180000))
                    increment_ms = int(prefs.get("increment_ms", 0))
                    players.append({
                        "user_id": int(prefs.get("user_id", uid)),
                        "ticket": challenge_ticket(uid, str(prefs.get("published_at", ""))),
                        "username": prefs.get("username", ""),
                        "rating": int(prefs.get("rating", 1200)),
                        "min_rating": int(prefs.get("min_rating", 0)),
                        "max_rating": int(prefs.get("max_rating", UNBOUNDED_MAX_RATING)),
                        "base_time_ms": base_time_ms,
                        "increment_ms": increment_ms,
                        # The lobby filter groups challenges by it; the server classifies, the client only shows.
                        "category": classify_time_control(base_time_ms, increment_ms),
                        "rated": _prefs_rated(prefs),
                        # The challenger's rating is still provisional: the lobby shows "?" after it (task 46.6).
                        "provisional": prefs.get("provisional") == "1",
                    })
        return players

    async def accept_ticket(
            self,
            ticket: str,
            acceptor_id: int,
            connection_manager: ConnectionManager | None,
            state_manager: GameStateManager | None = None,
            db: AsyncSession | None = None,
    ) -> int:
        """
        Accepts the lobby challenge a ticket names (task 39.214a): the challenger is found among the open challenges by
        their tickets (a lobby of hundreds - one HMAC each), then accept_challenge checks the ticket again under the
        reservations. No such challenge - challenge_gone, as for a challenge taken meanwhile.
        """
        for row in await self.get_queue_players():
            if constant_time.same(str(row["ticket"]), ticket):
                challenger = int(row["user_id"])
                async with self._session(db) as session:
                    hidden = challenger in await kid_mode.hidden_kids(session, int(acceptor_id), [challenger])
                return await self.accept_challenge(
                    challenger_id=challenger, acceptor_id=acceptor_id, connection_manager=connection_manager,
                    state_manager=state_manager, db=db, ticket=ticket, conceal_window=hidden)
        raise MatchmakingError("challenge_gone")

    async def accept_by_id(
            self,
            challenger_id: int,
            acceptor_id: int,
            connection_manager: ConnectionManager | None,
            state_manager: GameStateManager | None = None,
            db: AsyncSession | None = None,
    ) -> int:
        """
        The lobby's old way to accept, by the challenger's user id (clients loaded before task 39.214a). A child hidden
        from the acceptor is challenge_gone before anything else is read (review of 39.214a): every other answer - a
        range refusal, a busy player, a started game - would tell a stranger walking user ids that this id has an open
        challenge, and link the anonymous lobby row to a stable number again. Such a challenge is accepted by its ticket.
        """
        async with self._session(db) as session:
            if int(challenger_id) in await kid_mode.hidden_kids(session, int(acceptor_id), [int(challenger_id)]):
                raise MatchmakingError("challenge_gone")
        return await self.accept_challenge(challenger_id=challenger_id, acceptor_id=acceptor_id,
                                           connection_manager=connection_manager, state_manager=state_manager, db=db)

    # ------------------------------------------------------------------ game start

    async def _create_game_record(
            self,
            session: AsyncSession,
            white_id: int,
            black_id: int,
            base_time: int,
            inc_time: int,
            now_ms: int,
            is_rated: bool = True,
            odds: JsonObject | None = None,
            commit: bool = True,
            record: Callable[[AsyncSession, int], Awaitable[None]] | None = None,
    ) -> JsonObject | None:
        """
        Creates the game record in ``games`` (status IN_PROGRESS) and returns the data for the Redis state and the
        match_found event; None -- one of the players is not in the DB. commit=False (an arena round, task 42.2): the
        record stays in the caller's transaction, and a busy player's IntegrityError is the caller's to roll back.
        Ratings at the start of the game
        (``white_initial_rating``,
        ``black_initial_rating``) are taken fresh from ``users`` by time control category. The category is computed
        from the game's base_time and inc_time, not from the time reduced by odds. odds (``_odds_start``) sets the starting
        position, the sides' starting time and the "hourglass" clock (the hourglass flag). record(session, game_id) adds the
        caller's own row (an arena game, task 42.6) to the game's transaction: it is committed with the game, before the
        Redis state and match_found, or not at all. It may refuse the pair with a MatchmakingError (an arena entry that
        has left, task 39.234): the transaction is rolled back - no game row stays in it - and the refusal goes up.
        Everything the start needs from the database (the players' marks too) is read before the commit, so with
        commit=True no transaction is left open: the sends that follow never hold a pool connection (task 51.4).
        """
        fresh = await self._fresh_users(session, white_id, black_id)
        white_user, black_user = fresh.get(int(white_id)), fresh.get(int(black_id))
        if not white_user or not black_user:
            return None
        odds = odds or {}
        start_fen = odds.get("start_fen")
        white_ms, black_ms = odds.get("white_time_ms", base_time), odds.get("black_time_ms", base_time)
        # The last word on every path that creates a game here (a challenge, a link, a rematch, a seek taken, an arena
        # round): a flagged player's game is never rated (task 39.83), even when the flag came after the challenge was
        # published or the player joined the arena.
        is_rated = rated_game(is_rated, white_user, black_user)

        category = classify_time_control(base_time, inc_time)
        white_rating = white_user.rating_for(category)
        black_rating = black_user.rating_for(category)

        # Odds with a giver (material, time, tempo); the hourglass is shared and has its own flag.
        giver_odds_kind = odds.get("kind") if odds.get("giver") and not odds.get("hourglass") else None
        new_game = Game(
            white_player_id=white_user.id,
            black_player_id=black_user.id,
            base_time_ms=base_time,
            increment_ms=inc_time,
            status=GameStatus.IN_PROGRESS,
            is_rated=is_rated,
            state_version=0,
            turn=starting_side(start_fen)[0],     # "b" when the start position has Black to move (task 42.1)
            board_fen=start_fen or chess.STARTING_FEN,
            initial_fen=start_fen,
            hourglass=bool(odds.get("hourglass")),
            # The odds also go to the row: the Redis state is gone after the end, and a rematch reloads it from here.
            odds_kind=giver_odds_kind,
            odds_giver=odds.get("giver") if giver_odds_kind else None,
            white_time_ms=white_ms,
            black_time_ms=black_ms,
            last_move_at=now_ms,
            white_initial_rating=white_rating,
            black_initial_rating=black_rating,
        )
        session.add(new_game)
        await session.flush()
        # Read before the live slots are claimed: a query must not autoflush them outside the busy-player handling below.
        marks = await player_marks.pair(session, white_user, black_user, category)
        # The database's own guard against two live games per player (task 35.6): the primary key of
        # active_game_players refuses a second row; a leftover row of a game no longer in progress is cleared first.
        if not commit:
            with session.no_autoflush:
                await self._claim_live_slots(session, new_game.id, white_user.id, black_user.id)
            await session.flush()
        else:
            try:
                with session.no_autoflush:
                    await self._claim_live_slots(session, new_game.id, white_user.id, black_user.id)
                await session.flush()
            except IntegrityError as exc:
                await session.rollback()
                raise MatchmakingError("players_busy") from exc
        if record is not None:
            # After the live slots, in the order a game's finish takes its locks (the live slots, then the arena entries,
            # game_state.finish_game -> arena.on_game_finished; an arena start takes its arena row just before the entries,
            # task 39.239, which no finish locks): a caller's row lock taken before the slots could wait in
            # a circle with a finish of the same player's previous game (review of 39.234). Flushed on its own, outside
            # the busy-player handling: a broken constraint of the caller's row is a defect, not "players_busy".
            try:
                await record(session, new_game.id)
            except MatchmakingError:
                await session.rollback()          # the refused pair leaves nothing in the caller's session
                raise
            await session.flush()
        if commit:
            await session.commit()

        return {
            "game_id": new_game.id,
            "white_id": white_user.id,
            "black_id": black_user.id,
            "white_username": white_user.username,
            "white_rating": white_rating,
            "black_username": black_user.username,
            "black_rating": black_rating,
            **marks,
            "is_rated": is_rated,
            "start_fen": start_fen,
            "white_time_ms": white_ms,
            "black_time_ms": black_ms,
            "hourglass": bool(odds.get("hourglass")),
            # Odds with a giver (material, time, tempo): kept in the game state and in the games row, so a rematch gives
            # the same odds to the same player (task 43.13, P2-07; after the end - task 52.1).
            "odds_kind": giver_odds_kind,
            "odds_giver": odds.get("giver"),
        }

    async def _create_match_record(
            self,
            session: AsyncSession,
            c_id: int,
            a_id: int,
            base_time: int,
            inc_time: int,
            now_ms: int,
            is_rated: bool = True,
    ) -> JsonObject | None:
        """A lobby game: colours are random."""
        white_id, black_id = (c_id, a_id) if self.rng.random() > 0.5 else (a_id, c_id)
        return await self._create_game_record(session, white_id, black_id, base_time, inc_time, now_ms, is_rated)

    async def _notify_match_found(self, connection_manager: ConnectionManager | None, created: JsonObject,
                                  base_time: int, inc_time: int, arena: JsonObject | None = None) -> None:
        """
        The match_found event to both players: identical game data plus their own colour and the opponent's number. Without
        connection_manager (the parameter is optional, tests call it that way) nothing is sent.
        """
        if connection_manager is None:
            return
        match_payload = {
            "event": "match_found",
            "game_id": created["game_id"],
            "white_username": created["white_username"],
            "white_rating": created["white_rating"],
            "black_username": created["black_username"],
            "black_rating": created["black_rating"],
            "white_sponsor": created.get("white_sponsor", False),
            "black_sponsor": created.get("black_sponsor", False),
            "white_podium": created.get("white_podium"),
            "black_podium": created.get("black_podium"),
            "white_provisional": created.get("white_provisional", False),
            "black_provisional": created.get("black_provisional", False),
            "is_rated": created.get("is_rated", True),
            "base_time_ms": base_time,
            "increment_ms": inc_time,
            "white_time_ms": created.get("white_time_ms", base_time),
            "black_time_ms": created.get("black_time_ms", base_time),
            "fen": created.get("start_fen") or chess.STARTING_FEN,
            "pgn": pgn_header(created["start_fen"]) if created.get("start_fen") else "",
            # A Fischer game (21.3): the main board plays it by the Fischer rules (task 48.35); the PGN header says the same.
            "variant": game_variant(created.get("start_fen")),
            # "Hourglass" (21.1): by this field the client runs the clock the same way as the server.
            "hourglass": bool(created.get("hourglass")),
            "state_version": 0,
        }
        if arena:
            # An arena game (33.3): by these fields the client shows "berserk" before the first move and warns before an
            # early draw (task 46.6).
            match_payload["arena_id"] = arena["arena_id"]
            match_payload["berserk_allowed"] = bool(arena.get("berserk_allowed"))
            match_payload["early_draw_plies"] = int(arena.get("early_draw_plies") or 0)
        await connection_manager.send_personal_message(
            {**match_payload, "color": "white", "opponent_id": created["black_id"]}, created["white_id"],
        )
        await connection_manager.send_personal_message(
            {**match_payload, "color": "black", "opponent_id": created["white_id"]}, created["black_id"],
        )
        # Measure both players' round trips as the game starts (task 39.19): until a side is measured its lag refund is
        # only UNMEASURED_LAG_MS, and the connection's own pinger may be up to PING_EVERY_S away.
        for player_id in (created["white_id"], created["black_id"]):
            try:
                await connection_manager.send_personal_message(await lag_probe.new_ping(player_id), player_id)
            except Exception as exc:  # a probe must never stop a game from starting
                logger.warning("Start-of-game ping for user %s failed: %s", player_id, exc)

    async def _start_reserved_game(
            self,
            session: AsyncSession,
            create: Callable[[AsyncSession, int], Awaitable[JsonObject | None]],
            base_time: int,
            inc_time: int,
            connection_manager: ConnectionManager | None,
            players: tuple[int, int],
            arena: JsonObject | None = None,
    ) -> JsonObject | None:
        """
        The common part of the start: remove both from the queue, create the record, the Redis state, notify. The
        session's transaction is over before the launch (task 51.4): match_found and the pings wait on the players'
        sockets, and a pool connection must not wait with them (the same order as arena._launch_round: commit, then
        launch). The game's first clock moment is the game clock's (state_manager.clock), as every later one is.
        Both accounts are read open first, with the reservations already held (task 39.214): a deletion that committed
        before the start reserved is seen here, and one still running holds the player's reservation (holding).
        """
        if not await self._accounts_open(session, players):
            raise MatchmakingError("player_not_found")
        _start_lap("accounts")
        from src.services.connection_manager import manager as ws_manager
        for uid in players:
            await self.leave_queue(uid)
            # The player might have been watching someone else's game: otherwise its moves would keep arriving
            # during their own game.
            await ws_manager.remove_user_from_all_spectating(uid)
        _start_lap("queues")

        created = await create(session, self._state_manager.clock.now_ms())
        if not created:
            return None
        await end_reads(session)
        _start_lap("create")
        return await self._launch(created, base_time, inc_time, connection_manager, arena)

    async def _launch(
            self, created: JsonObject, base_time: int, inc_time: int, connection_manager: ConnectionManager | None,
            arena: JsonObject | None,
    ) -> JsonObject:
        """A committed game goes live: its Redis state, then match_found to both players."""
        await self._state_manager.initialize_game(
            game_id=created["game_id"],
            white_id=created["white_id"],
            black_id=created["black_id"],
            base_time_ms=base_time,
            increment_ms=inc_time,
            is_rated=created.get("is_rated", True),
            start_fen=created.get("start_fen"),
            white_time_ms=created.get("white_time_ms"),
            black_time_ms=created.get("black_time_ms"),
            arena=arena,
            hourglass=bool(created.get("hourglass")),
            odds_kind=created.get("odds_kind"),
            odds_giver=created.get("odds_giver"),
        )
        _start_lap("redis_state")
        await self._notify_match_found(connection_manager, created, base_time, inc_time, arena)
        _start_lap("notify")
        logger.info(
            "Match started: White(%s) vs Black(%s) in game %s",
            created["white_id"], created["black_id"], created["game_id"],
        )
        return {**created, "base_time_ms": base_time, "increment_ms": inc_time,
                "fen": created.get("start_fen") or chess.STARTING_FEN}

    async def prepare_round_game(
            self, session: AsyncSession, white_id: int, black_id: int, base_time_ms: int, increment_ms: int,
            record: Callable[[AsyncSession, int], None], open_players: Collection[int],
    ) -> JsonObject:
        """
        One game of an arena round (task 42.2), written inside the caller's transaction: the game row, both live slots and
        the caller's own row (record(session, game_id) - the arena game) in one savepoint. Nothing is committed, no Redis
        state is made, nobody is told: the caller commits the whole round at once under its lock, then calls
        launch_prepared_game for each game. Before, every pair committed on its own: the round lock was gone after the
        first pair, a parallel advance saw no game of the new round and opened the next one, and a later pair's failure
        rolled back the first pair's arena row while its game was already being played.
        MatchmakingError - this pair cannot start (a player busy, absent, the server draining); only its savepoint is
        rolled back, the rest of the round stays. open_players - the round's players the caller read open under their shared
        account locks (account_state.lock_open_accounts, once for the whole round; task 39.218): a closing that
        committed before is refused here as player_not_found, one still running waits for the round's commit and then
        meets the game as account_in_game.
        """
        await drain.ensure_accepting_games()
        white_id, black_id = int(white_id), int(black_id)
        if white_id == black_id:
            raise MatchmakingError("self_play")
        if white_id not in open_players or black_id not in open_players:
            raise MatchmakingError("player_not_found")
        base_ms, inc_ms = validate_time_control(base_time_ms, increment_ms)
        for uid in (white_id, black_id):
            await self._ensure_not_in_game(uid, is_self=True)
        try:
            async with session.begin_nested():
                created = await self._create_game_record(
                    session, white_id, black_id, base_ms, inc_ms, self._state_manager.clock.now_ms(), True,
                    commit=False,
                )
                if created is None:
                    raise MatchmakingError("player_not_found")
                record(session, int(created["game_id"]))
                await session.flush()
        except IntegrityError as exc:
            # Only the live-slot key means "busy"; any other broken constraint is a defect and must surface.
            if LIVE_SLOT_KEY not in str(exc.orig):
                raise
            raise MatchmakingError("players_busy") from exc
        return {**created, "base_time_ms": base_ms, "increment_ms": inc_ms}

    @_timed_start
    async def launch_prepared_game(
            self, created: JsonObject, connection_manager: ConnectionManager | None, arena: JsonObject | None,
    ) -> JsonObject:
        """A game of prepare_round_game, after the caller's commit: off the queue and spectating, its Redis state, and
        match_found to both players."""
        from src.services.connection_manager import manager as ws_manager
        for uid in (int(created["white_id"]), int(created["black_id"])):
            await self.leave_queue(uid)
            await ws_manager.remove_user_from_all_spectating(uid)
        _start_lap("queues")
        return await self._launch(created, int(created["base_time_ms"]), int(created["increment_ms"]),
                                  connection_manager, arena)

    @_timed_start
    async def start_pvp_game(
            self,
            white_id: int,
            black_id: int,
            base_time_ms: int,
            increment_ms: int,
            connection_manager: ConnectionManager | None = None,
            db: AsyncSession | None = None,
            initiator_id: int | None = None,
            is_rated: bool = True,
            odds: JsonObject | None = None,
            arena: JsonObject | None = None,
            record: Callable[[AsyncSession, int], Awaitable[None]] | None = None,
    ) -> JsonObject:
        """
        Starts a game with given colours (invitation, rematch, arena pairing). odds -- the starting position and time
        of a game with odds or a Fischer game (``_odds_start``); such a game is always unrated, whatever
        is passed in is_rated. arena -- the arena game marker (``arena._game_marker``): the arena number and whether
        berserk is available. record(session, game_id) -- the caller's own row, committed together with the game
        (_create_game_record; the arena game, task 42.6). initiator_id -- who initiated the start: the refusal code
        depends on it if someone is already playing (self_in_game -- about the initiator himself, opponent_in_game --
        about his opponent; without initiator_id both players count as initiators). Both players are reserved for the
        start; the reservation is released in any case.
        """
        await drain.ensure_accepting_games()  # no new live game while the server drains (task 35.10)
        white_id, black_id = int(white_id), int(black_id)
        if white_id == black_id:
            raise MatchmakingError("self_play")
        base_ms, inc_ms = validate_time_control(base_time_ms, increment_ms)

        token = await self._reserve_players(white_id, black_id)
        try:
            for uid in (white_id, black_id):
                is_self = initiator_id is None or uid == int(initiator_id)
                await self._ensure_not_in_game(uid, is_self=is_self)
            _start_lap("reserve")

            async with self._session(db) as session:
                started = await self._start_reserved_game(
                    session,
                    lambda s, now_ms: self._create_game_record(
                        s, white_id, black_id, base_ms, inc_ms, now_ms, is_rated and not odds, odds=odds, record=record,
                    ),
                    base_ms, inc_ms, connection_manager, (white_id, black_id), arena=arena,
                )
            if not started:
                raise MatchmakingError("player_not_found")
            return started
        finally:
            await self._release_players(token, white_id, black_id)

    @_timed_start
    async def accept_challenge(
            self,
            challenger_id: int,
            acceptor_id: int,
            connection_manager: ConnectionManager | None,
            state_manager: GameStateManager | None = None,
            db: AsyncSession | None = None,
            ticket: str | None = None,
            conceal_window: bool = False,
            queue_name: str | None = None,
    ) -> int:
        """
        Atomic acceptance of a challenge from the lobby: busy and rating range checks, capture of the
        challenge, creating the game and notifying both players. Returns game_id or raises
        MatchmakingError. ticket - the challenge the acceptor saw (task 39.214a): read under the reservations, a
        challenge the player has replaced since then is challenge_gone, never a game on terms the acceptor did not see.
        conceal_window - the challenger is a child hidden from the acceptor: a rating refusal names no range (the range
        would give the child's rating away; the lobby masks min_rating and max_rating for the same reason).
        queue_name - the queue an automatic match found the challenge in (join_queue): read under the reservations, a
        challenge whose parameters now name another queue is challenge_gone (task 39.220), never a game on a time control
        the acceptor did not ask for.

        The challenge range is checked against the accepting player's fresh rating from the DB -- in the challenge's time
        control category.
        A challenge of a player who is already playing another game is considered stale and removed from the lobby. Colours
        are random.
        """
        await drain.ensure_accepting_games()  # no new live game while the server drains (task 35.10)
        c_id = int(challenger_id)
        a_id = int(acceptor_id)
        if c_id == a_id:
            raise MatchmakingError("own_challenge")

        token = await self._reserve_players(c_id, a_id)
        try:
            await self._ensure_not_in_game(a_id, is_self=True)

            prefs_key = f"queue:prefs:{c_id}"
            prefs = await self.redis.hgetall(prefs_key)
            if not prefs:
                raise MatchmakingError("challenge_gone")
            if ticket is not None and not constant_time.same(
                    challenge_ticket(c_id, str(prefs.get("published_at", ""))), ticket):
                raise MatchmakingError("challenge_gone")
            if queue_name is not None and _prefs_queue(prefs) != queue_name:
                raise MatchmakingError("challenge_gone")

            if await self._state_manager.get_active_game_id(c_id) is not None:
                await self.leave_queue(c_id)  # the challenger is already playing, the challenge is stale
                raise MatchmakingError("opponent_in_game")

            base_time = int(prefs.get("base_time_ms", 180000))
            inc_time = int(prefs.get("increment_ms", 0))
            is_rated = _prefs_rated(prefs)
            category = classify_time_control(base_time, inc_time)

            async with self._session(db) as session:
                acceptor_rating = await self._fresh_rating(session, a_id, category)
                if acceptor_rating is None:
                    raise MatchmakingError("player_not_found")
                refusal = await contact_rules.block_refusal(session, a_id, c_id, "challenge_closed")
                if refusal is not None:
                    raise MatchmakingError(refusal)
                # A closing account's challenge is dead (task 51.4): account.request_deletion commits the request before
                # it takes the challenge down, and in that window nobody may start a game with the account.
                if not await self._account_open(session, c_id):
                    await self.leave_queue(c_id)
                    raise MatchmakingError("challenge_gone")
                lo, hi = self._waiting_window(prefs)
                if not lo <= acceptor_rating <= hi:
                    if conceal_window:
                        raise MatchmakingError("rating_outside_challenge")
                    raise MatchmakingError("rating_out_of_range", rating=acceptor_rating, min=lo, max=hi)

                # Capturing the challenge: only one of the competing accepters can delete the key, and only the row read
                # above (task 39.221): join_queue's writes take no reservation, so a challenge the player published from
                # another tab since that read is challenge_gone - never deleted in place of the one this game is built on.
                # Also a republish on the same terms (the socket and the HTTP join of one click, audit 39.85): a safe
                # refusal, as for a ticket, and the auto-match's second look reaches the new row.
                if not await delete_hash_if_field_equal(self.redis, prefs_key, "published_at",
                                                        str(prefs.get("published_at", ""))):
                    raise MatchmakingError("challenge_gone")
                # Read again after the take (review of #858): a deletion committed between the first read and the take is
                # seen here. The challenge is not put back - the account is closing - and the reservation is released.
                if not await self._account_open(session, c_id):
                    await self.leave_queue(c_id)
                    raise MatchmakingError("challenge_gone")
                _start_lap("challenge")

                try:
                    started = await self._start_reserved_game(
                        session,
                        lambda s, now_ms: self._create_match_record(
                            s, c_id, a_id, base_time, inc_time, now_ms, is_rated,
                        ),
                        base_time, inc_time, connection_manager, (c_id, a_id),
                    )
                    if not started:
                        raise MatchmakingError("player_not_found")
                except BaseException:
                    # The start failed after the challenge was taken (task 43.13, P2-03): it goes back to the lobby -
                    # the challenger's screen is still searching and no event told them otherwise - unless the account
                    # closed or the player was flagged meanwhile (task 39.206, _restore_challenge tells them then).
                    await self._restore_challenge(c_id, prefs)
                    raise
            return int(started["game_id"])
        finally:
            await self._release_players(token, c_id, a_id)

    async def _may_restore(self, c_id: int, prefs: JsonObject) -> bool:
        """Whether a taken challenge may go back (task 39.206): the account is open, and a rated one only while the
        player is not flagged. Its own short session: the start's may be the one that failed."""
        async with self._session(None) as session:
            state = (await session.execute(select(User.is_cheater).where(
                User.id == int(c_id), *account_state.open_account()))).one_or_none()
        return state is not None and not (state[0] and _prefs_rated(prefs))

    async def _restore_challenge(self, c_id: int, prefs: JsonObject) -> None:
        """
        Puts a taken challenge back in the lobby as it was (its publication time too, so its rating window keeps its
        width) - unless the challenger is playing by now, has already published another one, or cancelled it: the cancel
        mark is read before the write and again after it (task 52.2). Nor while the account is closing, nor a rated one
        once the player is flagged (task 39.206): a deletion request or the fair-play flag that came while the challenge
        was taken found nothing to take down. Read in a session of its own - the start's may be the one that failed. A
        failure is logged: the refusal the acceptor gets matters more than the lobby row.
        """
        try:
            if await self._state_manager.get_active_game_id(c_id) is not None:
                return
            if not await self._may_restore(c_id, prefs):
                # A closing account, or a rated challenge of a now flagged player: the flag's withdrawal found no row
                # while the challenge was taken, so the tabs are told here - their page still shows the search.
                if _prefs_rated(prefs):
                    await self._tell_withdrawn(c_id, prefs)
                return
            if await self.redis.exists(_withdrawn_key(c_id)):
                return                       # the challenger cancelled meanwhile (review of #840): never resurrected
            # The whole row in one write, only if there is none (task 52.2): a challenge the player published meanwhile is
            # never overwritten, and an acceptor never reads the row with its user id alone (the default settings).
            row = {"user_id": str(c_id), **{k: str(v) for k, v in prefs.items()}}
            if not await hset_if_absent(self.redis, f"queue:prefs:{c_id}", row):
                return
            queue_name = _prefs_queue(prefs)
            await self.redis.zadd(queue_name, {str(c_id): int(prefs.get("rating", 0))})
            await self.redis.sadd("active_queues", queue_name)
            # Write, then read (task 52.2): a cancel that landed after the check above found no row to remove, but its
            # mark is set before its removal, so it is seen here and the row goes again - it never comes back. Only the
            # row written here (its publication time): a challenge the player published since then stays (review #884).
            if await self.redis.exists(_withdrawn_key(c_id)):
                current = await self.redis.hget(f"queue:prefs:{c_id}", "published_at")
                if current is None or current == str(prefs.get("published_at", "")):
                    await self.leave_queue(c_id)
        except Exception as exc:
            logger.warning("Could not put the challenge of user %s back in the lobby: %s", c_id, exc)

    # ------------------------------------------------------------------ invitations

    async def create_private_invite(
            self,
            user_id: int,
            username: str = "",
            rating: int = 1200,
            base_time_ms: int = 180000,
            increment_ms: int = 2000,
            color_pref: str = "random",
            rated: bool = True,
            odds_kind: str = "",
            odds_giver: str = "creator",
            variant: str = "standard",
    ) -> JsonObject:
        """
        An invitation by link: a code with the game parameters (time control, colour, type, odds, variant) is stored in Redis
        (``invite:{code}``) until accepted or until INVITE_TTL_S expires. Unknown colour, odds and variant values
        are replaced with defaults rather than rejected. The code is up to 8 letters and digits. The player's previous
        invitations live until their own expiry, except past INVITE_MAX_LIVE: then the oldest are withdrawn
        (_keep_live_invites_capped).
        """
        await drain.ensure_accepting_games()  # no new live game while the server drains (task 35.10)
        from src.services.odds import GIVERS, KINDS

        await self._ensure_not_in_game(user_id, is_self=True)
        base_ms, inc_ms = validate_time_control(base_time_ms, increment_ms)
        if odds_kind not in KINDS:
            odds_kind = ""
        if odds_giver not in GIVERS:
            odds_giver = "creator"
        if variant not in VARIANTS:
            variant = "standard"
        if variant == "chess960":
            odds_kind = ""  # odds and 960 never occur together

        # Exactly INVITE_CODE_LENGTH letters and digits: the former token_urlsafe with "-" and "_" cut out sometimes gave a
        # code shorter than six.
        code = "".join(secrets.choice(INVITE_CODE_ALPHABET) for _ in range(INVITE_CODE_LENGTH))
        if color_pref not in ("white", "black", "random"):
            color_pref = "random"

        payload = {
            "code": code,
            "creator_id": int(user_id),
            "creator_username": username,
            "creator_rating": int(rating),
            "base_time_ms": base_ms,
            "increment_ms": inc_ms,
            "color_pref": color_pref,
            # A game with odds or a Fischer game does not change the rating (as with a bot).
            "rated": bool(rated) and not odds_kind and variant == "standard",
            "odds_kind": odds_kind,
            "odds_giver": odds_giver,
            "variant": variant,
        }
        # The moment the link dies travels with it: a link put back after a refused start keeps only its remaining time
        # (task 42.18 - with a fresh full lifetime every refusal, a link could be kept alive forever).
        expires_at = self.clock() + INVITE_TTL_S
        payload["expires_at"] = expires_at
        await self.redis.set(f"invite:{code}", json.dumps(payload), ex=INVITE_TTL_S)
        await self._keep_live_invites_capped(int(user_id), code, expires_at)
        return payload

    async def _keep_live_invites_capped(self, user_id: int, code: str, expires_at: float) -> None:
        """
        Adds the new code to the author's index and withdraws the oldest links past INVITE_MAX_LIVE (task 39.108). The
        expired codes leave the index first, and accept_private_invite / cancel_private_invite take a used one out at
        once, so a dead link never pushes out a live one. Two links created at once may both see the same surplus: ZREM
        is the single winner, so each old link is withdrawn once (cancel_private_invite, which also stops a refused start
        from putting it back). A direct challenge is a link too: one withdrawn here answers its addressee as an expired
        one does (invite_invalid) - 20 at once is far past what a player sends to friends within 15 minutes.
        """
        index = f"invites_by:{user_id}"
        async with self.redis.pipeline(transaction=True) as pipe:  # the index never exists without its expiry (G-6)
            pipe.zadd(index, {code: expires_at})
            pipe.zremrangebyscore(index, 0, self.clock())
            pipe.expire(index, INVITE_TTL_S)
            await pipe.execute()
        for old in await self.redis.zrange(index, 0, -(INVITE_MAX_LIVE + 1)):
            if await self.redis.zrem(index, old):
                await self.cancel_private_invite(old, user_id)

    async def get_private_invite(self, code: str) -> JsonObject | None:
        """The invitation parameters by code without consuming it; None -- no such code or it has expired."""
        raw = await self.redis.get(f"invite:{code}")
        if not raw:
            return None
        invite: JsonObject = json.loads(raw)
        return invite

    async def address_invite(self, code: str, creator_id: int, target_id: int) -> JsonObject | None:
        """
        Records that the author sent their link to target_id as a direct challenge (direct_challenge.send, task 51.5): the
        addressee joins ``target_ids`` in the stored invitation, so its accept rechecks who may challenge whom
        (start_game_from_invite) - a child who unfollows the author afterwards can no longer accept. The link keeps the
        time it had left (expires_at). Under WATCH: a link accepted or withdrawn meanwhile is never written back, and a
        concurrent write is reread (INVITE_ADDRESS_ATTEMPTS). Returns the updated invitation; None - no such live link, or
        it is not creator_id's.
        """
        key = f"invite:{code}"
        for _ in range(INVITE_ADDRESS_ATTEMPTS):
            async with self.redis.pipeline(transaction=True) as pipe:
                await pipe.watch(key)
                raw = await pipe.get(key)
                invite: JsonObject | None = json.loads(raw) if raw else None
                left_s = 0.0
                if invite is not None and int(invite.get("creator_id", 0)) == int(creator_id):
                    expires_at = invite.get("expires_at")
                    left_s = INVITE_TTL_S if expires_at is None else float(expires_at) - self.clock()
                if invite is None or left_s < 1:
                    await pipe.unwatch()
                    return None
                invite["target_ids"] = sorted({*(int(t) for t in invite.get("target_ids", [])), int(target_id)})
                pipe.multi()
                pipe.set(key, json.dumps(invite), ex=int(left_s))
                try:
                    await pipe.execute()
                except WatchError:
                    continue
                return invite
        logger.warning("Invitation %s kept changing while its addressee was recorded", code)
        return None

    async def cancel_private_invite(self, code: str, user_id: int) -> bool:
        """
        The author withdraws their invitation (a link or a direct challenge, owner's report of 11.12.2026: a challenge
        could not be cancelled). Only the author may: anyone else's code - False, as for a code that does not exist, so
        the answer does not tell whose a code is. The DELETE is the same single winner as in accept_private_invite: if
        the opponent has just accepted, the delete finds nothing and the game goes on (False). A code that is not in
        Redis may be held by a start that will put it back (_put_back_invite), so the withdrawal is written first, as a
        member of the set ``invite_withdrawn:{code}`` for INVITE_TTL_S, and the delete comes second; the put-back writes
        first and reads the set second. Whatever the interleaving, a link its author withdrew does not come back. A set,
        not a value: anyone else's withdrawal (the addressee knows the code) cannot overwrite the author's. The delete
        only takes the link as read after the mark, and only when it is the caller's (task 39.210): a code missing for a
        moment (a start holds it) skipped the author check, and anyone with the code erased the link put back meanwhile.
        """
        key = f"invite:{code}"
        raw = await self.redis.get(key)
        if raw and _invite_author(raw) != int(user_id):
            return False
        withdrawn = f"invite_withdrawn:{code}"
        async with self.redis.pipeline(transaction=True) as pipe:  # the mark never exists without its expiry (G-6)
            pipe.sadd(withdrawn, str(int(user_id)))
            pipe.expire(withdrawn, INVITE_TTL_S)
            await pipe.execute()
        deleted = False
        for _ in range(INVITE_CANCEL_ATTEMPTS):
            current = await self.redis.get(key)
            if not current or _invite_author(current) != int(user_id):
                break
            if await delete_if_equal(self.redis, key, current):
                deleted = True
                break
            # The value changed between the read and the delete - the author's other tab addressed the link (Opus review
            # of 39.210): read again, while it is still the caller's.
        await self.redis.zrem(f"invites_by:{int(user_id)}", code)  # a withdrawn link no longer counts (task 39.108)
        return deleted

    async def accept_private_invite(self, code: str, acceptor_id: int) -> JsonObject | None:
        """
        Atomically consumes the invitation and assigns colours (without starting the game). None -- no invitation, it has
        expired,
        the author accepts it himself or someone else managed to accept it. The author's colour is by their choice, "random"
        -- a draw. In the response
        ``_raw`` is the original record, to return the invitation to Redis if the game start fails.
        """
        key = f"invite:{code}"

        raw = await self.redis.get(key)
        if not raw:
            return None

        invite = json.loads(raw)
        creator_id = int(invite["creator_id"])
        if creator_id == int(acceptor_id):
            return None

        if not await self.redis.delete(key):
            return None  # the invitation has already been accepted by someone else
        await self.redis.zrem(f"invites_by:{creator_id}", code)  # a used link no longer counts (task 39.108)

        color_pref = invite.get("color_pref", "random")
        if color_pref == "white":
            white_id, black_id = creator_id, int(acceptor_id)
        elif color_pref == "black":
            white_id, black_id = int(acceptor_id), creator_id
        else:
            if self.rng.random() < 0.5:
                white_id, black_id = creator_id, int(acceptor_id)
            else:
                white_id, black_id = int(acceptor_id), creator_id

        return {
            "code": code,
            "creator_id": creator_id,
            "acceptor_id": int(acceptor_id),
            "white_id": white_id,
            "black_id": black_id,
            "base_time_ms": int(invite.get("base_time_ms", 180000)),
            "increment_ms": int(invite.get("increment_ms", 0)),
            "rated": bool(invite.get("rated", True)),
            "odds": _odds_start(invite, creator_id, white_id),
            # Whether it was sent to this acceptor as a direct challenge (address_invite): the start rechecks may_invite.
            "addressed": int(acceptor_id) in {int(t) for t in invite.get("target_ids", [])},
            "_raw": raw,
        }

    async def _put_back_invite(self, code: str, raw: str) -> None:
        """
        Returns an invitation consumed by a start that was refused, with the time it had left (expires_at; a link from
        before that field gets INVITE_TTL_S). A link whose time ran out meanwhile, or that its author withdrew meanwhile
        (invite_withdrawn, cancel_private_invite), is not returned. NX: a code is random,
        nothing else can have taken it meanwhile, and a put-back never overwrites.
        """
        invite = json.loads(raw)
        expires_at = invite.get("expires_at")
        left_s = INVITE_TTL_S if expires_at is None else float(expires_at) - self.clock()
        if left_s >= 1:
            await self.redis.set(f"invite:{code}", raw, ex=int(left_s), nx=True)
            # Written first, read second (see cancel_private_invite): the author withdrew it while the start held it.
            if await self.redis.sismember(f"invite_withdrawn:{code}", str(int(invite.get("creator_id", 0)))):
                await self.redis.delete(f"invite:{code}")
            else:
                # Back in the author's count (task 39.108). A withdrawal landing between the check and this ZADD leaves
                # a dead code in the index: it only takes a place until its time runs out.
                index = f"invites_by:{int(invite.get('creator_id', 0))}"
                async with self.redis.pipeline(transaction=True) as pipe:  # never without its expiry (G-6)
                    pipe.zadd(index, {code: self.clock() + left_s})
                    pipe.expire(index, INVITE_TTL_S)
                    await pipe.execute()

    async def _put_back_invite_unless_started(self, code: str, accepted: JsonObject) -> None:
        """Puts back the link of a start that failed outside a refusal - unless a live game holds either player (the
        start got as far as creating it: busy_ids reads the Redis link and the live slot, confirmed by the database). Its
        own session, as the start's may be the one that failed; a failure is logged, never raised over the start's own
        error."""
        try:
            async with self._session(None) as session:
                if await self.busy_ids(session, int(accepted["white_id"]), int(accepted["black_id"])):
                    return
            await self._put_back_invite(code, accepted["_raw"])
        except Exception as exc:
            logger.warning("Could not put back the invitation %s after a failed start: %r", code, exc)

    @_timed_start
    async def start_game_from_invite(
            self,
            code: str,
            acceptor_id: int,
            connection_manager: ConnectionManager | None = None,
            db: AsyncSession | None = None,
    ) -> JsonObject:
        """
        Accepts the invitation and starts the game. Between the two players: no block either way; and when the link was
        sent to the acceptor as a direct challenge, the whole rule of personal invitations is checked again
        (contact_rules.may_invite - a child only with players the child follows, task 51.5), as a rematch does: it was
        checked when the challenge was sent, and follows change. A refusal is challenge_closed in both cases (or
        contact_you_blocked to an acceptor who blocked the author, contact_rules.invite_refusal). An open link
        accepted by someone it was not sent to keeps the block check only. If the start failed (for example, one of the
        players is already in a game or busy with another start), the invitation is returned to Redis so that it can be
        used later -- with the time it had left (_put_back_invite, task 42.18); after any other failure too, unless the
        start got as far as creating the game (task 39.210).
        """
        await drain.ensure_accepting_games()  # no new live game while the server drains (task 35.10)
        await self._ensure_not_in_game(acceptor_id, is_self=True)

        accepted = await self.accept_private_invite(code, acceptor_id)
        if not accepted:
            raise MatchmakingError("invite_invalid")
        async with self._session(db) as session:
            # An author who closed the account takes the link with them (task 42.11): it is not put back for anyone.
            author_open = await self._account_open(session, accepted["creator_id"])
            closed: str | None
            if not author_open:
                closed = None
            elif accepted["addressed"]:
                creator = await self._fresh_user(session, accepted["creator_id"])
                acceptor = await self._fresh_user(session, acceptor_id)
                closed = ("challenge_closed" if creator is None or acceptor is None
                          else await contact_rules.invite_refusal(session, acceptor, creator))
            else:
                closed = await contact_rules.block_refusal(session, int(acceptor_id), accepted["creator_id"],
                                                           "challenge_closed")
        if not author_open:
            raise MatchmakingError("invite_invalid")
        if closed is not None:
            # The link stays: a block (task 35.14) or the kid rule (task 51.5) closes it only between these two players, and
            # the author can still withdraw it.
            await self._put_back_invite(code, accepted["_raw"])
            raise MatchmakingError(closed)
        _start_lap("invite")

        try:
            return await self.start_pvp_game(
                accepted["white_id"], accepted["black_id"],
                accepted["base_time_ms"], accepted["increment_ms"],
                connection_manager=connection_manager, db=db, initiator_id=acceptor_id,
                is_rated=accepted["rated"], odds=accepted["odds"],
            )
        except MatchmakingError as refused:
            # The author closed the account while the start ran (task 39.218): the link goes with them, as above. A
            # failure of that read itself keeps the link (nothing was created), as any refusal does.
            author_gone = False
            if refused.code == "player_not_found":
                try:
                    author_gone = not await self._author_open(accepted["creator_id"], db)
                except Exception:
                    logger.exception("Invite %s: the author's account could not be read after a refused start", code)
            if author_gone:
                raise MatchmakingError("invite_invalid") from refused
            await self._put_back_invite(code, accepted["_raw"])     # a refusal: nothing was created
            raise
        except BaseException:
            # Any other failure of the start (task 39.210, external review 27.12): a database or Redis error after the
            # acceptance burnt the link - no game, and no link either. But the start commits the game before its last
            # steps (the Redis state, the notices), so a failure there leaves a game: then the link stays used, or it
            # would give the same two players - or anyone with the code - a second game (Opus review of 39.210).
            await self._put_back_invite_unless_started(code, accepted)
            raise


def _invite_author(raw: str) -> int:
    """The author of a stored invitation (its JSON's creator_id; 0 when missing)."""
    return int(json.loads(raw).get("creator_id", 0))


matchmaker = Matchmaker()
