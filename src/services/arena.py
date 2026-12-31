# --- FILE: src/services/arena.py ---
"""
Arenas (task 17.2): time-based tournaments between humans. Rules:

* the schedule is by conference (task 33.4, src/services/arena_schedule.py): arenas are created in advance, LOOKAHEAD
  ahead (lazily — on a list request); empty future arenas that are no longer in the schedule are removed;
* conferences (33.6, src/services/conferences.py): the player's conference is remembered on joining an arena, and their points
  also count towards its standing (the sum of the conference's best participants);
* reminder (33.4): a player pressed "remind me" on an arena that has not started — REMIND_BEFORE before the start they receive
  a
  notification (scheduled task arena_reminders, once a minute);
* joining — until the "last start", including before the start (Swiss — until it is finished); "Play" puts the player into
  waiting (Redis, hash arena:{id}:waiting, the marker lives WAIT_TTL_S seconds, the hash WAIT_KEY_TTL_S after its last
  write; only a page that asked within PAGE_PRESENT_S is paired, and a closed page leaves at once - task 41.38), paired
  with another waiting player closest in
  points and rating, preferably not the previous opponent; the game is an ordinary rated PvP game
  (matchmaker.start_pvp_game), White goes to whoever has played White less often in this arena (on a tie — the one who pressed
  "Play");
* points: win 2, draw 1, loss 0; with FIRE_AFTER wins in a row ("fire") — doubled; a draw or loss breaks the streak;
* fair end (task 33.1, docs/RESEARCH.md): new pairs only until the "last start" (end minus the
  game length: 2 x (base + GAME_MOVES x increment)); results are final when the last game has finished (until then
  the status is closing); every game played is counted;
* no-show: the first move is not made and the game is cancelled by timeout — a loss for the side to move, a
  win for the opponent; voluntary cancellation in an arena is forbidden; an agreed draw before EARLY_DRAW_PLIES half-moves — 0
  points for both; a decisive game shorter than MIN_DECISIVE_PLIES half-moves (a resignation after 1.e4 e5) counts as usual
  the first time a pair plays one in an arena, and a repeat brings 0 points to both, no berserk bonus, no win and no
  streak (owner decisions 15.12 and 16.12.2026, P2-14 and TD-34: two players cannot farm points, one player cannot cost
  the leader a win); an abandoned game and a fair-play verdict always count; the no-show is not a short game - it stays
  a win for the opponent; Swiss rounds keep every result;
* standings tie-break: performance in the arena, then fewer games, then the earlier joiner; a custom Swiss ranks by
  its organiser's tie-breaks first (ranked_with_tiebreaks, src/services/tiebreaks.py);
* entry is open to everyone (owner decision of 17.11.2026, CLAUDE.md, rule 7): any registered
  player joins any arena — without a threshold of games played and without arenas "only up to such-and-such rating". Entry is
  closed
  only to a player with the unfair-play flag, and a player flagged (or closed) after joining gets no new game in any
  format - the lobby, a Swiss round, a match board (pairable_ids, task 39.55). One can join while the arena is not closed
  for pairing (scheduled / running);
* divisions: a division holds at most DIVISION_SIZE participants (a Swiss SWISS_DIVISION_SIZE - its round is paired by
  a matching, swiss_pairing.py, task 47.3); the next joiner goes to the first non-full division of the same arena
  that is not finished (its own table, the same time, rules and conferences; task 39.145), and if there is none — to a
  new one. A full Swiss division takes up to SWISS_DIVISION_SLACK more first, and a division opened before the start
  takes the latest entrants of the full one with it, so none starts with a single player (task 39.151);
* "berserk" (task 33.3): before their first move the player takes half the base time without increment; a win brings
  BERSERK_BONUS on top of the regular points (after the "fire" doubling). Unavailable in the fastest bullet without increment
  (base
  no more than BERSERK_MIN_BASE_MS — there it is a lottery) and in Swiss; no bonus for a win by the opponent's no-show.

Swiss between humans (format="swiss"): a fixed number of rounds; a round is built by Swiss rules
(tournament_rules.swiss_pairings, seeding by rating at entry), the games of all pairs are created at once (a no-show is a loss
on
time), with an odd number of players — a bye for the weakest player without a bye (points for a win); the next round starts
when
all games of the current one are finished; no "fire". The tournament advances on every game finish and on a page request.

Conference match (format="match", rules in src/services/conference_match_rules.py): the host is conference, the guest is
opponent_conference; only a player of one of the two conferences can sign up, and only until sign-up closes. At the start
the sides line up by rating at entry (arena_players.board), two rounds go in the same order as in Swiss:
the games of all boards are created at once, the next round starts when the current one is finished. Points are as in Swiss (no
"fire", early
draw or berserk); the match score is match_view. There are no trophies for a match (src/services/arena_awards.py).
"""

import asyncio
import logging
import time
from collections.abc import Awaitable, Callable, Collection, Iterable
from datetime import UTC, datetime, timedelta

from celery.exceptions import SoftTimeLimitExceeded
from sqlalchemy import ColumnElement, and_, delete, func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from src.core.errors import DomainError
from src.core.moments import as_utc
from src.core.types import JsonObject
from src.db import redis as redis_module
from src.db.dialect import dialect_insert
from src.db.session import end_reads
from src.models import game_outcome
from src.models.arena import ARENA_FORMATS, Arena, ArenaGame, ArenaPlayer, ArenaReminder
from src.models.event import Event, EventAction, EventForbiddenPair
from src.models.game_outcome import GameResult, Termination
from src.models.user import User
from src.services import (
    account_state,
    arena_results,
    arena_schedule,
    contact_rules,
    drain,
    event_rules,
    player_kinds,
    tiebreaks,
)
from src.services import conference_match_rules as match_rules
from src.services.rating import classify_time_control, provisional_after
from src.services.tournament_rules import GameRecord

logger = logging.getLogger(__name__)

# After this many wins in a row the points for the following games are doubled ("fire").
FIRE_AFTER = 2
# Estimated game length in moves: it is used to compute the game duration and the arena's "last start" (game_length).
GAME_MOVES = 40
# Participant cap of one division; the next joiner opens a new division of the same arena.
DIVISION_SIZE = 500
# A Swiss division is smaller (owner, 10.12.2026: "better open Swiss 1 and Swiss 2 than hang"): a round of 256 players is
# paired in about 3 s (swiss_pairing.py, the matching grows with the cube of the field), so the 257th opens division 2.
SWISS_DIVISION_SIZE = 256
# A full Swiss division takes this many more players before the next one opens (task 39.151): a division of one player
# ends at its first round without a game (_open_round). Before the start the overflow waits in the last division and,
# past the slack, moves on as one block with the next entrant (_swiss_overflow); after it a late entrant takes the slack
# of any running division. The matching grows with the cube of the field: 272 players cost about a fifth more than 256.
SWISS_DIVISION_SLACK = 16
# A draw by agreement before this number of half-moves (20 is 10 moves) brings no points in an arena.
EARLY_DRAW_PLIES = 20
# A decisive arena game shorter than this many half-moves is a short game (owner decision 15.12.2026, review finding
# P2-14): a win and a resignation after 1.e4 e5 must not farm the table. Since the owner decision of 16.12.2026 (TD-34,
# option "c") only a repeat is voided - the first short game of a pair in an arena counts as usual (a quick mate, or an
# opponent resigning to cost the leader a win, is a real result); farming needs the same pair again and again.
MIN_DECISIVE_PLIES = 10
# Short-game endings the winner did not arrange: the opponent's dropped connection and a fair-play verdict always count
# (owner decision 16.12.2026, TD-34).
SHORT_WIN_ALWAYS_COUNTS = frozenset({Termination.ABANDONED, Termination.FAIR_PLAY})
# How many points a win with "berserk" adds.
BERSERK_BONUS = 1
# "Berserk" without increment is available only with a base above this one (a minute): in the 1+0 control it does not exist.
BERSERK_MIN_BASE_MS = 60_000
# How far ahead the scheduled arenas are created (ensure_schedule).
LOOKAHEAD = timedelta(hours=6)
# How long before an arena starts the reminder is sent (send_reminders).
REMIND_BEFORE = timedelta(minutes=5)
# How many seconds the waiting-for-a-pair marker lives: the client repeats "Play", and a player who left drops out of waiting
# by themselves.
WAIT_TTL_S = 120
# The lifetime of the whole waiting hash, refreshed by every write (task 45.20, F-14): an entry counts for WAIT_TTL_S
# anyway, so once nobody has pressed "Play" for this long the hash holds only stale entries and goes - an arena that
# ended does not leave its key in Redis forever.
WAIT_KEY_TTL_S = 2 * WAIT_TTL_S
# A person is paired only with people whose page asked within this many seconds (task 41.38): the page repeats "Play" every
# 2 s (WAIT_POLL_MS on the client), so a few missed repeats are forgiven, while a page closed or frozen longer is never
# given a game - its player would lose it by the first-move abort (game_state.FIRST_MOVE_ABORT_MS, 30 s) and the other
# would wait in vain. A search in a background tab keeps working while the browser still runs its timers (Chrome slows a
# hidden tab to one timer a minute only after five minutes); then it pauses until the tab is back. The page also leaves
# the line on its own when it is closed (pagehide, a keepalive leave-waiting).
PAGE_PRESENT_S = 10
# A player's own "stop waiting" is remembered this long (task 39.207): a pair start that failed after taking them off the
# line does not put them back. Past it the entry such a start would restore is older than PAGE_PRESENT_S - never paired.
WAIT_CANCEL_TTL_S = 2 * PAGE_PRESENT_S
# Refusals of a pair's start that are about the moment, not the arena (task 42.7): the presser keeps waiting, and the
# opponent too unless they are the busy one (OPPONENT_BUSY). Any other refusal goes to the presser as before. The drain
# is one of them (owner decision of 22.12.2026): an update refuses new games for the few seconds its old API stops
# (scripts/deploy/update.sh), and a search must outlast that, not end on it.
RETRY_PAIRING_CODES = frozenset({"players_busy", "opponent_in_game", drain.DRAINING_CODE})
OPPONENT_BUSY = "opponent_in_game"
# A reservation clash (task 42.7): either player may be the one being started into another game right now.
PLAYERS_BUSY = "players_busy"
# The start found an account closing (task 39.214, matchmaker._start_reserved_game): that opponent is skipped and not put
# back on the line; the next candidate is tried.
ACCOUNT_CLOSING = "player_not_found"
# The refusal a player gets for pressing "Play" while in a live game outside this arena (task 51.6): the code the start
# itself gives the presser in that case (matchmaker._ensure_not_in_game).
SELF_BUSY = "self_in_game"
# The game's transaction found one of the pair's entries left (withdrawn) or gone (task 39.234): the opponent's leave
# sends the presser on to the next waiting player, the presser's own answers this code, as ready's first check does.
WITHDRAWN = "event_withdrawn"
# How many waiting opponents one "Play" tries, nearest first, when the opponent is the one who cannot start (task 51.6):
# a busy nearest opponent no longer leaves the presser waiting while others wait too. Bounded, so one press never walks
# the whole line - each try is a reservation and a database transaction.
MAX_PAIRING_ATTEMPTS = 3
# Formats that run in rounds (rather than "play while time lasts"): they have their own end (finished_at) and no "fire".
ROUND_FORMATS = ("swiss", "match")


def _now() -> datetime:
    return datetime.now(UTC)


def site_arena() -> ColumnElement[bool]:
    """
    The condition "an arena of the site itself" (schedule, divisions, one-off), not one a custom tournament runs in
    (sprint 47, src/services/events.py) nor a division of one (it has the tournament's arena as parent_id): those have
    their own list and stay out of the site's arena lists, league and trophies.
    """
    return ~select(Event.id).where(Event.arena_id == func.coalesce(Arena.parent_id, Arena.id)).exists()


# Which tournaments the monthly season tables count (task 46.7 R-10, consistency review of 09.12). One rule for both:
# only the site's own tournaments (site_arena) - a custom tournament is its organiser's, and two friends would farm a
# season table in one. The formats differ on purpose and are named here side by side:
# - the player league (arena_league) sums one player's points, so it takes only arenas: a Swiss scores per game without
#   streaks and a conference match in match units, and adding those to arena points would mix scales;
# - the Conference Cup (conferences.cup) sums each conference's best players per tournament, and every conference has
#   the same Swisses and matches open to it, so it takes every format.
LEAGUE_FORMATS: tuple[str, ...] = ("arena",)
CUP_FORMATS: tuple[str, ...] = ARENA_FORMATS


def season_arena(formats: tuple[str, ...]) -> ColumnElement[bool]:
    """The condition "this tournament counts for a season table of these formats" (the rule above)."""
    return and_(Arena.format.in_(formats), site_arena())


async def event_of(db: AsyncSession, arena: Arena) -> int | None:
    """The custom tournament (sprint 47) this arena - or the arena it is a division of - runs; None for a site arena."""
    found: int | None = await db.scalar(select(Event.id).where(Event.arena_id == (arena.parent_id or arena.id)))
    return found


def game_length(arena: Arena) -> timedelta:
    """How long a game of the arena's time control lasts: both players spend base and increment on GAME_MOVES moves."""
    return timedelta(milliseconds=2 * (arena.base_time_ms + GAME_MOVES * arena.increment_ms))


def last_start(arena: Arena) -> datetime:
    """The last moment when the arena still creates pairs: a game manages to finish by the announced end."""
    return max(as_utc(arena.starts_at), as_utc(arena.ends_at) - game_length(arena))


def berserk_allowed(arena: Arena) -> bool:
    """Berserk exists in arenas except bullet without increment with a base up to a minute (1+0):
    half a minute without increment is a lottery."""
    if (arena.format or "arena") != "arena":
        return False
    return arena.increment_ms > 0 or arena.base_time_ms > BERSERK_MIN_BASE_MS


def early_draw_plies(arena: Arena) -> int:
    """
    Below how many half-moves an agreed draw brings no points in this arena's games (EARLY_DRAW_PLIES); 0 - no such rule
    (a Swiss or a match round counts as usual). The client warns a player who offers or accepts such a draw (task 46.6)
    from this number, so the rule and the warning cannot disagree.
    """
    return 0 if arena.format in ROUND_FORMATS else EARLY_DRAW_PLIES


def pairing_open(arena: Arena, now: datetime | None = None) -> bool:
    """The arena is creating pairs now: format arena, the start has come, the "last start" has not yet."""
    now = now or _now()
    return (arena.format or "arena") == "arena" and as_utc(arena.starts_at) <= now < last_start(arena)


def status(arena: Arena, now: datetime | None = None, open_games: int = 0) -> str:
    """
    scheduled → running (pairs are created) → closing (no more pairs: games are finishing or time remains until the end) →
    finished (the end has come and all games are finished — the results are final). open_games is the number of unfinished
    games
    of the arena, supplied by the caller. Swiss: scheduled → running → finished (when finished_at is recorded, i.e.
    the last round has been played), its announced end does not affect the status.
    """
    now = now or _now()
    if now < as_utc(arena.starts_at):
        return "scheduled"
    if arena.format in ROUND_FORMATS:
        return "finished" if arena.finished_at is not None else "running"
    if now < last_start(arena):
        return "running"
    return "closing" if open_games > 0 or now < as_utc(arena.ends_at) else "finished"


async def open_games(db: AsyncSession, arena_id: int) -> int:
    """Number of arena games without a result (arena_games.result is empty): in progress or not yet counted."""
    return await db.scalar(select(func.count()).select_from(ArenaGame).where(
        ArenaGame.arena_id == arena_id, ArenaGame.result.is_(None))) or 0


async def ensure_schedule(db: AsyncSession, now: datetime | None = None) -> None:
    """
    Brings the arenas of the nearest LOOKAHEAD in line with the conference schedule: creates missing ones (each — once), and
    removes arenas that have not
    started yet and are no longer in the schedule (it was changed or a conference was disabled) — if nobody
    joined them. The removal takes the same row lock as join (task 43.14, P2-16): the "nobody joined" check and the
    delete are one step against a join, so a join either lands first and keeps the arena, or finds it gone
    (arena_not_found) - it used to fail on the foreign key, or its entry was deleted with the arena (ON DELETE CASCADE).
    """
    now = now or _now()
    horizon = max(LOOKAHEAD, match_rules.MATCH_LOOKAHEAD)
    plan: dict[tuple[str, datetime], Arena] = {}
    for item in arena_schedule.planned(now, LOOKAHEAD):
        plan[(item.schedule_key, item.starts_at)] = Arena(
            schedule_key=item.schedule_key, conference=item.conference, base_time_ms=item.slot.base_time_ms,
            increment_ms=item.slot.increment_ms, starts_at=item.starts_at, ends_at=item.ends_at,
            format=item.slot.format, rounds=item.slot.rounds)
    # Conference matches are visible for sign-up in advance — MATCH_LOOKAHEAD ahead.
    slot = match_rules.MATCH_SLOT
    for match in match_rules.planned_matches(now, match_rules.MATCH_LOOKAHEAD, arena_schedule.active_conferences()):
        plan[(match.schedule_key, match.starts_at)] = Arena(
            schedule_key=match.schedule_key, conference=match.home, opponent_conference=match.guest,
            base_time_ms=slot.base_time_ms, increment_ms=slot.increment_ms, starts_at=match.starts_at,
            ends_at=match.ends_at, format=slot.format, rounds=slot.rounds)
    rows = (await db.execute(select(Arena.id, Arena.schedule_key, Arena.starts_at).where(
        Arena.schedule_key.is_not(None), Arena.ends_at > now, Arena.starts_at < now + horizon))).all()
    existing = {(key, as_utc(starts_at)) for _, key, starts_at in rows}
    for slot_key, new_arena in plan.items():
        if slot_key not in existing:
            try:
                async with db.begin_nested():  # a savepoint: a lost race rolls back only this arena
                    db.add(new_arena)
            except IntegrityError:
                # A parallel request created this slot a moment ago (uq_arenas_schedule_slot): it exists, nothing to do.
                logger.debug("Arena slot %s at %s already created by a parallel request", *slot_key)
    stale = [arena_id for arena_id, key, starts_at in rows
             if as_utc(starts_at) > now and (key, as_utc(starts_at)) not in plan]
    if stale:
        # In id order, so two schedule passes lock in the same order; the players are read after the lock.
        await db.execute(select(Arena.id).where(Arena.id.in_(stale)).order_by(Arena.id).with_for_update())
        taken = set((await db.execute(select(ArenaPlayer.arena_id).where(ArenaPlayer.arena_id.in_(stale)))).scalars())
        empty = [arena_id for arena_id in stale if arena_id not in taken]
        if empty:
            await db.execute(delete(ArenaReminder).where(ArenaReminder.arena_id.in_(empty)))
            await db.execute(delete(Arena).where(Arena.id.in_(empty)))
    await db.commit()


def points(result_for_player: float, streak_before: int) -> int:
    """
    Points for a game: win 2, draw 1; on "fire" (FIRE_AFTER wins in a row) — doubled. result_for_player is 1.0, 0.5 or
    0.0; streak_before is the player's win streak before this game (in Swiss 0 is passed — there is no "fire" there).
    """
    base = arena_results.BASE_POINTS[result_for_player]
    return base * 2 if streak_before >= FIRE_AFTER else base


async def _player(db: AsyncSession, arena_id: int, user_id: int) -> ArenaPlayer | None:
    return (await db.execute(
        select(ArenaPlayer).where(ArenaPlayer.arena_id == arena_id, ArenaPlayer.user_id == user_id)
    )).scalar_one_or_none()


async def is_player(db: AsyncSession, arena_id: int, user_id: int) -> bool:
    """Whether the user joined this arena (a row of arena_players, withdrawn or not)."""
    return await _player(db, arena_id, user_id) is not None


async def get(db: AsyncSession, arena_id: int) -> Arena:
    arena = await db.get(Arena, arena_id)
    if arena is None:
        raise DomainError("arena_not_found")
    return arena


def check_entry(user: User) -> None:
    """
    Admission to an arena: the only condition is fair play. Rating and the number of games played do not affect entry
    (owner decision: no division of players by strength), a newcomer may meet the strongest.
    """
    if user.is_cheater:
        raise DomainError("arena_fair_play")


async def divisions(db: AsyncSession, arena: Arena) -> list[Arena]:
    """All divisions of one arena in order: the first (root) record and records that have it in parent_id."""
    root_id = arena.parent_id or arena.id
    return list((await db.execute(select(Arena).where(
        (Arena.id == root_id) | (Arena.parent_id == root_id)).order_by(Arena.division))).scalars().all())


async def has_entry(db: AsyncSession, arena: Arena, user_id: int) -> bool:
    """Whether the player has an entry in any division of this arena (one who left after the start still has it)."""
    family_ids = [a.id for a in await divisions(db, arena)]
    return await db.scalar(select(ArenaPlayer.id).where(
        ArenaPlayer.arena_id.in_(family_ids), ArenaPlayer.user_id == user_id).limit(1)) is not None


async def _family_counts(db: AsyncSession, family_ids: list[int]) -> dict[int, int]:
    """The number of participants of each division of an arena family."""
    return dict((await db.execute(select(ArenaPlayer.arena_id, func.count()).where(
        ArenaPlayer.arena_id.in_(family_ids)).group_by(ArenaPlayer.arena_id))).tuples().all())


async def join(db: AsyncSession, arena: Arena, user: User, *, admitted: bool = False,
               late_rounds: int | None = None) -> ArenaPlayer:
    """
    Joining an arena: admission, then the first division with room that is not finished (or a new one, with the root's
    time, rules and conferences; a full Swiss first takes its slack, and a new division opened before the start takes the
    full one's overflow with it - _swiss_overflow, task 39.151). Already a participant of any division — their record,
    without re-checking admission.
    A finished arena — arena_finished, an arena after the "last start" — arena_pairing_closed. The participant record
    stores the category rating and the conference at the time of joining.

    A custom tournament's arena (sprint 47) is entered only through events.join, which checks the audience and passes
    admitted=True (event_entry_only otherwise): it has no divisions - its organiser's cap (events.max_players) is counted
    under the same root lock, so two players racing for the last seat cannot both get it (event_full).
    """
    now = _now()
    if status(arena, now) == "finished":
        raise DomainError("arena_finished")
    if arena.format == "arena" and now >= last_start(arena):
        raise DomainError("arena_pairing_closed")
    from src.services import conferences

    # One join at a time per arena family (task 42.8): the root row lock serialises the "first non-full, unfinished
    # division or a new one" choice and the "already a participant" check, so two joins on a full division open two
    # numbered divisions and a double click gives one entry instead of a unique-key error. Held until this transaction
    # ends: the commit below, or - for an existing entry or a refusal - the end of the request's session.
    if await db.scalar(select(Arena.id).where(Arena.id == (arena.parent_id or arena.id)).with_for_update()) is None:
        # Removed from the schedule a moment ago by ensure_schedule (it had nobody yet), under this same lock.
        raise DomainError("arena_not_found")
    cap = await db.scalar(select(Event.max_players).where(Event.arena_id == (arena.parent_id or arena.id)))
    if cap is not None and not admitted:
        raise DomainError("event_entry_only")
    if arena.format == "match":
        existing_player = await _player(db, arena.id, user.id)
        if existing_player:
            return existing_player
        check_match_entry(arena, user, now)
    family = await divisions(db, arena)
    family_ids = [a.id for a in family]
    existing = await db.scalar(select(ArenaPlayer).where(
        ArenaPlayer.arena_id.in_(family_ids), ArenaPlayer.user_id == user.id))
    if existing:
        return existing
    # Finished or cancelled a moment ago (a custom tournament's cancel sets finished_at, task 47.5), read under the lock.
    if await db.scalar(select(Arena.finished_at).where(Arena.id == family[0].id)
                       .execution_options(populate_existing=True)) is not None:
        raise DomainError("arena_finished")
    # A custom Swiss's late entry (task 47.4), read again under the root lock: a round opened a moment ago counts.
    if late_rounds is not None and (await db.scalar(select(Arena.current_round).where(
            Arena.id == family[0].id).execution_options(populate_existing=True)) or 0) > late_rounds:
        raise DomainError("event_late_entry_closed", round=late_rounds)
    check_entry(user)
    counts = await _family_counts(db, family_ids)
    carried: list[ArenaPlayer] = []
    if cap is not None:
        if counts.get(family[0].id, 0) >= cap:
            raise DomainError("event_full", max=cap)
        target: Arena | None = family[0]
    else:
        size = SWISS_DIVISION_SIZE if arena.format == "swiss" else DIVISION_SIZE
        target = await _division_with_room(db, family, counts, size)
        if target is None and arena.format == "swiss":
            target, carried = await _swiss_overflow(db, family, counts, now)
    if target is None:
        root = family[0]
        # Both sides of a conference match (task 39.145): without the opponent conference a match's next division
        # has no boards.
        target = Arena(schedule_key=None, base_time_ms=root.base_time_ms, increment_ms=root.increment_ms,
                       starts_at=root.starts_at, ends_at=root.ends_at, format=root.format, rounds=root.rounds,
                       division=family[-1].division + 1, parent_id=root.id, conference=root.conference,
                       opponent_conference=root.opponent_conference)
        db.add(target)
        await db.flush()
        for entry in carried:  # the overflow of the full division that has not started moves with this entrant
            entry.arena_id = target.id
    category = classify_time_control(arena.base_time_ms, arena.increment_ms)
    # The conference is remembered at entry (33.6): a late change of country does not change this arena's standing.
    player = ArenaPlayer(arena_id=target.id, user_id=user.id, rating=user.rating_for(category),
                         conference=conferences.conference_of(user.country))
    db.add(player)
    await db.commit()
    await db.refresh(player)
    return player


async def _division_with_room(db: AsyncSession, family: list[Arena], counts: dict[int, int],
                              size: int) -> Arena | None:
    """
    The first of the given divisions of an arena family (in the order given) with room that is not finished, or None
    (task 39.145): a Swiss round finishes a division left with fewer than two players (_open_round), and a late entrant
    placed there would never get a game. join has already locked the root (the division without a parent) and read its
    finished_at. Another division is read with a key-share lock: a round opening that holds its row (advance_swiss,
    FOR UPDATE) is waited for and its finish seen, and one that comes later waits for this entry and counts it. The
    entry's foreign key takes the same lock on the division it enters anyway, so there the read adds no new wait; a
    finished division it passes may make it wait for an award transaction that holds that row (arena_awards), which
    waits on nothing join holds.
    """
    for division in family:
        if counts.get(division.id, 0) >= size:
            continue
        if division.parent_id is not None and await db.scalar(select(Arena.finished_at).where(
                Arena.id == division.id).with_for_update(read=True, key_share=True)) is not None:
            continue
        return division
    return None


async def _swiss_overflow(db: AsyncSession, family: list[Arena], counts: dict[int, int],
                          now: datetime) -> tuple[Arena | None, list[ArenaPlayer]]:
    """
    Where a Swiss entrant goes when every division that is not finished is full (task 39.151): a new division of one
    player would end at its first round without a game (_open_round). First the slack - up to SWISS_DIVISION_SLACK more
    in a division: before the start only in the last one (the earlier ones stay at SWISS_DIVISION_SIZE, keeping their
    slack for late entrants), after it in any running one, the latest first. Past the slack join opens a new division;
    if the last division has not opened a round yet, its entries beyond SWISS_DIVISION_SIZE (the latest seated, by the
    entry's id: joined_at is the start of a transaction that may have waited for the root lock) are returned to move
    there with the entrant, so no division starts with a single player. Returns (division with slack, []) or (None,
    entries to move).

    Locks: join holds the root. The last division is locked here (FOR UPDATE) and its round and finish read under that
    lock, then its entries - the order of withdraw (root, division, entries) - so a round opening (advance_swiss, the
    division's FOR UPDATE) either commits first, and its seated players stay where they were seated, or waits and pairs
    only the entries left. A division opened after the start can still end up alone (every running division full past
    its slack, or a round that opened a moment before): it ends at its first round as before.
    """
    started = now >= as_utc(family[0].starts_at)
    candidates = list(reversed(family)) if started else family[-1:]
    target = await _division_with_room(db, candidates, counts, SWISS_DIVISION_SIZE + SWISS_DIVISION_SLACK)
    if target is not None:
        return target, []
    last = family[-1]
    current_round, finished_at = (await db.execute(
        select(Arena.current_round, Arena.finished_at).where(Arena.id == last.id).with_for_update()
        .execution_options(populate_existing=True))).one()
    if finished_at is not None or (current_round or 0) != 0:
        return None, []
    beyond = (await db.execute(
        select(ArenaPlayer).where(ArenaPlayer.arena_id == last.id)
        .order_by(ArenaPlayer.id).offset(SWISS_DIVISION_SIZE).with_for_update()
        .execution_options(populate_existing=True))).scalars().all()
    if beyond:
        # The players who move are not told (their page follows them, division_arena_id): a trace for support.
        logger.info("arena %s: %s entries of division %s move on with a new division (task 39.151)",
                    family[0].id, len(beyond), last.division)
    return None, list(beyond)


def check_match_entry(arena: Arena, user: User, now: datetime) -> None:
    """
    Sign-up for a conference match: fair play, sign-up still open (match_entry_closed), the player has a conference
    (match_no_conference) and it is one of the two sides of the match (match_wrong_conference). There are no strength
    thresholds.
    """
    from src.services import conferences

    check_entry(user)
    if not match_rules.entry_open(as_utc(arena.starts_at), now):
        raise DomainError("match_entry_closed")
    conference = conferences.conference_of(user.country)
    if conference is None:
        raise DomainError("match_no_conference")
    if conference not in (arena.conference, arena.opponent_conference):
        raise DomainError("match_wrong_conference")


def _wait_key(arena_id: int) -> str:
    return f"arena:{arena_id}:waiting"


def _wait_cancel_key(arena_id: int, user_id: int) -> str:
    return f"arena:{arena_id}:cancelled:{user_id}"


async def pairable_ids(db: AsyncSession, user_ids: Iterable[int]) -> set[int]:
    """
    The players among user_ids who may get a new game in an arena: the table rule player_kinds.standing_players (an
    open account without the cheater flag, task 46.1). join checks the flag only at entry, so a player flagged or closed
    during a running arena is left out of every new pairing - the lobby (ready), a Swiss round and a match board (task
    39.54); a game already in progress finishes as usual (mark_cheater returns the rating of their victims).
    """
    wanted = set(user_ids)
    if not wanted:
        return set()
    return set((await db.execute(select(User.id).where(
        User.id.in_(wanted), *player_kinds.standing_players()))).scalars())


async def _mark_waiting(arena_id: int, user_id: int, since: str) -> None:
    """Puts a player on the arena's waiting list since `since` (a timestamp) and renews the list's lifetime, in one MULTI."""
    key = _wait_key(arena_id)
    async with redis_module.redis_client.pipeline(transaction=True) as pipe:
        pipe.hset(key, mapping={str(user_id): since})
        pipe.expire(key, WAIT_KEY_TTL_S)
        await pipe.execute()


async def withdraw(db: AsyncSession, arena: Arena, user_id: int, now: datetime | None = None) -> int:
    """
    Leave an arena (task 47.4 for player tournaments; every arena since the owner report of 13.12.2026: no tournament is a
    trap). Before the start, with no round played yet, the entry is removed with the player's start reminder (set from
    any division's page) and the seat
    is free; after it the entry stays for the results with withdrawn_at set: the lobby refuses the player (ready; a
    press that read them present before this commit is refused in its game's transaction, _arena_row, task 39.234) and a
    Swiss round leaves them out. Locks first the root arena row (join's lock), then the division the entry is in (the
    row advance_swiss locks before its entries), then the entry - so none of them waits on another in a circle - and reads
    the round under those locks: a round opened a moment ago seats the player, who then withdraws instead of being deleted
    with a game in play. Does not commit: the caller commits and then calls leave_waiting with the returned arena id (no
    row lock is held across Redis). Not a participant of any division - arena_not_joined.
    """
    now = now or _now()
    root_id = arena.parent_id or arena.id
    root = (await db.execute(select(Arena).where(Arena.id == root_id).with_for_update()
                             .execution_options(populate_existing=True))).scalar_one()
    family_ids = [a.id for a in await divisions(db, root)]
    entry_arena_id = await db.scalar(select(ArenaPlayer.arena_id).where(
        ArenaPlayer.arena_id.in_(family_ids), ArenaPlayer.user_id == user_id))
    if entry_arena_id is None:
        raise DomainError("arena_not_joined")
    division = root if entry_arena_id == root.id else (await db.execute(
        select(Arena).where(Arena.id == entry_arena_id).with_for_update()
        .execution_options(populate_existing=True))).scalar_one()
    player = (await db.execute(select(ArenaPlayer).where(ArenaPlayer.arena_id == entry_arena_id,
                                                         ArenaPlayer.user_id == user_id).with_for_update()
                               .execution_options(populate_existing=True))).scalar_one_or_none()
    if player is None:                     # removed by its organiser a moment ago, under the same locks
        raise DomainError("arena_not_joined")
    if now < as_utc(root.starts_at) and (division.current_round or 0) == 0:
        await db.execute(delete(ArenaReminder).where(ArenaReminder.arena_id.in_(family_ids),
                                                     ArenaReminder.user_id == user_id))
        await db.delete(player)
    else:
        player.withdrawn_at = player.withdrawn_at or now
    return entry_arena_id


def come_back(player: ArenaPlayer) -> bool:
    """
    A player who left an arena after its start joins it again (join returned their kept entry): pairing resumes and the
    no-shows that withdrew them count again from zero. True - the entry changed and the caller commits; called while
    join's root lock is still held, so a leave cannot slip in between.
    """
    if player.withdrawn_at is None:
        return False
    player.withdrawn_at = None
    player.missed_in_row = 0
    return True


async def leave_waiting(arena_id: int, user_id: int) -> None:
    await redis_module.redis_client.hdel(_wait_key(arena_id), str(user_id))


async def cancel_waiting(arena_id: int, user_id: int) -> None:
    """
    The player's own "stop waiting" (the page's button or its close): the mark first, then the removal, so a pair start
    that took them off the line a moment ago and failed sees the mark when it would put them back (_restore_waiting).
    """
    await redis_module.redis_client.set(_wait_cancel_key(arena_id, user_id), "1", ex=WAIT_CANCEL_TTL_S)
    await leave_waiting(arena_id, user_id)


async def _restore_waiting(arena_id: int, user_id: int, since: str) -> None:
    """
    Puts an opponent a failed pair start took off the line back with their own time (task 42.7) - unless they stopped
    waiting meanwhile (task 39.207): the cancel mark is read before the write and again after it (a cancel landing in
    between found nothing to remove, but its mark is set before its removal). Never over a newer entry: a fresh "Play"
    of theirs since keeps its own time (HSETNX).
    """
    client = redis_module.redis_client
    cancel_key = _wait_cancel_key(arena_id, user_id)
    if await client.exists(cancel_key):
        return
    key = _wait_key(arena_id)
    await client.hsetnx(key, str(user_id), since)
    await client.expire(key, WAIT_KEY_TTL_S)
    if await client.exists(cancel_key):
        await leave_waiting(arena_id, user_id)


async def waiting_ids(arena_id: int, within_s: float = WAIT_TTL_S) -> set[int]:
    """
    Players waiting for a pair in the arena: entries of the Redis hash arena:{id}:waiting (player → the time of their
    last "Play", which the page repeats while it searches) not older than within_s (at most WAIT_TTL_S). A smaller within_s
    keeps only those still on the page (the house bots, task 41.36). Entries older than WAIT_TTL_S are deleted along the way.
    """
    raw = await redis_module.redis_client.hgetall(_wait_key(arena_id))
    now = _now().timestamp()
    ages = {int(uid): now - float(since) for uid, since in raw.items()}
    stale = [uid for uid in raw if ages[int(uid)] >= WAIT_TTL_S]
    if stale:
        await redis_module.redis_client.hdel(_wait_key(arena_id), *stale)
    return {uid for uid, age in ages.items() if age < min(within_s, WAIT_TTL_S)}


async def _last_opponent(db: AsyncSession, arena_id: int, user_id: int) -> int | None:
    row = (await db.execute(
        select(ArenaGame.white_id, ArenaGame.black_id)
        .where(ArenaGame.arena_id == arena_id, (ArenaGame.white_id == user_id) | (ArenaGame.black_id == user_id))
        .order_by(ArenaGame.id.desc()).limit(1)
    )).first()
    if row is None:
        return None
    opponent: int = row[1] if row[0] == user_id else row[0]
    return opponent


async def _whites(db: AsyncSession, arena_id: int, user_id: int) -> int:
    return await db.scalar(select(func.count()).select_from(ArenaGame).where(
        ArenaGame.arena_id == arena_id, ArenaGame.white_id == user_id)) or 0


async def ready(db: AsyncSession, arena: Arena, user: User, partners: set[int] | None = None) -> JsonObject:
    """
    "Play": the player waits for a pair. If someone else is waiting — a pair and a game at once; otherwise the player stays
    waiting
    (the client repeats the request until a game starts). Returns {"game_id": ...} or {"waiting": true}. If the player already
    has
    a game of this arena in progress (another player formed the pair and the page still repeats the request) — its id, without
    new waiting:
    otherwise the next player to press "Play" would be paired with a busy player. partners limits whom the player may be
    paired with (a house bot is sent to one person or one bot, task 41.36); None - anyone waiting. Two players with a
    block between them are never paired, and a pair whose start is refused for the moment (RETRY_PAIRING_CODES) leaves
    both waiting, the busy opponent excepted (task 42.7); when the opponent is the one who cannot start, the next nearest
    waiting one is tried, up to MAX_PAIRING_ATTEMPTS (task 51.6). A presser in a live game outside this arena is refused
    with SELF_BUSY and not put on the line. Swiss and match rounds (advance_swiss) pair by the standings: a site round
    does not look at blocks (a round is not a choice of opponent), a custom Swiss keeps blocked and forbidden pairs apart
    while another complete pairing exists (task 47.3c, _pairs_to_avoid).
    """
    from src.services.connection_manager import manager
    from src.services.game_state import state_manager
    from src.services.matchmaker import MatchmakingError, matchmaker

    now = _now()
    if arena.format != "arena" or now < as_utc(arena.starts_at) or now >= as_utc(arena.ends_at):
        raise DomainError("arena_not_running")
    if not pairing_open(arena, now):
        raise DomainError("arena_pairing_closed")
    me = await _player(db, arena.id, user.id)
    if me is None:
        raise DomainError("arena_not_joined")
    if me.withdrawn_at is not None:      # left the arena after its start (withdraw): no new game
        await leave_waiting(arena.id, user.id)
        raise DomainError(WITHDRAWN)
    try:
        # Flagged after joining (task 39.55): no new game, and the waiting line forgets them. A closed account does not
        # get here - its sessions are revoked when deletion is requested (task 42.11); a waiting one is dropped below.
        check_entry(user)
    except DomainError:
        await leave_waiting(arena.id, user.id)
        raise
    playing = await current_game(db, arena.id, user.id)
    if playing is not None:
        await leave_waiting(arena.id, user.id)
        return {"game_id": playing}
    # The reads of the press are done: the Redis calls below (asked every PAGE_PRESENT_S by each waiting player) hold no
    # pool connection (task 39.236), as leave-waiting does; the next query opens a fresh short transaction.
    await end_reads(db)
    # A player in a live game outside this arena (a lobby game, task 51.6) does not wait: on the line they would be paired
    # by the next press, whose start then failed on them. Their own start would refuse them with the same code.
    live = await state_manager.get_active_game_id(user.id)
    if live is not None:
        await leave_waiting(arena.id, user.id)
        if await current_game(db, arena.id, user.id) == live:   # this arena's game, started since the read above
            return {"game_id": live}
        raise MatchmakingError(SELF_BUSY)
    # A new "Play" lifts the player's own earlier "stop waiting" (task 39.207), then puts them on the line.
    await redis_module.redis_client.delete(_wait_cancel_key(arena.id, user.id))
    await _mark_waiting(arena.id, user.id, str(_now().timestamp()))
    # During a drain no pair can start: the presser stays on the line and their page repeats "Play", so the first repeat
    # after it pairs them - nobody is taken off the line for a start bound to fail.
    if await drain.is_draining():
        return {"waiting": True}
    # partners: a house bot pairs only with the one it was sent to (task 41.36); a person - with anyone waiting.
    # Only those whose page is still asking (PAGE_PRESENT_S, task 41.38).
    others = [uid for uid in await waiting_ids(arena.id, PAGE_PRESENT_S)
              if uid != user.id and (partners is None or uid in partners)]
    # A block (either way) is not a ban from the arena: the two simply are not paired (task 42.7, as for a challenge).
    blocked = await contact_rules.blocked_among(db, user.id, others)
    # A player flagged or closed while waiting is not paired and leaves the line (task 39.55).
    standing = await pairable_ids(db, others)
    stale = set(others) - standing
    if stale:
        await end_reads(db)              # no pool connection held across the Redis calls (task 39.236)
    for uid in stale:
        await leave_waiting(arena.id, uid)
    others = [uid for uid in others if uid not in blocked and uid in standing]
    if not others:
        return {"waiting": True}
    players = {p.user_id: p for p in (await db.execute(
        select(ArenaPlayer).where(ArenaPlayer.arena_id == arena.id, ArenaPlayer.user_id.in_(others))
    )).scalars()}
    # One who left the arena (withdraw) while still in the waiting line is not paired and leaves it.
    gone = [uid for uid, p in players.items() if p.withdrawn_at is not None]
    if gone:
        await end_reads(db)              # no pool connection held across the Redis calls (task 39.236)
    for uid in gone:
        await leave_waiting(arena.id, uid)
        players.pop(uid)
    others = [uid for uid in others if uid in players]
    if not others:
        return {"waiting": True}
    last = await _last_opponent(db, arena.id, user.id)

    def distance(uid: int) -> tuple[int, int, int]:
        """The smaller, the better the opponent: first not the previous opponent, then the points gap, then the rating gap."""
        other = players.get(uid)
        if other is None:
            return (2, 0, 0)
        return (int(uid == last), abs(other.score - me.score), abs(other.rating - me.rating))

    # Nearest first; the next one is tried only when the opponent was the one who could not start (task 51.6).
    candidates = sorted(others, key=distance)[:MAX_PAIRING_ATTEMPTS]
    # Plain values from here on: a refused start (players_busy from the live-slot key) rolls the session back, which
    # expires every loaded row - reading arena.id or user.id after it would be a lazy load, MissingGreenlet in async code
    # (review of 42.7).
    arena_id, user_id, wait_key = arena.id, user.id, _wait_key(arena.id)
    base_ms, increment_ms, marker = arena.base_time_ms, arena.increment_ms, _game_marker(arena)
    await leave_waiting(arena_id, user_id)
    for opponent_id in candidates:
        white, black = (user_id, opponent_id)
        if await _whites(db, arena_id, user_id) > await _whites(db, arena_id, opponent_id):
            white, black = black, white
        opponent_since = await redis_module.redis_client.hget(wait_key, str(opponent_id))
        await leave_waiting(arena_id, opponent_id)
        try:
            started = await matchmaker.start_pvp_game(white, black, base_ms, increment_ms, connection_manager=manager,
                                                      db=db, initiator_id=user_id, is_rated=True, arena=marker,
                                                      record=_arena_row(arena_id, white, black))
        except MatchmakingError as exc:
            if exc.code == ACCOUNT_CLOSING:
                continue
            if exc.code == WITHDRAWN:
                # One of the two left since the read above (task 39.234); the game was rolled back. The presser's own
                # leave ends the press, and the opponent, still present, goes back on the line with their own time; an
                # opponent who left is not put back, and the next nearest is tried.
                try:
                    await _ensure_still_in(db, arena_id, user_id)
                except DomainError:
                    if opponent_since is not None and not await matchmaker.is_engaged(opponent_id):
                        await _restore_waiting(arena_id, opponent_id, opponent_since)
                    raise
                continue
            # The pair did not start (task 42.7): the opponent goes back to the list with their own time - unless they
            # are the one in another game or being started into one right now (a parallel "Play" won them, task 42.23:
            # put back, they were playing and waiting at once). The presser is not put back: their page repeats "Play"
            # and the next repeat either finds the game a parallel press started for them or puts them on the list
            # again. On a refusal about the moment the presser gets "waiting" instead of an error.
            if exc.code != OPPONENT_BUSY and opponent_since is not None and not await matchmaker.is_engaged(opponent_id):
                await _restore_waiting(arena_id, opponent_id, opponent_since)
            if exc.code not in RETRY_PAIRING_CODES:
                raise
            # A reservation clash is the presser's own when they still hold someone else's reservation (a parallel
            # press is starting their game): no next opponent then, the repeat finds that game. A drain that began
            # after the check above refuses every pair alike: no next opponent either.
            if exc.code == drain.DRAINING_CODE or (exc.code == PLAYERS_BUSY and await matchmaker.is_engaged(user_id)):
                return {"waiting": True}
            continue
        return {"game_id": started["game_id"]}
    return {"waiting": True}


async def _ensure_still_in(db: AsyncSession, arena_id: int, user_id: int) -> None:
    """The presser's entry, read again after a refused start: gone - arena_not_joined, left - event_withdrawn."""
    entry = (await db.execute(select(ArenaPlayer.withdrawn_at).where(
        ArenaPlayer.arena_id == arena_id, ArenaPlayer.user_id == user_id))).one_or_none()
    if entry is None:
        raise DomainError("arena_not_joined")
    if entry.withdrawn_at is not None:
        raise DomainError(WITHDRAWN)


def _arena_row(arena_id: int, white: int, black: int) -> Callable[[AsyncSession, int], Awaitable[None]]:
    """
    The arena game's row, added in the game's own commit (task 42.6): before, the row followed in a second transaction,
    after the game was live and announced - berserk was refused and an abort passed in that window, and a failed second
    commit left a game played for no points. First both entries are locked (in user id order) and read again (task
    39.234): ready read them without a lock, and a leave (withdraw, under the same entry lock) that committed since - or
    is committing right now: the lock waits for it - must not get a game; the pair is refused with WITHDRAWN and the
    matchmaker rolls the game back. The matchmaker calls this after claiming the live slots, the order a game's finish
    takes them in (slots, then entries). A leave that comes after this lock waits for the game's commit: the player then
    leaves a game in play, as any leave during one. The refused pair has lost what any refused start loses (a published
    lobby seek, watching a game: matchmaker._start_reserved_game), as with players_busy. The arena row is taken (FOR
    SHARE) before the entries (task 39.239): every path that locks both takes the row first, and none takes an entry and
    then the row (a finish locks no arena row).
    """
    async def add(session: AsyncSession, game_id: int) -> None:
        from src.services.matchmaker import MatchmakingError

        # The arena row first, FOR SHARE (task 39.239, cold audit of 31.12.2026): a leave and the event routes lock it
        # FOR UPDATE before an entry, and the ArenaGame insert below needs FOR KEY SHARE on it. Taken after the
        # entries, a leave holding the row and waiting on an entry deadlocked with this start (a 500 to one of them).
        # FOR SHARE keeps starts of one arena from waiting on each other.
        await session.execute(select(Arena.id).where(Arena.id == arena_id).with_for_update(read=True))
        entries = (await session.execute(
            select(ArenaPlayer.withdrawn_at).where(ArenaPlayer.arena_id == arena_id,
                                                   ArenaPlayer.user_id.in_((white, black)))
            .order_by(ArenaPlayer.user_id).with_for_update())).all()
        if len(entries) < 2 or any(left is not None for (left,) in entries):
            raise MatchmakingError(WITHDRAWN)
        session.add(ArenaGame(arena_id=arena_id, game_id=game_id, white_id=white, black_id=black))
    return add


def _game_marker(arena: Arena) -> JsonObject:
    """Arena game marker for the game state and the match_found event: the client shows "berserk" and the early-draw
    warning from it."""
    return {"arena_id": arena.id, "berserk_allowed": berserk_allowed(arena), "early_draw_plies": early_draw_plies(arena)}


async def is_arena_game(db: AsyncSession, game_id: int) -> bool:
    return await db.scalar(select(ArenaGame.id).where(ArenaGame.game_id == game_id)) is not None


async def game_state_fields(db: AsyncSession, game_id: int) -> dict[str, str]:
    """Arena fields for the game state restored from the database (game_state._recover_state_from_db)."""
    record = (await db.execute(select(ArenaGame).where(ArenaGame.game_id == game_id))).scalar_one_or_none()
    arena = await db.get(Arena, record.arena_id) if record is not None else None
    if record is None or arena is None:
        return {}
    fields = {"arena_id": str(arena.id), "berserk_allowed": "1" if berserk_allowed(arena) else "0",
              "early_draw_plies": str(early_draw_plies(arena))}
    for color in ("white", "black"):
        if getattr(record, f"{color}_berserk"):
            fields[f"{color}_berserk"] = "1"
    return fields


async def berserk(db: AsyncSession, game_id: int, user_id: int) -> JsonObject | None:
    """
    A player's "berserk" in an arena game: the new clock in the game state (Redis, the source of truth), the mark in the
    arena record (committed on its own), then the clock copy in the games row (task 42.17: locked and version-checked;
    a failed copy is queued for the catch-up like a failed move copy, so the berserk still reaches both players).
    Returns {"color", "state"} (the fresh game state) or None if berserk was already used; a refusal is DomainError.
    A repeat after a failed commit (the clock was cut in Redis, the row's mark never written) writes the mark and is
    announced like the first (task 39.207): the bonus for a win must not be lost to a failed write.
    """
    from src.services.game_state import state_manager

    record = (await db.execute(select(ArenaGame).where(ArenaGame.game_id == game_id))).scalar_one_or_none()
    if record is None or user_id not in (record.white_id, record.black_id):
        raise DomainError("berserk_unavailable")
    res = await state_manager.apply_berserk(game_id, user_id)
    if res["status"] == "error":
        raise DomainError(res["code"])
    if res["status"] != "ok" and (res["status"] != "ignored" or getattr(record, f"{res['color']}_berserk")):
        return None
    color = res["color"]
    setattr(record, f"{color}_berserk", True)
    await db.commit()
    # Copy of the clock in the game record: until the first move nobody updates it, and the state is restored from it.
    # Under the games row lock and never over a newer copy (task 42.17): a first move landing between the berserk in
    # Redis and this write has already copied the clock after the move, which includes the berserk.
    try:
        await state_manager.copy_clock_to_db(db, game_id, res["state"])
    except SoftTimeLimitExceeded:
        raise  # a Celery task's time is up (task 39.98): not this step's failure to carry on past
    except Exception:
        logger.exception("Could not copy the berserk clock of game %s to the database; queued for catch-up", game_id)
        await db.rollback()
        await state_manager.mark_db_sync_pending(game_id)
    return {"color": color, "state": res["state"]}


async def on_game_aborted(db: AsyncSession, game_id: int, no_show: str | None,
                          berserked: Iterable[str] = ()) -> bool:
    """
    Arena game cancelled before the first moves (without commit). no_show is the side that did not make the first move:
    it loses, the opponent wins with points (abort_game and the reconciliation of a claimed abort pass it, task 51.6).
    None (the side is unknown) - the game is closed without points so that the arena results do not wait for it forever.
    berserked - the sides the game state marks as berserk, copied onto the row like any finish (task 39.217): no bonus
    point, but the berserk counts.
    """
    if no_show in ("white", "black"):
        # A win by no-show has no berserk bonus: there was no risk at the board.
        winner = GameResult.BLACK_WINS if no_show == "white" else GameResult.WHITE_WINS
        return await on_game_finished(db, game_id, winner, berserk_bonus=False, no_show=no_show, berserked=berserked)
    game = await _locked_game(db, game_id)
    if game is None or game.result is not None:
        return False
    game.result, game.white_points, game.black_points = "*", 0, 0
    return True


async def _locked_game(db: AsyncSession, game_id: int) -> ArenaGame | None:
    """
    The arena game record under a row lock (SELECT ... FOR UPDATE) until the end of the transaction: a second simultaneous
    finish of the same game (the game event and reconciliation after a failure) waits and sees the already recorded result.
    populate_existing — re-read the row even if the object is already in the session.
    """
    return (await db.execute(
        select(ArenaGame).where(ArenaGame.game_id == game_id).with_for_update()
        .execution_options(populate_existing=True)
    )).scalar_one_or_none()


def short_game_voided(result: str, plies: int | None, termination: str | None, no_show: str | None,
                      pair_had_short_game: bool) -> bool:
    """
    Whether a decisive arena game scores nothing as a repeated short game (P2-14, owner decisions 15.12 and 16.12.2026):
    shorter than MIN_DECISIVE_PLIES, not a no-show (that win stands), not an ending in SHORT_WIN_ALWAYS_COUNTS, and the
    same pair already finished a short decisive game in this arena. A checkmate counts as short too: a cooperative mate
    in four is as easy to farm as a resignation.
    """
    short = result != GameResult.DRAW and no_show is None and plies is not None and plies < MIN_DECISIVE_PLIES
    return short and termination not in SHORT_WIN_ALWAYS_COUNTS and pair_had_short_game


async def _pair_had_short_game(db: AsyncSession, game: ArenaGame) -> bool:
    """
    Whether the two players of this game already finished a short decisive game in the same arena (either colours). An
    earlier short game that ended in SHORT_WIN_ALWAYS_COUNTS (an abandoned game, a fair-play decision) is not one: its
    win stands, so it must not void the pair's next honest short win either (task 39.211). The ending is read from the
    game row (games.termination); a no-show has no plies and is not short.
    """
    from src.models.game import Game

    pair = or_(and_(ArenaGame.white_id == game.white_id, ArenaGame.black_id == game.black_id),
               and_(ArenaGame.white_id == game.black_id, ArenaGame.black_id == game.white_id))
    always_counts = [termination.value for termination in SHORT_WIN_ALWAYS_COUNTS]
    found = await db.scalar(select(ArenaGame.id).join(Game, Game.id == ArenaGame.game_id).where(
        ArenaGame.arena_id == game.arena_id, ArenaGame.id != game.id, pair,
        ArenaGame.result.is_not(None), ArenaGame.result != GameResult.DRAW,
        ArenaGame.plies.is_not(None), ArenaGame.plies < MIN_DECISIVE_PLIES,
        or_(Game.termination.is_(None), Game.termination.not_in(always_counts)),
    ).limit(1))
    return found is not None


async def on_game_finished(db: AsyncSession, game_id: int, result: str, termination: str | None = None,
                           plies: int | None = None, berserk_bonus: bool = True, no_show: str | None = None,
                           berserked: Iterable[str] = ()) -> bool:
    """
    An arena game has finished: points, streaks, counters (without commit). False - this is not an arena game or it is
    already counted.
    result is "1-0", "0-1" or a draw; termination and plies are needed for the early-draw-by-agreement rule and the
    short-game rule (short_game_voided: a repeated short game of the same pair); berserk_bonus=False - a win without the
    berserk bonus (opponent's no-show); berserked - the sides the game state marks as berserk (task 39.207): copied onto
    the row, whose own mark may be missing after a failed commit. The game and the rows of both participants are taken
    under a lock (ordered by user_id so that crossing transactions do not wait for each other in a circle): points are
    not lost and are not awarded twice when games finish simultaneously.
    """
    game = await _locked_game(db, game_id)
    if game is None or game.result is not None:
        return False
    players = {p.user_id: p for p in (await db.execute(
        select(ArenaPlayer).where(ArenaPlayer.arena_id == game.arena_id,
                                  ArenaPlayer.user_id.in_((game.white_id, game.black_id)))
        .order_by(ArenaPlayer.user_id).with_for_update().execution_options(populate_existing=True)
    )).scalars()}
    white_score = game_outcome.white_score(result)
    # An agreed draw at the very start brings no points (and breaks the streak): the table is for games actually played.
    early_draw = (result == GameResult.DRAW and termination == Termination.DRAW_AGREEMENT
                  and plies is not None and plies < EARLY_DRAW_PLIES)
    # A repeated short decisive game of the same pair (P2-14, TD-34): the first one counts, farming needs repeats. The
    # pair's earlier games are finished rows of this arena; a player has one arena game at a time, so none is in flight.
    too_short = short_game_voided(result, plies, termination, no_show,
                                  pair_had_short_game=await _pair_had_short_game(db, game))
    void = early_draw or too_short
    game.result = result
    game.plies = plies
    for color in berserked:
        setattr(game, f"{color}_berserk", True)
    sides = ((game.white_id, white_score, "white"), (game.black_id, 1.0 - white_score, "black"))
    arena = await db.get(Arena, game.arena_id)
    swiss = arena is not None and arena.format in ROUND_FORMATS
    for user_id, score, color in sides:
        player = players.get(user_id)
        if player is None:
            continue
        # The early-draw and short-game rules are for arenas (in Swiss a round is a round, its result counts as usual).
        voided = void and not swiss
        earned = 0 if voided else points(score, 0 if swiss else player.streak)
        if score == 1.0 and berserk_bonus and not voided and not swiss and getattr(game, f"{color}_berserk"):
            earned += BERSERK_BONUS
        setattr(game, f"{color}_points", earned)
        player.score += earned
        player.games += 1
        # No-shows in a row (task 47.4b): the side that never moved adds one, any game played resets it.
        player.missed_in_row = player.missed_in_row + 1 if color == no_show else 0
        if score == 1.0 and not voided:
            player.wins += 1
            player.streak += 1
        else:
            player.streak = 0
    # A custom tournament withdraws a player after NO_SHOWS_TO_WITHDRAW no-shows in a row (task 47.4b): an absent
    # player would keep costing an opponent a real game every round. Site arenas keep their own rules. The organiser's
    # log records it in the same transaction (task 47.5e: the players see why someone left the table), without an
    # actor - the site did it, not the organiser.
    absent = [p for p in players.values()
              if p.missed_in_row >= event_rules.NO_SHOWS_TO_WITHDRAW and p.withdrawn_at is None]
    root = (arena.parent_id or arena.id) if arena is not None else game.arena_id
    event_id = await db.scalar(select(Event.id).where(Event.arena_id == root)) if absent else None
    if event_id is not None:
        now = _now()
        for player in absent:
            player.withdrawn_at = now
            db.add(EventAction(event_id=event_id, actor_id=None, kind="withdrawn", target_id=player.user_id,
                               reason="no_show", created_at=now))
    return True


async def advance_after_game(db: AsyncSession, game_id: int) -> None:
    """
    After a game has fully finished (its state is already cleared — the players are free) — the next Swiss round. Call
    from game_state after clear_game_state: earlier a new pair will not start ("the player is already in a game").
    """
    record = (await db.execute(select(ArenaGame).where(ArenaGame.game_id == game_id))).scalar_one_or_none()
    if record is None:
        return
    arena = await db.get(Arena, record.arena_id)
    if arena is None or arena.format not in ROUND_FORMATS:
        return
    await advance_swiss(db, arena)  # re-reads the arena under a lock itself
    await db.commit()


# --- Swiss between humans -------------------------------------------------------------------------------

def pairing_records(games: list[ArenaGame], seat_of: dict[int, int], seats: list[int]) -> list[GameRecord]:
    """
    The games that feed a Swiss pairing: played ones (game_outcome.FINISHED_RESULTS) between two seats still in the
    pairing. A game closed without a result ("*", on_game_aborted) scored 0-0 in the table, and tournament_rules._score
    would read it as a win of Black (task 39.56).
    """
    return [GameRecord(seat_of[g.white_id], seat_of[g.black_id], g.result)  # type: ignore[arg-type]
            for g in games if g.result in game_outcome.FINISHED_RESULTS and g.white_id in seat_of
            and g.black_id in seat_of and seat_of[g.white_id] in seats and seat_of[g.black_id] in seats]


async def advance_running_rounds(db: AsyncSession, now: datetime | None = None) -> int:
    """
    Advances every running Swiss and conference match (celery beat, once a minute; task 39.56): a round used to move
    only when a game of it finished or someone opened the arena page, so a round held back by a restart (drain) or a
    round with no game to finish stayed frozen once everyone had left the page. Each arena is decided under its own lock
    and committed on its own (advance_swiss); an arena that fails is rolled back and logged, and the others still move
    (one broken arena must not starve the rest every minute). Returns how many arenas were looked at.
    """
    now = now or _now()
    # Ids, not rows: a rollback after a failed arena expires every loaded row of the session.
    running = list((await db.execute(select(Arena.id).where(
        Arena.format.in_(ROUND_FORMATS), Arena.finished_at.is_(None), Arena.starts_at <= now))).scalars())
    for arena_id in running:
        try:
            item = await db.get(Arena, arena_id, populate_existing=True)   # fresh after a rollback
            if item is not None:
                await advance_swiss(db, item, now)
                await db.commit()
        except SoftTimeLimitExceeded:
            raise  # a Celery task's time is up (task 39.98): not this step's failure to carry on past
        except Exception:
            await db.rollback()
            logger.exception("arena %s: the round could not be advanced, the next tick retries", arena_id)
    return len(running)


class RoundDeferred(Exception):  # noqa: N818 - a signal, not an error: the round opens later
    """A pair of the round being opened met the drain (server_draining): the round waits for the restart."""


# The refusal of a pair's start that defers the whole round instead of scoring the pair as a draw without play.
DEFERS_ROUND = drain.DRAINING_CODE


async def advance_swiss(db: AsyncSession, arena: Arena, now: datetime | None = None) -> None:
    """
    Advances a Swiss or a conference match: after the start — the first round; a round is played — the next one or the
    end. Ending the tournament or starting a custom pause is left to the caller's commit; an opened round is committed
    by _launch_round before its games go live. Fewer than two participants at the start (for a match — no boards) — the
    tournament ends without games.
    Only pairable_ids players get a game or the bye; fewer than two of them also end it (task 39.55). A player who left
    (withdraw - any Swiss since 13.12.2026) gets neither, nor, in a custom tournament with check-in, one who never
    confirmed presence.

    Atomicity: when a round ends simultaneously on many boards, all who finished games and
    open pages try to advance it. The decision is taken under a lock on the arena row (SELECT ... FOR UPDATE), and the whole
    round - its number, the bye, every game and arena row - is committed at once before any game goes live (task 42.2,
    _launch_round): the first opens the round, the others wait and see the new current_round with unfinished games.
    A cheap check without a lock cuts off the usual case "the round is still going".

    Deferral (owner's review of 11.12.2026): the opening (_open_round) runs under a savepoint; a pair refused with
    server_draining raises RoundDeferred and the whole opening is undone - the round waits for the restart instead of
    the remaining pairs being scored as draws without play.
    """
    now = now or _now()
    if arena.format not in ROUND_FORMATS or arena.finished_at is not None or now < as_utc(arena.starts_at):
        return
    if await _round_in_progress(db, arena):
        return
    if arena.next_round_at is not None and now < as_utc(arena.next_round_at):
        return  # a custom Swiss's pause (task 47.4b): no lock while it runs; cleared only under the lock below
    from src.services import drain
    if await drain.is_draining():
        return  # the round waits until the restart is over (task 35.10); the beat task advance_running_rounds resumes it
    locked = (await db.execute(select(Arena).where(Arena.id == arena.id).with_for_update()
                               .execution_options(populate_existing=True))).scalar_one()
    if locked.finished_at is not None or await _round_in_progress(db, locked):
        return
    # The round is opened under a savepoint (owner's review of 11.12.2026): a drain that starts while it is paired
    # (server_draining from a pair's start) undoes the whole opening - number, byes, games - instead of scoring the
    # remaining pairs as draws without play; the beat task advance_running_rounds opens it after the restart.
    try:
        async with db.begin_nested():
            prepared = await _open_round(db, arena, now)
    except RoundDeferred:
        await db.refresh(arena)
        logger.info("Arena %s: round %s deferred, the server is draining", arena.id, arena.current_round + 1)
        return
    if prepared is not None:
        await _launch_round(db, arena, prepared)


async def _open_round(db: AsyncSession, arena: Arena, now: datetime) -> list[JsonObject | None] | None:
    """
    Opens the next round of a Swiss or a conference match under the arena lock (advance_swiss holds it): the pairing,
    byes and every game prepared in the round's transaction. Returns the prepared games for _launch_round, or None when
    no round opens (the tournament ends, a custom pause starts). RoundDeferred - the server began draining meanwhile.
    """
    from src.services import tournament_rules as rules

    # In the order of rounds: the pairing replays them (a player's colours in a row, the last float).
    games = list((await db.execute(select(ArenaGame).where(ArenaGame.arena_id == arena.id)
                                   .order_by(ArenaGame.round, ArenaGame.id)
                                   .execution_options(populate_existing=True))).scalars())
    players = list((await db.execute(
        select(ArenaPlayer).where(ArenaPlayer.arena_id == arena.id)
        .order_by(ArenaPlayer.rating.desc(), ArenaPlayer.joined_at, ArenaPlayer.id)
        .execution_options(populate_existing=True)
    )).scalars())
    if arena.format == "match":
        return await _advance_match(db, arena, players, now)
    # Seats stay by the whole field (the order of the table); only those pairable_ids allows get a game or the bye -
    # and of a custom tournament (task 47.4) not one who left it, nor, with check-in, one who never confirmed presence
    # (a late entrant or a returning player is marked present when entering, events.join). If fewer than two
    # confirmed before round one, presence is unknown rather than absent: everyone who entered is paired (and marked
    # present) instead of the tournament ending with no game.
    event = await db.scalar(select(Event).where(Event.arena_id == arena.id))
    # A custom Swiss's pause between rounds (task 47.4b): a played round first sets the moment, the round opens after it.
    if event is not None and event.round_gap_s and 0 < arena.current_round < arena.rounds:
        if arena.next_round_at is None:
            arena.next_round_at = now + timedelta(seconds=event.round_gap_s)
            return None
        if now < as_utc(arena.next_round_at):
            return None
        arena.next_round_at = None
    standing = await pairable_ids(db, [p.user_id for p in players])
    pairable = [p for p in players if p.user_id in standing and p.withdrawn_at is None]
    if event is not None and event.checkin_minutes:
        present = [p for p in pairable if p.checked_in_at is not None]
        if arena.current_round == 0 and len(present) < 2:
            for p in pairable:
                p.checked_in_at = now
            present = pairable
        pairable = present
    if arena.current_round >= arena.rounds or len(pairable) < 2:
        arena.finished_at = now
        return None
    arena.current_round += 1
    seat_of = {p.user_id: i + 1 for i, p in enumerate(players)}
    user_of = {seat: uid for uid, seat in seat_of.items()}
    # A round a player asked to sit out (task 47.4b): half a point, no game, and not the odd field's bye either. If the
    # rest is a single player, they get the odd bye (a full point) - as when one of two opponents is absent. A bye of
    # either kind is not a game, so it neither adds to nor resets the no-shows in a row (missed_in_row counts games).
    for sitting in [p for p in pairable if p.skip_round == arena.current_round]:
        sitting.score += points(0.5, 0)
        sitting.games += 1
        sitting.requested_byes += 1
        sitting.skip_round = None
        pairable.remove(sitting)
    if len(pairable) % 2:
        # The bye goes to the lowest by points among those who have not had one yet (with equal points — the lower by seeding);
        # if everyone has had it — the last by seeding.
        bye = min((p for p in pairable if p.byes == 0), key=lambda p: (p.score, -seat_of[p.user_id]), default=pairable[-1])
        bye.byes += 1
        bye.score += points(1.0, 0)
        bye.games += 1
        pairable.remove(bye)
    seats = [seat_of[p.user_id] for p in pairable]
    # Only played games between pairable players feed the pairing (as with the bye before): a win over a player flagged
    # since weighs nothing in the order of pairs - the pairs stay valid; the table keeps its own points (arena_results).
    records = pairing_records(games, seat_of, seats)
    # The real points of the table (a Swiss win is 2 arena points): a bye and a game against a player no longer pairable
    # count, though neither is a record of the replay (task 47.3).
    table_points = {seat_of[p.user_id]: p.score / points(1.0, 0) for p in pairable}
    # A custom Swiss keeps apart its organiser's forbidden pairs and players with a block between them (task 47.3c;
    # owner decision of 10.12.2026, section 15.4) while any other complete pairing exists; a site Swiss is unchanged.
    avoid = await _pairs_to_avoid(db, event, players, seat_of) if event is not None else set()
    # The matching is CPU work (about 3 s for a full division of 256, task 47.3). In a thread the event loop keeps
    # serving - moves and clocks go on - though slower for those seconds, as the pure-Python matching shares the GIL;
    # the arena row stays locked, so nobody else opens this round.
    pairs = await asyncio.to_thread(rules.swiss_pairings, seats, records, table_points, avoid)
    open_players = await account_state.lock_open_accounts(db, [user_of[seat] for pair in pairs for seat in pair])
    return [await _start_swiss_game(db, arena, user_of[white_seat], user_of[black_seat], open_players)
            for white_seat, black_seat in pairs]


async def _pairs_to_avoid(db: AsyncSession, event: Event, players: list[ArenaPlayer],
                          seat_of: dict[int, int]) -> set[frozenset[int]]:
    """The seats a custom Swiss's round keeps apart: the organiser's forbidden pairs and the blocks inside the field."""
    user_of_entry = {p.id: p.user_id for p in players}
    forbidden = (await db.execute(select(EventForbiddenPair.first_entry, EventForbiddenPair.second_entry)
                                  .where(EventForbiddenPair.event_id == event.id))).tuples().all()
    pairs = [(user_of_entry[a], user_of_entry[b]) for a, b in forbidden if a in user_of_entry and b in user_of_entry]
    pairs += await contact_rules.blocked_pairs(db, seat_of)
    return event_rules.seats_to_avoid(pairs, seat_of)


async def _advance_match(db: AsyncSession, arena: Arena, players: list[ArenaPlayer], now: datetime,
                         ) -> list[JsonObject | None] | None:
    """
    Next round of a conference match (the arena is already under a lock). Before the first round — the lineups: boards by
    rating at
    entry (match_rules.lineup, written to arena_players.board); no boards — the match ends without games. Board
    colours are match_rules.board_colors. A board with a player pairable_ids leaves out gets no game (task 39.55).
    Returns the round's prepared games for _launch_round (advance_swiss launches them after the savepoint), or None when
    the match ends.
    """
    if arena.current_round == 0:
        order = [p.user_id for p in sorted(players, key=lambda p: (as_utc(p.joined_at) if p.joined_at else now, p.id))]
        boards = match_rules.lineup(players, arena.conference or "", arena.opponent_conference or "", order)
        for number, (home, guest) in enumerate(boards, 1):
            home.board = guest.board = number  # type: ignore[attr-defined]
    seated = sorted((p for p in players if p.board), key=lambda p: (p.board, p.conference != arena.conference))
    standing = await pairable_ids(db, [p.user_id for p in seated])
    # A board with a flagged or closed player gets no game (task 39.55). The flag outlives the match, so when no board
    # is left to play the match ends now: an empty round has no game whose end would advance it.
    playable = [(home, guest) for home, guest in zip(seated[::2], seated[1::2], strict=True)
                if home.user_id in standing and guest.user_id in standing]
    if arena.current_round >= arena.rounds or not playable:
        arena.finished_at = now
        return None
    arena.current_round += 1
    prepared: list[JsonObject | None] = []
    open_players = await account_state.lock_open_accounts(db, [p.user_id for pair in playable for p in pair])
    for home, guest in playable:
        home_white = match_rules.board_colors(home.board or 0, arena.current_round)
        white, black = (home, guest) if home_white else (guest, home)
        prepared.append(await _start_swiss_game(db, arena, white.user_id, black.user_id, open_players))
    return prepared


async def match_view(db: AsyncSession, arena: Arena) -> JsonObject:
    """
    Conference match for the page: host, guest, side score (win 1, draw 1/2) and boards - pairs of the lineups with the
    points of each; before the start the boards are a preliminary lineup by the same rules (there is no
    arena_players.board record yet). The side scores and player counts follow the conference page's rule
    (conferences._counted, player_kinds.standing_players): a player marked for unfair play or a closed account adds
    neither points nor a head (cold audit 23.12.2026, task 39.143 - the two pages showed different scores). The boards
    still show everyone who was paired: they are the record of who played whom, so a flagged player's seat may show more
    points than their side's total counts.
    """
    rows = (await db.execute(select(ArenaPlayer, User.username, and_(*player_kinds.standing_players()))
                             .join(User, User.id == ArenaPlayer.user_id)
                             .where(ArenaPlayer.arena_id == arena.id).order_by(ArenaPlayer.joined_at, ArenaPlayer.id))).all()
    name = {p.user_id: username for p, username, _ in rows}
    players = [p for p, _, _ in rows]
    counted = [p for p, _, standing in rows if standing]
    home_key, guest_key = arena.conference or "", arena.opponent_conference or ""
    if any(p.board for p in players):
        by_board: dict[int, dict[str, ArenaPlayer]] = {}
        for p in players:
            if p.board:
                by_board.setdefault(p.board, {})["home" if p.conference == home_key else "guest"] = p
        pairs = [(by_board[n]["home"], by_board[n]["guest"]) for n in sorted(by_board)]
    else:
        pairs = match_rules.lineup(players, home_key, guest_key, [p.user_id for p in players])  # type: ignore[assignment]

    def seat(p: ArenaPlayer) -> JsonObject:
        return {"username": name[p.user_id], "rating": p.rating, "score": match_rules.side_score(p.score)}

    def total(conference: str) -> float:
        return match_rules.side_score(sum(p.score for p in counted if p.conference == conference))

    return {"home": home_key, "guest": guest_key, "home_score": total(home_key), "guest_score": total(guest_key),
            "home_players": sum(p.conference == home_key for p in counted),
            "guest_players": sum(p.conference == guest_key for p in counted),
            "entry_open": match_rules.entry_open(as_utc(arena.starts_at), _now()),
            "boards": [{"board": n, "home": seat(h), "guest": seat(g)} for n, (h, g) in enumerate(pairs, 1)]}


async def _round_in_progress(db: AsyncSession, arena: Arena) -> bool:
    """The current Swiss round has an unfinished game (read from the database, not from session objects)."""
    return bool(await db.scalar(select(func.count()).select_from(ArenaGame).where(
        ArenaGame.arena_id == arena.id, ArenaGame.round == arena.current_round, ArenaGame.result.is_(None))))


async def _launch_round(db: AsyncSession, arena: Arena, prepared: list[JsonObject | None]) -> None:
    """
    The round is decided (task 42.2): its number, the bye, every game and arena row and every draw without play are
    committed at once - only now is the arena lock released, and a parallel advance sees the round in progress. Then the
    games go live (Redis state, match_found), which is network work outside the transaction.
    """
    from src.services.connection_manager import manager
    from src.services.matchmaker import matchmaker

    await db.commit()
    for created in prepared:
        if created is None:
            continue
        try:
            await matchmaker.launch_prepared_game(created, manager, _game_marker(arena))
        except SoftTimeLimitExceeded:
            raise  # a Celery task's time is up (task 39.98): not this step's failure to carry on past
        except Exception:
            # The game is recorded and its players hold live slots; the reconciliation of unfinished games settles a game
            # that never got its Redis state.
            logger.exception("Arena %s: game %s of round %s could not go live", arena.id, created["game_id"],
                             arena.current_round)


async def _start_swiss_game(db: AsyncSession, arena: Arena, white: int, black: int,
                            open_players: Collection[int]) -> JsonObject | None:
    """
    A round game, prepared in the round's transaction (matchmaker.prepare_round_game: the game and its arena row in one
    savepoint, nothing committed, nobody told - _launch_round does that); None - it could not start, and the pair is scored
    without play so the round goes on (_score_unplayed). open_players - the round's players its caller locked and read open
    (account_state.lock_open_accounts, task 39.218): a player who closed the account meanwhile gets no game. The drain
    (DEFERS_ROUND) is not a player's fault: it raises RoundDeferred and the whole round waits (advance_swiss).
    """
    from src.services.matchmaker import MatchmakingError, matchmaker

    def arena_row(session: AsyncSession, game_id: int) -> None:
        session.add(ArenaGame(arena_id=arena.id, game_id=game_id, white_id=white, black_id=black,
                              round=arena.current_round))

    try:
        return await matchmaker.prepare_round_game(db, white, black, arena.base_time_ms, arena.increment_ms, arena_row,
                                                   open_players)
    except MatchmakingError as exc:
        if exc.code == DEFERS_ROUND:
            raise RoundDeferred from exc
        # A player whose closing committed before the round's lock (outside open_players) forfeits like a busy one: 0
        # for them, a full point for the opponent (task 39.218).
        closed = {white, black} - set(open_players)
        await _score_unplayed(db, arena, white, black, await matchmaker.busy_ids(db, white, black) | closed)
        return None


async def _score_unplayed(db: AsyncSession, arena: Arena, white: int, black: int, busy: set[int]) -> None:
    """
    A round pair that could not start, scored without play (owner decision 15.12.2026, review finding P2-13). A player
    another live game holds (a casual game kept open over the round boundary) forfeits: 0 for them, a full point for the
    free opponent - the same as the odd field's bye, so keeping a game open no longer earns half a point for both; the
    forfeit is recorded as a win (1-0 or 0-1), so it counts as a met pair for the pairing and as a result for the
    tie-breaks and performance, as the old draw without play did. Both busy - 0 for both, recorded as "*" (closed
    without a result): no tie-break, pairing or performance sees a game that was not played, and the round does not wait
    for it. A player who closed the account while the round opened counts as busy (task 39.218). Neither busy (any other
    refusal) - the old draw without play. The game row is ABORTED and
    unrated; its arena row carries the result and the points.
    """
    from src.models.game import Game, GameStatus

    game = Game(white_player_id=white, black_player_id=black, status=GameStatus.ABORTED, is_rated=False)
    db.add(game)
    await db.flush()
    record = ArenaGame(arena_id=arena.id, game_id=game.id, white_id=white, black_id=black, round=arena.current_round)
    db.add(record)
    await db.flush()
    if len(busy) == 1:
        record.result = GameResult.BLACK_WINS if white in busy else GameResult.WHITE_WINS
        earned = {uid: 0 if uid in busy else points(1.0, 0) for uid in (white, black)}
    elif busy:
        record.result = "*"
        earned = dict.fromkeys((white, black), 0)
    else:
        record.result = GameResult.DRAW
        earned = dict.fromkeys((white, black), points(0.5, 0))
    record.white_points, record.black_points = earned[white], earned[black]
    for user_id in (white, black):
        player = await _player(db, arena.id, user_id)
        if player is not None:
            player.games += 1
            player.score += earned[user_id]
            if len(busy) == 1 and user_id not in busy:
                player.wins += 1          # the forfeit is recorded as a win: the wins column agrees (task 39.211)


def performance(results: list[tuple[int, float]]) -> int | None:
    """Performance: average opponent rating +- 400 x (wins - losses) / games; no games — None."""
    if not results:
        return None
    total = sum(rating for rating, _ in results)
    balance = sum(1 if score == 1.0 else -1 if score == 0.0 else 0 for _, score in results)
    return round((total + 400 * balance) / len(results))


async def _played_games(db: AsyncSession, arena_id: int) -> list[arena_results.PlayedGame]:
    """
    The arena's finished games in the order they were paired (for the score lines, performance and the summary, task
    33.7): one query of the needed columns, not ORM objects - the arena page polls it every few seconds (task 39.13).
    """
    rows = (await db.execute(select(
        ArenaGame.white_id, ArenaGame.black_id, ArenaGame.result, ArenaGame.white_points, ArenaGame.black_points,
        ArenaGame.white_berserk, ArenaGame.black_berserk, ArenaGame.plies,
    ).where(ArenaGame.arena_id == arena_id, ArenaGame.result.in_(game_outcome.FINISHED_RESULTS))
        .order_by(ArenaGame.id))).all()
    return [arena_results.PlayedGame(white, black, result or "", wp, bp, bool(wb), bool(bb), plies)
            for white, black, result, wp, bp, wb, bb, plies in rows]


async def bot_ids(db: AsyncSession, user_ids: list[int]) -> set[int]:
    """Which of these participants are bots (house bots, task 41.36): marked in the table, left out of places and prizes."""
    if not user_ids:
        return set()
    return set((await db.execute(select(User.id).where(User.id.in_(user_ids), User.is_bot.is_(True)))).scalars().all())


async def provisional_ids(db: AsyncSession, arena_id: int, user_ids: list[int]) -> set[int]:
    """
    Which of these participants still have a provisional rating in the arena's category (task 46.6): the table shows "?"
    after their rating. The rule is rating.provisional_after on users.<category>_games_played, read now in one query (the
    row's rating is the one of joining, the mark says whether the player's rating is settled yet). A house bot has no
    rated games to count and is never marked. A guest's table is cached for GUEST_TABLE_TTL_S, the mark with it.
    """
    arena = await db.get(Arena, arena_id)
    if arena is None or not user_ids:
        return set()
    played = getattr(User, f"{classify_time_control(arena.base_time_ms, arena.increment_ms)}_games_played")
    rows = (await db.execute(select(User.id, played).where(User.id.in_(user_ids), User.is_bot.is_(False)))).all()
    return {user_id for user_id, games in rows if provisional_after(games)}


def human_places(ranked_ids: list[int], bots: set[int]) -> dict[int, int | None]:
    """
    Places in ranked order counted among people only (task 39.48): 1, 2, ... skipping the house bots, which get None.
    The awards walk the same ranked order (arena_awards._award) but skip people without a game too; since the ranking
    puts every player with points first, the cups and the table agree - they can differ only when fewer than three
    people scored and someone who joined without playing ranks above a player who lost every game.
    """
    places: dict[int, int | None] = {}
    people = 0
    for user_id in ranked_ids:
        if user_id in bots:
            places[user_id] = None
        else:
            people += 1
            places[user_id] = people
    return places


# A guest's view of an arena page (task 43.12): the page is open without sign-in, so many guests polling it must not each
# rebuild the table in Python - a guest reads a table at most GUEST_TABLE_TTL_S old, built once per process. A signed-in
# player always gets the fresh table (their own request limit bounds them). Advancing a round needs no such guard: its
# cheap check runs first and the locked work is done once per round (advance_swiss).
GUEST_TABLE_TTL_S = 2.0
_guest_tables: dict[tuple[int, bool], tuple[float, tuple[list[JsonObject], JsonObject | None]]] = {}


async def guest_results(db: AsyncSession, arena_id: int, *, with_summary: bool,
                        clock: Callable[[], float] = time.monotonic) -> tuple[list[JsonObject], JsonObject | None]:
    """
    results() for a guest: the table built at most GUEST_TABLE_TTL_S ago in this process, or a fresh one. Guests only:
    kid_mode.mask_hidden_players masks the cached rows in place, the same for every guest (and harmless twice).
    """
    key, now = (arena_id, with_summary), clock()
    cached = _guest_tables.get(key)
    if cached is not None and now - cached[0] < GUEST_TABLE_TTL_S:
        return cached[1]
    fresh = await results(db, arena_id, with_summary=with_summary)
    for stale in [k for k, (at, _) in _guest_tables.items() if now - at >= GUEST_TABLE_TTL_S]:
        del _guest_tables[stale]
    _guest_tables[key] = (now, fresh)
    return fresh


async def results(db: AsyncSession, arena_id: int, *, with_summary: bool) -> tuple[list[JsonObject], JsonObject | None]:
    """
    The arena page's results from one read of the games (task 39.13): the table in ranked order - place counts people
    only (task 39.48, owner decision 15.12.2026): a house bot keeps its row and order but has no place (None), so the
    table, the podium and "place X of N" give one number, the one the awards use (arena_awards) - each row with its
    score line and berserk count (task 33.7, src/services/arena_results.py) - and, only when
    asked (a finished arena), the tournament's numbers: players, average rating, games, moves, wins, draws, berserks.
    """
    games = await _played_games(db, arena_id)
    rows, values = await ranked_with_tiebreaks(db, arena_id, games)
    sheets, berserk_counts = arena_results.score_sheets(games), arena_results.berserks(games)
    fire_marks = arena_results.fire_sheets(games)
    # A Swiss bye (task 39.19) has no game row: its points are listed apart, so the score line adds up to the score and
    # the client can tell the games actually played (games counts the bye too). Both kinds count: the odd field's bye (a
    # full point) and a round the player asked to sit out (half a point, task 47.4b). The participant row keeps only the
    # counts, not the rounds, so the byes follow the games instead of standing in their round's place (task 51.6).
    full_bye, requested_bye = points(1.0, 0), points(0.5, 0)
    bots = await bot_ids(db, [p.user_id for p, _, _ in rows])
    provisional = await provisional_ids(db, arena_id, [p.user_id for p, _, _ in rows])
    places = human_places([p.user_id for p, _, _ in rows], bots)
    table = [{"place": places[p.user_id], "username": name, "bot": p.user_id in bots, "score": p.score, "games": p.games,
              "wins": p.wins,
              "fire": p.streak >= FIRE_AFTER, "rating": p.rating, "provisional": p.user_id in provisional,
              "performance": perf, "conference": p.conference,
              "sheet": sheets.get(p.user_id, []), "fire_sheet": fire_marks.get(p.user_id, []),
              "bye_points": [full_bye] * (p.byes or 0) + [requested_bye] * (p.requested_byes or 0),
              "berserks": berserk_counts.get(p.user_id, 0),
              # A custom Swiss's tie-breaks (task 47.3), in its organiser's order; an arena has none.
              **({"tiebreaks": values[p.user_id]} if values else {})}
             for p, name, perf in rows]
    numbers = arena_results.summary(games, [p.rating for p, _, _ in rows]) if with_summary else None
    return table, numbers


async def ranked(db: AsyncSession, arena_id: int,
                 games: list[arena_results.PlayedGame] | None = None) -> list[tuple[ArenaPlayer, str, int | None]]:
    """Participants by place: (participant, name, performance) - ranked_with_tiebreaks without the tie-break values."""
    rows, _ = await ranked_with_tiebreaks(db, arena_id, games)
    return rows


# After points (and a custom Swiss's own tie-breaks) every arena orders equal points by these, in order - the tail of
# the sort key in ranked_with_tiebreaks; tiebreak_codes sends them so the page can name the rule (task 46.6).
ARENA_TIEBREAKS = ("performance", "fewer_games", "joined_first")


async def tiebreak_codes(db: AsyncSession, arena_id: int) -> list[str]:
    """How equal points are decided in this arena's table, in order: a custom Swiss's own tie-breaks, then ARENA_TIEBREAKS."""
    return [*await _tiebreak_order(db, arena_id), *ARENA_TIEBREAKS]


async def _tiebreak_order(db: AsyncSession, arena_id: int) -> tuple[str, ...]:
    """The tie-breaks of a custom Swiss run in this arena, in its organiser's order; none for any other arena."""
    found = (await db.execute(select(Event.tiebreaks, Arena.format).join(Arena, Arena.id == Event.arena_id)
                              .where(Event.arena_id == arena_id))).first()
    return tiebreaks.stored_order(found[0], found[1]) if found else ()


async def ranked_with_tiebreaks(
        db: AsyncSession, arena_id: int, games: list[arena_results.PlayedGame] | None = None,
) -> tuple[list[tuple[ArenaPlayer, str, int | None]], dict[int, dict[str, float]]]:
    """
    Participants by place: (participant, name, performance), and the tie-break values of a custom Swiss by player (empty
    for any other arena). Order: points; on a tie a custom Swiss takes its organiser's tie-breaks first (task 47.3,
    src/services/tiebreaks.py: opponents' points count everyone who played, byes as the player's own points); then, as
    every arena - performance in the arena, then fewer games (the same points faster), then the earlier joiner. Games
    closed without points ("*") and decisive games scored 0 for both (a short game, PlayedGame.voided) do not count towards
    performance. `games` - the finished games when the caller has
    already read them (results), else they are read here. A player a moderator marked for unfair play (users.is_cheater,
    task 41.5) or a closed account (task 46.1) is left out of the places - the one rule player_kinds.standing_players:
    the table, the podium and the awards are computed without them; their games still count for the others' performance.
    Used by the results table and by awards (src/services/arena_awards.py).
    """
    everyone = (await db.execute(
        select(ArenaPlayer, User.username, and_(*player_kinds.standing_players()))
        .join(User, User.id == ArenaPlayer.user_id).where(ArenaPlayer.arena_id == arena_id)
    )).all()
    rows = [(p, name) for p, name, standing in everyone if standing]
    rating_of = {p.user_id: p.rating for p, _, _ in everyone}
    results: dict[int, list[tuple[int, float]]] = {p.user_id: [] for p, _ in rows}
    games = games if games is not None else await _played_games(db, arena_id)
    for g in games:
        if g.voided:
            continue
        white_score = game_outcome.white_score(g.result or "")
        if g.white_id in results:
            results[g.white_id].append((rating_of.get(g.black_id, 1500), white_score))
        if g.black_id in results:
            results[g.black_id].append((rating_of.get(g.white_id, 1500), 1.0 - white_score))
    perf = {uid: performance(items) for uid, items in results.items()}
    order = await _tiebreak_order(db, arena_id)
    values: dict[int, dict[str, float]] = {}
    if order:
        # Game points from arena points: a Swiss has no "fire", so a win is always BASE_POINTS[1.0].
        win = arena_results.BASE_POINTS[1.0]
        tied = tiebreaks.Field(
            points={p.user_id: p.score / win for p, _, _ in everyone},
            games=[tiebreaks.Game(g.white_id, g.black_id, game_outcome.white_score(g.result)) for g in games],
            byes={p.user_id: (p.byes or 0) + (p.requested_byes or 0) for p, _, _ in everyone},
            standing={p.user_id for p, _ in rows})
        values = tiebreaks.compute(tied, order)

    def key(row: tuple[ArenaPlayer, str]) -> tuple[float | int | datetime, ...]:
        p = row[0]
        joined = as_utc(p.joined_at) if p.joined_at else _now()
        ahead = tiebreaks.ranking_key(p.score, values[p.user_id], order)[1:] if order else ()
        return (-p.score, *ahead, -(perf[p.user_id] or 0), p.games, joined)

    return [(p, name, perf[p.user_id]) for p, name in sorted(rows, key=key)], {
        p.user_id: values[p.user_id] for p, _ in rows} if values else {}


def view(arena: Arena, now: datetime | None = None, open_games: int = 0) -> JsonObject:
    """
    Arena card for the client: time control, start and end, status, last start, whether berserk is available,
    conference, whether it is an evening arena, and division.
    """
    out = {"id": arena.id, "schedule_key": arena.schedule_key, "format": arena.format, "rounds": arena.rounds,
           "current_round": arena.current_round, "base_time_ms": arena.base_time_ms,
           "increment_ms": arena.increment_ms, "starts_at": as_utc(arena.starts_at).isoformat(),
           "ends_at": as_utc(arena.ends_at).isoformat(), "status": status(arena, now, open_games),
           "open_games": open_games}
    if arena.format == "arena":
        out["last_start_at"] = last_start(arena).isoformat()
    out["berserk"] = berserk_allowed(arena)
    out["conference"] = arena.conference
    out["opponent_conference"] = arena.opponent_conference
    out["evening"] = arena_schedule.is_evening(arena.schedule_key)
    out["division"] = arena.division or 1
    out["parent_id"] = arena.parent_id
    return out


async def running_entry(db: AsyncSession, user_id: int, now: datetime | None = None) -> Arena | None:
    """
    The arena whose pairing still runs and that the player has joined and not left (task 48.24, step 3), or None. A game
    the player starts elsewhere pauses it for them: the arena pairs only who presses "Play" there, a busy player is
    skipped, and a round of a Swiss or a conference match goes on without them. The client warns before such a game.
    Several such arenas (a site arena and a custom tournament at once) - the one that started last.
    """
    now = now or _now()
    rows = (await db.execute(
        select(Arena).join(ArenaPlayer, ArenaPlayer.arena_id == Arena.id)
        .where(ArenaPlayer.user_id == user_id, ArenaPlayer.withdrawn_at.is_(None), Arena.starts_at <= now,
               Arena.finished_at.is_(None), or_(Arena.format.in_(ROUND_FORMATS), Arena.ends_at > now))
        .order_by(Arena.starts_at.desc(), Arena.id.desc())
    )).scalars().all()
    return next((arena for arena in rows if status(arena, now) == "running"), None)


async def current_game(db: AsyncSession, arena_id: int, user_id: int) -> int | None:
    """The player's game in progress in this arena (to move to the board from waiting)."""
    row = await db.scalar(
        select(ArenaGame.game_id).where(
            ArenaGame.arena_id == arena_id, ArenaGame.result.is_(None),
            (ArenaGame.white_id == user_id) | (ArenaGame.black_id == user_id),
        ).order_by(ArenaGame.id.desc()).limit(1)
    )
    return row


def versus_score(games: Iterable[tuple[int, int, str | None]], me: int, them: int) -> tuple[float, float]:
    """
    The score of two players against each other in one arena, in game points: a win 1, a draw a half (the arena points,
    with their "fire", are the table's). A game without a result - running, or voided as "*" - counts for nobody, and
    a game of other players is skipped. games: (white id, black id, result).
    """
    mine = theirs = 0.0
    for white, black, result in games:
        if result is None or result == GameResult.UNFINISHED or {white, black} != {me, them}:
            continue
        white_part = game_outcome.white_score(result)
        my_part = white_part if white == me else 1 - white_part
        mine += my_part
        theirs += 1 - my_part
    return mine, theirs


async def versus(db: AsyncSession, arena_id: int, user_id: int) -> JsonObject | None:
    """
    The player against the opponent of their latest game in this arena (owner request 19.12.2026: shown beside the board
    during and after an arena game, as the reference sites do): the opponent's name and the score of their games here
    (versus_score); None - no game yet. The name is under "username", so the kid mode mask of the page covers it.
    """
    rows = (await db.execute(select(ArenaGame.white_id, ArenaGame.black_id, ArenaGame.result).where(
        ArenaGame.arena_id == arena_id, or_(ArenaGame.white_id == user_id, ArenaGame.black_id == user_id),
    ).order_by(ArenaGame.id))).tuples().all()
    if not rows:
        return None
    white, black, _ = rows[-1]
    opponent = black if white == user_id else white
    mine, theirs = versus_score(rows, user_id, opponent)
    return {"username": await db.scalar(select(User.username).where(User.id == opponent)), "mine": mine, "theirs": theirs}


async def counts(db: AsyncSession, arena_ids: list[int]) -> tuple[dict[int, int], dict[int, int]]:
    """Number of participants and games in progress per arena — with two queries for the whole list."""
    if not arena_ids:
        return {}, {}
    players = dict((await db.execute(select(ArenaPlayer.arena_id, func.count()).where(
        ArenaPlayer.arena_id.in_(arena_ids)).group_by(ArenaPlayer.arena_id))).tuples().all())
    unfinished = dict((await db.execute(select(ArenaGame.arena_id, func.count()).where(
        ArenaGame.arena_id.in_(arena_ids), ArenaGame.result.is_(None)).group_by(ArenaGame.arena_id))).tuples().all())
    return players, unfinished


# --- Arena start reminders (33.4) ---------------------------------------------------------------------

async def has_reminder(db: AsyncSession, arena_id: int, user_id: int) -> bool:
    return await db.scalar(select(ArenaReminder.id).where(
        ArenaReminder.arena_id == arena_id, ArenaReminder.user_id == user_id)) is not None


async def set_reminder(db: AsyncSession, arena: Arena, user_id: int, on: bool) -> bool:
    """
    'Remind me' / 'do not remind'. Can be enabled only before the arena starts, and not for one already over before
    its start - a cancelled custom tournament (arena_finished, task 39.233). Returns whether the reminder is on.
    Written without "check, then write" (task 42.8): an INSERT that keeps an existing row, so a double click gives one
    reminder instead of a unique-key error; turning it off deletes whatever is there.
    """
    if on and arena.finished_at is not None:
        raise DomainError("arena_finished")
    if on and status(arena) != "scheduled":
        raise DomainError("arena_reminder_too_late")
    if on:
        await db.execute(dialect_insert(db, ArenaReminder).values(arena_id=arena.id, user_id=user_id)
                         .on_conflict_do_nothing(index_elements=["arena_id", "user_id"]))
    else:
        await db.execute(delete(ArenaReminder).where(
            ArenaReminder.arena_id == arena.id, ArenaReminder.user_id == user_id))
    await db.commit()
    return on


async def send_reminders(db: AsyncSession, now: datetime | None = None) -> int:
    """
    Notifications to those who asked for a reminder: the arena starts within REMIND_BEFORE (or is already running — if
    the scheduled task was late), has not ended yet and is not finished - a cancelled custom tournament is finished
    before its start (task 39.233). Each one — once (marker arena_reminders.sent_at). Returns
    the number sent. The reminders are claimed under a row lock (SKIP LOCKED: a second run takes others), marked and
    stored as notifications in one commit, and only then delivered live (task 42.8): delivering before the commit meant
    a failed commit rolled sent_at back after the messages had gone, and the next run sent them again.
    """
    from src.services import notifications

    now = now or _now()
    rows = (await db.execute(
        select(ArenaReminder, Arena).join(Arena, Arena.id == ArenaReminder.arena_id)
        .where(ArenaReminder.sent_at.is_(None), Arena.starts_at <= now + REMIND_BEFORE, Arena.ends_at > now,
               Arena.finished_at.is_(None))
        .order_by(ArenaReminder.id)
        .with_for_update(of=ArenaReminder, skip_locked=True)
    )).all()
    outgoing: list[tuple[int, JsonObject]] = []
    for reminder, arena in rows:
        reminder.sent_at = now
        # commit=False: one commit for every claimed row - a commit per notification would release the other rows'
        # locks while their sent_at is still empty, and a second run would send them too (review of 42.8).
        outgoing.append((reminder.user_id, await notifications.record(db, reminder.user_id, "arena_reminder", {
            "arena_id": arena.id, "base_time_ms": arena.base_time_ms, "increment_ms": arena.increment_ms,
            "starts_at": as_utc(arena.starts_at).isoformat(),
        }, commit=False)))
    await db.commit()
    for user_id, notification in outgoing:
        await notifications.deliver(user_id, notification)
    return len(outgoing)
