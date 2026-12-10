"""
Rules of organising a custom tournament (task 47.1; owner decisions of 10.12.2026, docs/owner-decisions/README.md,
section 15.4) - pure functions without a database, so plain tests check them; src/services/events.py applies them.

Who may organise: any registered player (the fair-play flag aside, CLAUDE.md rule 7). The owner chose limits that
depend on how many games the organiser has played: they hold back spam - hundreds of entries and notifications from a
fresh account - never the ability itself ("forbid as little as possible"). A level gives how many tournaments the
organiser may have ahead (not finished, not cancelled) and how many players one of them may take. Games played are the
profile's counters (games_played): the rated games of every time control plus the club-ladder games with bots.

Formats of stage 1: an arena (play while the time runs) and a Swiss (a set number of rounds); round robin and knockout
come with task 47.6. The time control itself is checked by matchmaker.validate_time_control, the one bound of every
game between people.
"""

from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Literal

from src.core.errors import DomainError

EventFormat = Literal["arena", "swiss"]

# The largest tournament of a format at the top level; the levels below cap it lower (LEVELS).
FORMAT_MAX_PLAYERS: dict[str, int] = {"arena": 500, "swiss": 256}
# The smallest tournament: two players already make a game.
MIN_PLAYERS = 2
# How long an arena may run, minutes.
ARENA_MINUTES = (20, 180)
# How many rounds a Swiss may have.
SWISS_ROUNDS = (3, 15)
# The start: no sooner than START_LEAD from now (players need a moment to see it) and within START_WITHIN.
START_LEAD = timedelta(minutes=5)
START_WITHIN = timedelta(days=90)
# The name and the description of a tournament, characters.
TITLE_LENGTH = (3, 60)
DESCRIPTION_MAX = 1000
# Who may enter (src/models/event.py, EVENT_AUDIENCES - the same tuple, checked by tests/test_events.py). Membership,
# invitation or a code - never rating or strength (CLAUDE.md, rule 7, owner decision of 10.12.2026).
AUDIENCES = ("open", "club", "team", "invited", "code")
# The coach of a club organising for the club has at least the second level whatever their own games (15.4): the club
# already vouches for its coach.
COACH_GAMES = 20
# New tournaments a day per organiser, whatever the level: a cancel-and-create loop is a spam channel too. Counted from
# the tournaments created (cancelled ones too), so a refused attempt does not use up the day.
CREATED_PER_DAY = 10


@dataclass(frozen=True)
class Level:
    """What an organiser of a level may do: tournaments ahead at once and players in one (None - the format's cap)."""
    upcoming: int
    max_players: int | None


# Levels by games played, the highest first: (games from, level). The owner's table of 10.12.2026.
LEVELS: tuple[tuple[int, Level], ...] = (
    (200, Level(upcoming=5, max_players=None)),
    (20, Level(upcoming=3, max_players=64)),
    (0, Level(upcoming=1, max_players=16)),
)


@dataclass(frozen=True)
class EventSpec:
    """A new tournament as the organiser asked for it; minutes is the arena's length, rounds the Swiss's."""
    format: EventFormat
    title: str
    description: str
    base_time_ms: int
    increment_ms: int
    starts_at: datetime
    max_players: int
    minutes: int = 0
    rounds: int = 0
    # Who may enter (task 47.2): one of AUDIENCES; audience_ref - the club or the team; invites - the invited usernames.
    audience: str = "open"
    audience_ref: int | None = None
    invites: tuple[str, ...] = ()


def level(games_played: int) -> Level:
    """The organiser's level by the number of games played."""
    for games_from, found in LEVELS:
        if games_played >= games_from:
            return found
    return LEVELS[-1][1]


def max_players(games_played: int, event_format: str) -> int:
    """The largest tournament of this format the organiser may announce."""
    cap = FORMAT_MAX_PLAYERS[event_format]
    own = level(games_played).max_players
    return cap if own is None else min(cap, own)


def check_new_event(spec: EventSpec, games_played: int, upcoming: int, now: datetime, created_today: int = 0) -> None:
    """
    Refuses a tournament the organiser may not announce, with the bound in the parameters: event_limit (as many ahead as
    the level allows), event_daily_limit (CREATED_PER_DAY), event_players_invalid, event_start_invalid (also a start
    without a time zone - it would be read as UTC and silently shift by the client's offset), event_length_invalid
    (arena), event_rounds_invalid (Swiss), event_title_invalid. upcoming and created_today are the organiser's
    tournaments ahead and created in the last day, counted under their lock - refusals do not use up the day.
    """
    allowed = level(games_played).upcoming
    if upcoming >= allowed:
        raise DomainError("event_limit", max=allowed)
    if created_today >= CREATED_PER_DAY:
        raise DomainError("event_daily_limit", max=CREATED_PER_DAY)
    top = max_players(games_played, spec.format)
    if not MIN_PLAYERS <= spec.max_players <= top:
        raise DomainError("event_players_invalid", min=MIN_PLAYERS, max=top)
    if spec.starts_at.tzinfo is None or not now + START_LEAD <= spec.starts_at <= now + START_WITHIN:
        raise DomainError("event_start_invalid", minutes=int(START_LEAD.total_seconds() // 60),
                          days=START_WITHIN.days)
    if spec.format == "arena" and not ARENA_MINUTES[0] <= spec.minutes <= ARENA_MINUTES[1]:
        raise DomainError("event_length_invalid", min=ARENA_MINUTES[0], max=ARENA_MINUTES[1])
    if spec.format == "swiss" and not SWISS_ROUNDS[0] <= spec.rounds <= SWISS_ROUNDS[1]:
        raise DomainError("event_rounds_invalid", min=SWISS_ROUNDS[0], max=SWISS_ROUNDS[1])
    if not TITLE_LENGTH[0] <= len(spec.title) <= TITLE_LENGTH[1]:
        raise DomainError("event_title_invalid", min=TITLE_LENGTH[0], max=TITLE_LENGTH[1])
    check_audience(spec, max_invites(games_played))


def max_invites(games_played: int) -> int:
    """How many players one invitation list may hold: the level's player cap (the largest format's at the top level)."""
    return level(games_played).max_players or max(FORMAT_MAX_PLAYERS.values())


def check_audience(spec: EventSpec, invites_cap: int) -> None:
    """
    event_audience_invalid - a club or team audience without its club or team; event_invites_invalid - an invitation
    list that is empty or longer than the level allows.
    """
    if spec.audience not in AUDIENCES or (spec.audience in ("club", "team") and spec.audience_ref is None):
        raise DomainError("event_audience_invalid")
    if spec.audience == "invited" and not 1 <= len(invite_names(spec.invites)) <= invites_cap:
        raise DomainError("event_invites_invalid", max=invites_cap)


def invite_names(names: tuple[str, ...]) -> dict[str, str]:
    """The invited usernames as typed (trimmed), keyed by their lower case: blanks and case repeats count once."""
    return {name.strip().lower(): name.strip() for name in names if name.strip()}


def ends_at(spec: EventSpec, game_length: timedelta) -> datetime:
    """
    The announced end: an arena runs its minutes; a Swiss, every round a full game of its control (game_length of
    arena.py - both players spend their whole time). A Swiss ends when its last round is played, so for it this is the
    estimate shown before the start.
    """
    if spec.format == "arena":
        return spec.starts_at + timedelta(minutes=spec.minutes)
    return spec.starts_at + spec.rounds * game_length
