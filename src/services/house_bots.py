"""
House bots (task 41.36, owner decision of 06.12.2026 - an exception to the feature freeze): a newcomer should always find a
game, so every conference arena has a few bots that play live arena games with people and, now and then, with each other.

Who: HOUSE_BOT_LEVELS - six bots per active conference, measured from about 750 to 2000 ("PawnBot_C" ... "KingBot_C"),
user rows with is_bot and no login. The rules of part 1 apply to them as to every bot: a robot mark wherever a name is
shown, a fixed rating (a person's rating moves), no podium, day cups or league (game_state, arena_awards, arena_league,
anticheat); they have no country, so conference standings and the Cup never count them. A bot plays in the style of a
workshop archetype at the strength its rating sets, with the cheap search of the tournament simulation
(tournament_simulation.SimulatedPlayer: book moves, then a few engine candidates at a low depth sampled by a rating
temperature; the newcomers' Pawn also slips into a beginner's error now and then, task 41.40) - the engine through its
pool, as every engine use.

What the runner does (HouseBotRunner.run, an asyncio task of the API process started by the lifespan when HOUSE_BOTS is
set; one leader across processes - the Redis key HOUSE_BOTS_LEADER_KEY). Every TICK_S:
1. now and then (SCHEDULE_EVERY_S) the arena schedule is brought up to date and the bots of the active conferences are
   found or created, so arenas exist even when nobody opens their pages;
2. in every conference arena whose pairing is open (arena.pairing_open) the conference's bots join (arena.join), then
   - a person who has waited HUMAN_WAIT_S for a pair without anyone coming, and whose page still asks (PRESENT_S), gets
     an idle bot of about their strength (pick_bot, task 48.32): among the bots within BOT_PICK_WINDOW of their rating
     (the nearest one if none is), the one they have played least in this arena, never the previous opponent while
     another fits, chosen at random among equals - a strict "nearest" handed a 1620 player the 1520 Rook every game.
     The bot presses "Play" (arena.ready, paired with that person only) - the arena's own pairing, so points, colours
     and the game are as with a person;
   - with nobody waiting, two idle bots start a game while the arena has fewer than MAX_BOT_GAMES_PER_ARENA bot-vs-bot
     games and the conference fewer than MAX_BOT_GAMES_PER_CONFERENCE; the pass takes the open arenas with the fewest
     bot-vs-bot games so far first, the quickest control first among equals. A conference runs several arenas at once since
     task 48.39 (a): with one bot game for the whole conference, the lowest-numbered arena took it every time and the
     others' bots stayed at 0 games (owner, 28.12.2026: "every participant must have results"). Each arena's table fills
     in turn, and the conference keeps idle bots for the people who come;
3. for every live game of a house bot on move, once per state version, the bot chooses its move (in a thread) and plays
   it through the WebSocket make_move handler (src/api/websockets.py) - the one move path of the site: the atomic move,
   the clocks, the events to the opponent and spectators, the game's end. It plays after the pause people of its rating
   take in the game's control (src/services/bots/think_time.py, the rules of the bots' clock, task 39.135: the moment of
   the game, its clock when its turn began, a book move quicker), counted from the opponent's move as a person's pause
   is - the time to see the move and to choose one is part of the pause, not added to it. When those rules say it runs
   out of time, as people of its strength sometimes do - the stronger the bot, the more rarely - it makes no move and
   the server's clock ends the game on time; so does a bot whose turn begins with less than the rules' shortest pause
   (think_time.MIN_THINK_MS, 0.5 s) on its clock, as in the site's bot games. Its own first move it always makes: a
   missing first move ends the game as a no-show (first_move_abort_ms), not as a loss on time.
Between the passes the bots' games the last pass found are looked at every MOVE_POLL_S (Redis only), so a bot sees its
turn at once, not at the next pass. A failure of the pairing (step 2, each arena on its own) never skips step 3: a bot's
clock must not run for nothing. The process acts only while its lead is fresh (LEAD_FENCE_S), so a slow pass or a lost
Redis hands the bots to the next leader.

The kill switch: HOUSE_BOTS (src/core/config.py, off by default - CI and development run without bots) starts the runner;
during an incident the owner pauses the "house_bots" switch (src/services/switches.py, scripts/site_switches.py) - no new
pairs, the games already running are played to their end. Pausing "arenas" stops the bots' pairing too.
"""

from __future__ import annotations

import asyncio
import logging
import random
import time
import uuid
from collections import Counter
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import TYPE_CHECKING

import chess
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from src.core.errors import DomainError
from src.core.instance import WORKER_ID
from src.db.session import AsyncSessionLocal
from src.models.active_game import ActiveGamePlayer
from src.models.arena import Arena, ArenaGame, ArenaPlayer
from src.models.user import RATING_CATEGORIES, User
from src.services.bots.think_time import Clock, MoveSituation, think_ms

if TYPE_CHECKING:
    from src.services.tournament_simulation import SimulatedPlayer

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class HouseBot:
    """
    One house bot: its user name; rating - its fixed rating (shown, and the one a person's Elo is computed against);
    strength - the rating its move choice is tuned to (tournament_simulation.temperature_cp), chosen so that the bot's
    measured strength matches rating (task 41.37, scripts/calibrate_bots.py --house); the archetype whose style it plays;
    slip - the share of its moves that are a beginner's error (tournament_simulation.SimulatedPlayer, task 41.40: the
    only way below the move choice model's floor of about 1150); its conference.
    """
    username: str
    rating: int
    strength: int
    style: str
    slip: float
    conference: str


# The six levels of every conference: the piece in the name grows with the strength, the King on top.
# (piece, rating, strength, style, slip). rating is measured (tasks 41.37 and 41.40, scripts/calibrate_bots.py --house; runs
# in scripts/calibration_runs/2026-12-0*_house_bots_*): Pawn 742 +-85, Knight 1151 +-144, Bishop 1331 +-134, Rook 1520 +-103,
# Queen 1740 +-97, King 1995 +-110 - rounded to tens. strength was chosen so the levels spread: the model does not play
# weaker than about 1150 (below strength 800 nothing changes), so the newcomers' Pawn (players start at 600-1000,
# onboarding.starting_rating) also slips: a quarter of its moves is a beginner's error (slip 0.15 measured 817, 0.25 - 749
# and 742, 0.35 - 749); in the knight-lover's style (archetype:cavalier) the Queen's level stayed near 1630 at any
# strength, so it plays the hunter's.
HOUSE_BOT_LEVELS: tuple[tuple[str, int, int, str, float], ...] = (
    ("Pawn", 750, 800, "archetype:rusher", 0.25),
    ("Knight", 1150, 800, "archetype:adventurer", 0.0),
    ("Bishop", 1330, 1150, "archetype:gambiteer", 0.0),
    ("Rook", 1520, 1550, "archetype:centralist", 0.0),
    ("Queen", 1740, 1900, "archetype:hunter", 0.0),
    ("King", 2000, 2200, "archetype:strategist", 0.0),
)
# The conference letter in a bot's name (a bot plays only in its own conference's arenas).
CONFERENCE_CODES = {"central": "C", "western": "W", "northern": "N", "southern": "S", "eastern": "E"}
# The password field of a house bot: not a hash any password matches, so nobody can sign in as one.
NO_LOGIN = "!house_bot_no_login!"
# The switch that pauses new bot pairs (src/services/switches.py).
SWITCH = "house_bots"

# How often the runner looks at the arenas and the games, s.
TICK_S = 2.0
# How often, between the passes, the runner looks whether a bot is to move in the games the last pass found, s (Redis
# only). A bot's pause is counted from the opponent's move, so a look only every TICK_S found a quick move up to 2 s late
# and the bot's clock paid for it - the whole increment of 2+1 (task 39.135).
MOVE_POLL_S = 0.25
# How long a person waits for another person before a bot takes the pair, s.
HUMAN_WAIT_S = 8.0
# The bots a waiting person may get: those whose rating is within this many points of theirs (pick_bot, task 48.32). With
# the levels about 200 apart, a person meets two to four of them in turn - a 1620 player the Bishop, the Rook and the
# Queen, not the King 380 points up - while a newcomer below about 800 still meets only the beginners' Pawn (the Knight
# is 1150).
BOT_PICK_WINDOW = 350
# A waiting person is still on the arena page if their page repeated "Play" this recently, s: the page repeats it every 2 s
# (frontend ArenaPages WAIT_POLL_MS), while the waiting list keeps a mark for 120 s (arena.WAIT_TTL_S). A bot takes only
# such a person - one who closed the page must not be handed a game and lose it by not showing up.
PRESENT_S = 3.5
# Bot-vs-bot games at a time: at most MAX_BOT_GAMES_PER_ARENA in one arena (each running arena of a conference gets its
# turn, the pass ordered by the bot-vs-bot games each has had - task 48.39 a runs several at once) and at most
# MAX_BOT_GAMES_PER_CONFERENCE in a conference, and only while BOTS_KEPT_FOR_PEOPLE of the conference's bots stay free
# after it - counted over every game, people's included, since a bot-vs-bot game is never cut short and a person in
# another arena may come at any moment. The server's few cores stay for people (28.12.2026: load 0.3 of 4 cores with one
# game per conference).
MAX_BOT_GAMES_PER_ARENA = 1
# The moves a game is expected to last, for comparing controls: base + EXPECTED_MOVES x increment, the usual estimate of
# a control's length (40 moves), so 1+0 comes before 2+1 and 5+0 before 5+3.
EXPECTED_MOVES = 40
MAX_BOT_GAMES_PER_CONFERENCE = 2
BOTS_KEPT_FOR_PEOPLE = 2
# How often the schedule and the bots' users are brought up to date, s.
SCHEDULE_EVERY_S = 60.0
# The runner's leadership: one API process plays the bots; the key lives this long unless its holder renews it, ms.
HOUSE_BOTS_LEADER_KEY = "house_bots:leader"
LEADER_TTL_MS = 10_000
# The holder acts (pairs, moves) only this long after its last confirmed renewal, s - well inside LEADER_TTL_MS, so a slow
# pass never acts on a key that may already belong to another process.
LEAD_FENCE_S = 6.0
# A person's arena rating when it cannot be read (the default starting rating).
DEFAULT_RATING = 1500
# How many bot moves may be computed at once: the engine pool of a process has ENGINE_POOL_SIZE (2) engines, and the
# others are kept for people (analysis, bot games, the coach). A move at the simulation's depth takes about 0.1 s.
BOT_ENGINE_SLOTS = 1

# How long a bot thinks over its move, ms, from the moment of the game, its clock and its rating (think_time.think_ms);
# more than its clock - it runs out of time.
ThinkFn = Callable[[MoveSituation, Clock, int, random.Random], int]


def roster(conference: str) -> list[HouseBot]:
    """The house bots of one conference (empty for an unknown one)."""
    code = CONFERENCE_CODES.get(conference)
    if code is None:
        return []
    return [HouseBot(f"{piece}Bot_{code}", rating, strength, style, slip, conference)
            for piece, rating, strength, style, slip in HOUSE_BOT_LEVELS]


def all_usernames() -> list[str]:
    """Every house bot's name, of every conference (reserved at registration - src/api/bots.reserved_bot_usernames)."""
    return [bot.username for conference in CONFERENCE_CODES for bot in roster(conference)]


def nearest(rating: int, bots: list[HouseBot]) -> HouseBot | None:
    """The bot whose rating is closest to a person's (the stronger one on a tie); None - no bot is free."""
    if not bots:
        return None
    return min(bots, key=lambda bot: (abs(bot.rating - rating), -bot.rating))


def pick_bot(rating: int, bots: list[HouseBot], played: Mapping[str, int], last: str | None,
             rng: random.Random) -> HouseBot | None:
    """
    The bot a waiting person gets (task 48.32): of the idle bots within BOT_PICK_WINDOW of their rating (the nearest one
    if none is), those they have played least in this arena (played: games per bot name); of these, not the previous
    opponent (last) while another is left; then one at random. None - no bot is free.
    """
    if not bots:
        return None
    near = [bot for bot in bots if abs(bot.rating - rating) <= BOT_PICK_WINDOW]
    if not near:
        closest = nearest(rating, bots)
        near = [closest] if closest is not None else []
    fewest = min(played.get(bot.username, 0) for bot in near)
    pool = [bot for bot in near if played.get(bot.username, 0) == fewest]
    pool = [bot for bot in pool if bot.username != last] or pool
    return rng.choice(sorted(pool, key=lambda bot: bot.rating))


def bot_games(rows: list[tuple[int, int]]) -> int:
    """How many games are played between two of these bots: (bot id, game id) rows of live games, a game seen twice."""
    return sum(1 for count in Counter(game_id for _, game_id in rows).values() if count >= 2)


async def bot_users(db: AsyncSession, conferences: list[str]) -> dict[int, HouseBot] | None:
    """
    The house bots of these conferences as users, by user id; a missing one is created, and one whose stored rating differs
    from its level's (a new measurement, task 41.37) gets the level's rating. A name a person already holds (registered
    before the names were reserved) is skipped with a warning - a person's account is never played. None - the creation
    raced another process (the next pass reads the rows).
    """
    wanted = [bot for conference in conferences for bot in roster(conference)]
    found = {user.username: user for user in (await db.execute(
        select(User).where(User.username.in_([bot.username for bot in wanted])))).scalars()}
    out: dict[int, HouseBot] = {}
    try:
        for bot in wanted:
            user = found.get(bot.username)
            if user is not None and not user.is_bot:
                logger.warning("House bot name %s belongs to a person; that bot stays out", bot.username)
                continue
            if user is None:
                user = User(username=bot.username, hashed_password=NO_LOGIN, is_bot=True)
                db.add(user)
            for category in RATING_CATEGORIES:
                if getattr(user, f"{category}_rating") != bot.rating:
                    setattr(user, f"{category}_rating", bot.rating)
            # The insert of a new bot reaches the database here, so a duplicate name raced in by another process fails
            # here, not at the commit (task 39.49): both are inside the try.
            await db.flush()
            out[user.id] = bot
        await db.commit()
    except IntegrityError:  # another process created one at the same moment: the next pass reads it
        await db.rollback()
        logger.info("House bots: a bot user was created by another process; reading it next pass")
        return None
    return out


class HouseBotRunner:
    """The loop that seats the bots in the arenas, pairs them and plays their moves (see the module description)."""

    def __init__(self, rng: random.Random | None = None, think: ThinkFn = think_ms, worker_id: str = WORKER_ID,
                 monotonic: Callable[[], float] = time.monotonic,
                 sleep: Callable[[float], Awaitable[None]] = asyncio.sleep):
        """
        rng, think, monotonic and sleep are replaced in tests (a fixed seed, no pauses, a clock that stands still: a
        loaded machine must not make the lead lapse while a bot thinks, CLAUDE.md 5.4; the runner's waits - a bot's pause
        and the loop's - passing at once); worker_id names this process for leadership.
        """
        self.rng = rng or random.Random()
        self.think = think
        self.monotonic = monotonic
        self.sleep = sleep
        self.worker_id = worker_id
        self._engine_slots = asyncio.Semaphore(BOT_ENGINE_SLOTS)
        # Until when (monotonic, s) this process may act as the leader: LEAD_FENCE_S after its last confirmed lead().
        self._lead_until = float("-inf")
        # The house bots of the active conferences: user id -> bot (filled by the first pass).
        self.bots: dict[int, HouseBot] = {}
        # Since when a waiting person has been seen waiting: (arena id, user id) -> monotonic time, s.
        self._waiting_since: dict[tuple[int, int], float] = {}
        # The moves being thought over: game id -> the state version the move is for (this process's own record: a new
        # leader asks the rules of the bots' clock again).
        self._thinking: dict[int, int] = {}
        # The live games of the bots the last pass found, (bot id, game id): what the looks between the passes look at.
        self._live_games: list[tuple[int, int]] = []
        # Each bot's simulated player (its style and strength), built once.
        self._players: dict[str, SimulatedPlayer] = {}
        self._last_refresh = float("-inf")
        self._tasks: set[asyncio.Task[None]] = set()

    async def run(self) -> None:
        """The loop of the API process: a pass every TICK_S while this process leads, and between the passes a look at the
        bots' games every MOVE_POLL_S; at shutdown the moves being thought over are dropped (the next leader plays them)."""
        try:
            while True:
                try:
                    if await self.lead():
                        await self.tick()
                except asyncio.CancelledError:
                    raise
                except Exception:
                    logger.exception("House bots: a pass failed; the next one runs as usual")
                for _ in range(round(TICK_S / MOVE_POLL_S) - 1):
                    await self.sleep(MOVE_POLL_S)
                    await self.look()
                await self.sleep(MOVE_POLL_S)
        finally:
            pending = list(self._tasks)
            for task in pending:
                task.cancel()
            await asyncio.gather(*pending, return_exceptions=True)

    async def lead(self) -> bool:
        """
        Whether this process plays the bots now: a key with a TTL, renewed by its holder (a renewal that finds the key gone
        fails - pexpire answers 0); no Redis - no bots. A confirmed lead lets the process act for LEAD_FENCE_S (leading()).
        A second leader for a moment could only press "Play" twice: the matchmaker reserves both players of a game, and a
        move is applied once per state version.
        """
        from src.db import redis as redis_module

        client = redis_module.redis_client
        try:
            held = bool(await client.set(HOUSE_BOTS_LEADER_KEY, self.worker_id, nx=True, px=LEADER_TTL_MS))
            if not held and await client.get(HOUSE_BOTS_LEADER_KEY) == self.worker_id:
                held = bool(await client.pexpire(HOUSE_BOTS_LEADER_KEY, LEADER_TTL_MS))
        except Exception as exc:  # the bots' moves need Redis too: wait for it instead of playing blind
            logger.warning("House bots: leadership check failed, skipping a pass: %s", exc)
            held = False
        self._lead_until = self.monotonic() + LEAD_FENCE_S if held else float("-inf")
        return held

    def leading(self) -> bool:
        """Whether the last confirmed lead is recent enough to act on (LEAD_FENCE_S)."""
        return self.monotonic() < self._lead_until

    async def tick(self, now: datetime | None = None, mono: float | None = None) -> None:
        """One pass (see the module): refresh now and then, every open conference arena, then the bots' moves."""
        moment = now or datetime.now(UTC)
        clock = self.monotonic() if mono is None else mono
        # The moves come whatever happens to the pairing: a failure there must never leave a bot's clock running.
        try:
            await self._pairing_pass(moment, clock)
        except Exception:
            logger.exception("House bots: the pairing pass failed; the bots' moves go on")
        await self._play_moves()

    async def _pairing_pass(self, moment: datetime, clock: float) -> None:
        """The schedule and the roster now and then, then every open conference arena (each on its own)."""
        from src.services import arena, arena_schedule, switches

        async with AsyncSessionLocal() as db:
            if clock - self._last_refresh >= SCHEDULE_EVERY_S:
                await arena.ensure_schedule(db, moment)
                found = await bot_users(db, list(arena_schedule.active_conferences()))
                if found is not None:
                    # Known bots stay known: a bot of a conference taken off the list still finishes its games.
                    self.bots.update(found)
                    self._last_refresh = clock
            paused = await switches.paused()
            if not self.bots or SWITCH in paused or "arenas" in paused:
                return
            arenas = (await db.execute(select(Arena).where(
                Arena.format == "arena", Arena.conference.is_not(None), Arena.finished_at.is_(None),
                Arena.starts_at <= moment, Arena.ends_at > moment).order_by(Arena.id))).scalars().all()
            open_ids = [row.id for row in arenas if arena.pairing_open(row, moment)]
            # The arena with the fewest bot-vs-bot games so far takes the next free pair of bots (see the header); among
            # equals the quickest control, whose game frees the bots soonest (owner, 28.12.2026: three arenas started at
            # 14:30, the 5+3 and the 5+0 took both games by their lower ids and the 1+0 stayed empty for ten minutes).
            played = await self._bot_games_played(db, open_ids)
            length = {row.id: row.base_time_ms + EXPECTED_MOVES * row.increment_ms for row in arenas}
            open_ids.sort(key=lambda arena_id: (played.get(arena_id, 0), length[arena_id], arena_id))
            for key in [k for k in self._waiting_since if k[0] not in open_ids]:
                del self._waiting_since[key]
            # By id, each row read again before its step: a refusal in one arena rolls the shared session back, which
            # expires every loaded row, and reading the next one's attributes would be a lazy load - MissingGreenlet,
            # the whole pass lost (production, 16.12.2026). get() refreshes an expired row with an awaited query.
            for arena_id in open_ids:
                if not self.leading():
                    continue
                row = await db.get(Arena, arena_id)
                if row is None:
                    continue
                try:
                    await self._arena_step(db, row, clock)
                except Exception:
                    await db.rollback()
                    logger.exception("House bots: arena %s skipped this pass", arena_id)

    async def _bot_games_played(self, db: AsyncSession, arena_ids: list[int]) -> dict[int, int]:
        """Games between two house bots in each of these arenas so far, finished or not (arena id -> count)."""
        bot_ids = list(self.bots)
        if not arena_ids or not bot_ids:
            return {}
        rows = await db.execute(
            select(ArenaGame.arena_id, func.count()).where(
                ArenaGame.arena_id.in_(arena_ids), ArenaGame.white_id.in_(bot_ids), ArenaGame.black_id.in_(bot_ids))
            .group_by(ArenaGame.arena_id))
        return {int(arena_id): int(count) for arena_id, count in rows.tuples().all()}

    async def _bot_games_here(self, db: AsyncSession, arena_id: int, live: list[tuple[int, int]]) -> int:
        """How many of these live bot-vs-bot games belong to this arena."""
        between_bots = [game_id for game_id, count in Counter(game_id for _, game_id in live).items() if count >= 2]
        if not between_bots:
            return 0
        return int(await db.scalar(select(func.count()).select_from(ArenaGame).where(
            ArenaGame.arena_id == arena_id, ArenaGame.game_id.in_(between_bots))) or 0)

    async def _live(self, db: AsyncSession, ids: list[int]) -> list[tuple[int, int]]:
        """(bot id, game id) of these bots' live games (one live game per player - active_game_players)."""
        if not ids:
            return []
        rows = await db.execute(select(ActiveGamePlayer.user_id, ActiveGamePlayer.game_id).where(
            ActiveGamePlayer.user_id.in_(ids)))
        return [(int(user_id), int(game_id)) for user_id, game_id in rows.tuples().all()]

    async def _arena_step(self, db: AsyncSession, row: Arena, clock: float) -> None:
        """Seat the conference's bots, give a long-waiting person a bot, or start a bot-vs-bot game."""
        from src.services import arena

        mine = {uid: bot for uid, bot in self.bots.items() if bot.conference == row.conference}
        seated = set((await db.execute(select(ArenaPlayer.user_id).where(
            ArenaPlayer.arena_id == row.id, ArenaPlayer.user_id.in_(list(mine))))).scalars().all())
        if row.parent_id is None:
            for user_id in [uid for uid in mine if uid not in seated]:
                user = await db.get(User, user_id)
                if user is None:
                    continue
                try:
                    player = await arena.join(db, row, user)
                except DomainError as exc:
                    logger.info("House bot %s could not join arena %s: %s", user.username, row.id, exc.code)
                    return
                if player.arena_id == row.id:
                    seated.add(user_id)
        here = {uid: bot for uid, bot in mine.items() if uid in seated}
        if not here:
            return
        waiting = await arena.waiting_ids(row.id)
        people = [uid for uid in await arena.waiting_ids(row.id, PRESENT_S) if uid not in self.bots]
        for key in [k for k in self._waiting_since if k[0] == row.id and k[1] not in people]:
            del self._waiting_since[key]
        live = await self._live(db, list(mine))
        busy = {uid for uid, _ in live}
        idle = {uid: bot for uid, bot in here.items() if uid not in busy and uid not in waiting}
        if people:
            for person in people:
                self._waiting_since.setdefault((row.id, person), clock)
            longest = min(people, key=lambda uid: self._waiting_since[(row.id, uid)])
            chosen = None
            if clock - self._waiting_since[(row.id, longest)] >= HUMAN_WAIT_S:
                rating = await db.scalar(select(ArenaPlayer.rating).where(
                    ArenaPlayer.arena_id == row.id, ArenaPlayer.user_id == longest))
                played, last = await self._met(db, row.id, longest)
                chosen = pick_bot(int(rating or DEFAULT_RATING), list(idle.values()), played, last, self.rng)
            if chosen is not None:
                await self._ready(db, row, next(uid for uid, bot in idle.items() if bot is chosen), longest)
            return
        if len(idle) < 2 or bot_games(live) >= MAX_BOT_GAMES_PER_CONFERENCE:
            return
        if len(mine) - len(busy) - 2 < BOTS_KEPT_FOR_PEOPLE:
            return
        if await self._bot_games_here(db, row.id, live) >= MAX_BOT_GAMES_PER_ARENA:
            return
        first, second = self.rng.sample(sorted(idle), 2)
        await self._ready(db, row, first, None)      # waits: the second comes for it at once
        await self._ready(db, row, second, first)

    async def _met(self, db: AsyncSession, arena_id: int, person: int) -> tuple[Counter[str], str | None]:
        """The house bots a person has met in this arena: games per bot name, and the name of the latest one (None - the
        person's latest opponent was not a house bot, or there was none)."""
        rows = (await db.execute(
            select(ArenaGame.white_id, ArenaGame.black_id)
            .where(ArenaGame.arena_id == arena_id, (ArenaGame.white_id == person) | (ArenaGame.black_id == person))
            .order_by(ArenaGame.id.desc()))).tuples().all()
        opponents = [black if white == person else white for white, black in rows]
        played = Counter(self.bots[uid].username for uid in opponents if uid in self.bots)
        last = self.bots[opponents[0]].username if opponents and opponents[0] in self.bots else None
        return played, last

    async def _ready(self, db: AsyncSession, row: Arena, bot_id: int, partner: int | None) -> None:
        """
        The bot presses "Play" in the arena (arena.ready - the arena's own pairing), paired only with partner; None - it
        waits for the second bot of a bot-vs-bot game. Not paired (the partner left or was taken) - the bot leaves the
        waiting list, so it never lingers there; the first bot of a bot-vs-bot game leaves it if the second fails.
        """
        from src.services import arena

        user = await db.get(User, bot_id)
        if user is None:
            return
        # Plain values: the rollback after a refusal expires every loaded row, and reading one after it is a lazy load -
        # MissingGreenlet in async code (task 51.6: a refusal such as self_in_game crashed the arena step here).
        arena_id, name = row.id, user.username
        try:
            answer = await arena.ready(db, row, user, partners={partner} if partner is not None else set())
        except DomainError as exc:
            await db.rollback()
            await db.refresh(row)   # the caller goes on with this arena row (the second bot of a pair)
            logger.info("House bot %s could not take a pair in arena %s: %s", name, arena_id, exc.code)
            answer = {"waiting": True}
        if partner is not None and answer.get("waiting"):
            await arena.leave_waiting(arena_id, bot_id)
            if partner in self.bots:
                await arena.leave_waiting(arena_id, partner)

    async def look(self) -> None:
        """
        A look between the passes (MOVE_POLL_S): the bots' turns in the games the last pass found get their moves
        scheduled, without the database. Only while the lead is fresh; a failure is logged, and the next look and the next
        pass run as usual.
        """
        if not self.leading():
            return
        try:
            await self._play_moves(refresh=False)
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("House bots: a look at the games failed; the next one runs as usual")

    async def _play_moves(self, refresh: bool = True) -> None:
        """
        Every live game of a house bot whose turn it is gets its move scheduled, once per state version. refresh reads the
        bots' live games from the database (a pass); a look between the passes takes the ones the last pass read.
        """
        from src.services.game_state import side_to_move, state_manager

        if refresh:
            async with AsyncSessionLocal() as db:
                self._live_games = await self._live(db, list(self.bots))
        live = self._live_games
        games = {game_id for _, game_id in live}
        for game_id in [g for g in self._thinking if g not in games]:
            del self._thinking[game_id]
        for bot_id, game_id in live:
            state = await state_manager.get_game_state(game_id)
            if not state or state.get("status") != "in_progress":
                continue
            color = "white" if int(state["white_id"]) == bot_id else "black"
            version = int(state.get("state_version", 0))
            if side_to_move(state) != color or self._thinking.get(game_id) == version:
                continue
            self._thinking[game_id] = version
            task = asyncio.create_task(self._move(game_id, bot_id, version))
            self._tasks.add(task)
            task.add_done_callback(self._tasks.discard)

    async def settle(self) -> None:
        """Waits for the moves being thought over (tests; the process never needs to)."""
        while self._tasks:
            await asyncio.gather(*list(self._tasks), return_exceptions=True)

    async def _move(self, game_id: int, bot_id: int, version: int) -> None:
        """
        Choose the move, wait out the rest of the bot's pause (think) - counted from the opponent's move, so the time to see
        the move and to choose is part of it - and play it through make_move as the bot (a person's path). A pause past
        the clock the bot had when its turn began is its loss on time: no move, the server's clock ends the game - except
        on the bot's first move, which is always made at once (a missing first move would end the game as a no-show).
        """
        from src.api.websockets import ACTION_HANDLERS, ActionContext
        from src.services.engine_pool import engine_work
        from src.services.game_state import live_clock_ms, moves_made_by, state_manager

        try:
            state = await state_manager.get_game_state(game_id)
            bot = self.bots.get(bot_id)
            if bot is None or not state or int(state.get("state_version", 0)) != version:
                return
            player = await self._player(bot)
            async with self._engine_slots:
                with engine_work("bot_move"):
                    choice = await asyncio.to_thread(player.choose_move, str(state["board_fen"]))
            color = "white" if int(state["white_id"]) == bot_id else "black"
            # Its clock when its turn began (the stored one): the people's pauses are by the clock at the start of a move.
            clock = Clock(int(state.get("base_time_ms") or 0), int(state.get("increment_ms") or 0),
                          int(state[f"{color}_time_ms"]))
            situation = MoveSituation.of(chess.Board(str(state["board_fen"])), choice.get("source") == "opening_book")
            delay_ms = self.think(situation, clock, bot.rating, self.rng)
            if delay_ms > clock.left_ms:
                if moves_made_by(state, color) == 0:
                    delay_ms = 0                     # its first move is always made: a missing one is a no-show
                else:
                    # It stays in this process's _thinking for this version: no later pass plays the move it did not make.
                    logger.info("House bot %s (rating %s) runs out of time in game %s: a pause of %s ms, %s ms on its "
                                "clock", bot_id, bot.rating, game_id, delay_ms, clock.left_ms)
                    return
            # Already gone since its turn began: the look that found the move, the engine's queue and its choice.
            gone_ms = clock.left_ms - live_clock_ms(state, color, state_manager.clock.now_ms())
            await self.sleep(max(0, delay_ms - gone_ms) / 1000)
            if not self.leading():
                self._thinking.pop(game_id, None)   # leadership lapsed while thinking: the leader plays this move
                return
            async with AsyncSessionLocal() as db:
                user = await db.get(User, bot_id)
                if user is None:
                    return
                # No time_taken_ms: the bot has no network lag to be credited for.
                await ACTION_HANDLERS["make_move"](ActionContext(user=user, db=db), {
                    "game_id": game_id, "move": choice["uci"], "command_id": uuid.uuid4().hex,
                    "state_version": version,
                })
            after = await state_manager.get_game_state(game_id)
            if after and after.get("status") == "in_progress" and int(after.get("state_version", 0)) == version:
                self._thinking.pop(game_id, None)  # refused (a race with another leader): the next pass tries again
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("House bot %s could not move in game %s", bot_id, game_id)
            self._thinking.pop(game_id, None)

    async def _player(self, bot: HouseBot) -> SimulatedPlayer:
        """The bot's simulated player, built once in a thread (the archetype's tuning reads a file)."""
        player = self._players.get(bot.username)
        if player is None:
            player = await asyncio.to_thread(build_player, bot, random.Random(self.rng.random()))
            self._players[bot.username] = player
        return player


def build_player(bot: HouseBot, rng: random.Random) -> SimulatedPlayer:
    """An archetype bot with the simulation's low search depth and time, its move choice tuned to bot.strength (also used
    by the strength measurement, scripts/calibrate_bots.py --house)."""
    from src.services import tournament_simulation as simulation
    from src.services.bots import selfplay
    from src.services.bots.archetypes import ARCHETYPES_BY_KEY
    from src.services.bots.personality import PersonalityBot

    engine = PersonalityBot(selfplay.tuned_config(ARCHETYPES_BY_KEY[bot.style]))
    engine.search_depth = min(engine.search_depth, simulation.SIM_MAX_DEPTH)
    engine.time_limit = min(engine.time_limit, simulation.SIM_TIME_LIMIT_S)
    return simulation.SimulatedPlayer(engine, bot.strength, rng, slip=bot.slip)
