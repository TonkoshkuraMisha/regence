# --- FILE: src/services/arena_schedule.py ---
"""
Arena schedule by conference (task 33.4, many time controls since task 48.39; docs/RESEARCH.md §4, §6, §9).

Each conference has a "home" time zone, and the schedule of its tournaments is given in its local time. Since task 48.39
(owner request of 27.12.2026: "many different time controls in every conference every hour or two, arenas and Swiss
alike, the popular ones more often, but never 95 to 5") the day is made of LANES - streams of tournaments that run
one after another all day:

* bullet, every hour: 1+0 (30 min), 1+1 (45 min), 1+0, 2+1 (60 min) in turn;
* blitz, every hour: 5+0, 5+3 (90 min), 3+2, 5+0, 3+0, 3+2, 5+0, 3+0 in turn (60 min each);
* long, every two hours: a rapid 10+0 arena (2 h), the Swiss events 3+2 (7 rounds), 10+5 (5 rounds) and 5+3 (6 rounds),
  the arena again and a Swiss 15+10 (5 rounds) in turn;
* the evening 5+3 arena (90 min) at 20:00, the main arena of the conference's day, next to the lanes (EVENING_PLAN);
* a Swiss 15+10 on Sundays at 11:00 (WEEK_PLAN).

A lane's turn starts at a different place in each conference (its index in CONFERENCE_ZONES), so at one moment the
conferences offer different controls too. How often each control comes is the popularity of tournaments of that control
on the big sites, flattened (docs/RESEARCH.md §6, measured on the public Lichess tournament list on 28.12.2026): per
conference and day 1+0 12, 5+0 9, 3+2 8, 3+0 6, 5+3 6, 1+1 6, 2+1 6, 10+0 4, 10+5 2, 15+10 2 (+1 on Sundays) - the most
popular control six times as often as the rarest, not twenty-seven times as in the source. tests/test_arena_schedule.py
holds the shares, the variety of every two hours and the number of tournaments that run at once.

One may play in a tournament of any conference: the time zone only determines its hours. There are no arenas "for one's
own strength" in the schedule: every arena is open to any registered player (owner decision of 17.11.2026). The list of
conference countries and the standing are task 33.6; here only the conference keys and their zones are needed.

The module is pure: for a point in time it returns which tournaments must exist; arena.ensure_schedule creates them.
"""

from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from functools import cache
from zoneinfo import ZoneInfo

from src.core.config import settings

# Conference key -> its home time zone (IANA). The order sets each conference's place in the lanes' turns.
CONFERENCE_ZONES: dict[str, str] = {
    "central": "Europe/Kyiv",
    "western": "America/New_York",
    "northern": "Europe/Berlin",
    "southern": "Europe/Istanbul",
    "eastern": "Asia/Kolkata",
}
# Sunday number in date.weekday() (Monday is 0).
SUNDAY = 6
HOURS_PER_DAY = 24


@dataclass(frozen=True)
class Slot:
    """
    Schedule tournament kind: key, time control (base and increment in ms), duration, format ("arena" or "swiss")
    and number of rounds (Swiss only). For a Swiss the duration is a planned window: the end is determined by the rounds
    played. The key is part of arenas.schedule_key ("conference:key", at most 32 characters).
    """
    key: str
    base_time_ms: int
    increment_ms: int
    duration: timedelta
    format: str = "arena"
    rounds: int = 0


def _minutes(value: int) -> timedelta:
    return timedelta(minutes=value)


# Arenas. The duration fits 8-12 games of an ordinary player where the control allows it (docs/RESEARCH.md §4); the
# owner set the bullet ones (27.12.2026): 1+0 for half an hour, 1+1 for 45 minutes, 2+1 for an hour.
BULLET_1_0 = Slot("bullet-1+0", 60_000, 0, _minutes(30))
BULLET_1_1 = Slot("bullet-1+1", 60_000, 1_000, _minutes(45))
BULLET = Slot("bullet-2+1", 120_000, 1_000, _minutes(60))
BLITZ_3_0 = Slot("blitz-3+0", 180_000, 0, _minutes(60))
BLITZ = Slot("blitz-3+2", 180_000, 2_000, _minutes(60))
BLITZ_5_0 = Slot("blitz-5+0", 300_000, 0, _minutes(60))
BLITZ_5_3 = Slot("blitz-5+3", 300_000, 3_000, _minutes(90))
RAPID_10_0 = Slot("rapid-10+0", 600_000, 0, _minutes(120))
EVENING = Slot("evening-5+3", 300_000, 3_000, _minutes(90))
# Swiss events: the window holds every round of games of full length (arena.game_length, checked by a test).
SWISS_3_2 = Slot("swiss-3+2", 180_000, 2_000, _minutes(120), "swiss", 7)
SWISS_5_3 = Slot("swiss-5+3", 300_000, 3_000, _minutes(120), "swiss", 6)
SWISS_DAILY = Slot("swiss-10+5", 600_000, 5_000, _minutes(180), "swiss", 5)
SWISS_WEEKLY = Slot("swiss-15+10", 900_000, 10_000, _minutes(240), "swiss", 5)


@dataclass(frozen=True)
class Lane:
    """
    A stream of tournaments one after another: every `every_hours` hours of the local day, from midnight, the next slot
    of `turn` starts. The turns are written so that two neighbours never repeat a control, the wrap from the last to the
    first included, and that no conference starts two arenas of one control in one hour, nor any other 5+3 next to the
    evening arena - checked by tests. An arena and a Swiss of one control may share an hour: they are a choice of
    format (a turn with no such pair does not exist for these shares - every order was tried).
    """
    turn: tuple[Slot, ...]
    every_hours: int = 1


LANES: tuple[Lane, ...] = (
    Lane((BULLET_1_0, BULLET_1_1, BULLET_1_0, BULLET)),
    Lane((BLITZ_5_0, BLITZ_5_3, BLITZ, BLITZ_5_0, BLITZ_3_0, BLITZ, BLITZ_5_0, BLITZ_3_0)),
    # Even hours only: the Sunday Swiss 15+10 (WEEK_PLAN, 11:00) never meets the lane's 15+10 at one start.
    Lane((RAPID_10_0, SWISS_3_2, SWISS_DAILY, SWISS_5_3, RAPID_10_0, SWISS_WEEKLY), every_hours=2),
)
# Local hour -> a tournament every day besides the lanes: the evening arena.
EVENING_PLAN: tuple[tuple[int, Slot], ...] = ((20, EVENING),)
# Day of week and local hour -> a tournament once a week.
WEEK_PLAN: tuple[tuple[int, int, Slot], ...] = ((SUNDAY, 11, SWISS_WEEKLY),)


@cache
def day_plan(conference: str) -> tuple[tuple[int, Slot], ...]:
    """
    The conference's tournaments of every day: (local hour, slot), in hour order. Each lane's turn is shifted by the
    conference's place in CONFERENCE_ZONES, so neighbouring conferences start different controls at the same hour.
    """
    shift = list(CONFERENCE_ZONES).index(conference)
    plan = [(hour, lane.turn[(start + shift) % len(lane.turn)])
            for lane in LANES
            for start, hour in enumerate(range(0, HOURS_PER_DAY, lane.every_hours))]
    return tuple(sorted(plan + list(EVENING_PLAN), key=lambda item: (item[0], item[1].key)))


# Every slot the schedule can create (the league tabs follow it: arena_league.LEAGUE_CATEGORIES).
SCHEDULE_SLOTS: tuple[Slot, ...] = tuple(dict.fromkeys(
    [slot for lane in LANES for slot in lane.turn] + [slot for _, slot in EVENING_PLAN]
    + [slot for _, _, slot in WEEK_PLAN]))


@dataclass(frozen=True)
class Planned:
    """Schedule tournament: key "conference:slot", start in UTC and parameters."""
    schedule_key: str
    conference: str
    slot: Slot
    starts_at: datetime

    @property
    def ends_at(self) -> datetime:
        return self.starts_at + self.slot.duration


def active_conferences() -> tuple[str, ...]:
    """Conferences for which arenas are created: the ARENA_CONFERENCES setting (by default all five)."""
    wanted = [item.strip() for item in settings.ARENA_CONFERENCES.split(",")]
    return tuple(key for key in CONFERENCE_ZONES if key in wanted)


def day_events(conference: str, day: date) -> list[tuple[datetime, Slot]]:
    """
    Conference tournaments starting on this day of its local time: (start in UTC, slot). The night the clocks go back
    repeats an hour: its tournaments start in both of its passes (fold 0 and 1), so the second pass is not an hour
    without tournaments. The hour the clocks skip in spring has one start (fold 0, an hour later on the wall clock).
    """
    zone = ZoneInfo(CONFERENCE_ZONES[conference])
    plan = list(day_plan(conference)) + [(hour, slot) for weekday, hour, slot in WEEK_PLAN if day.weekday() == weekday]
    events: set[tuple[datetime, Slot]] = set()
    for hour, slot in plan:
        first = datetime(day.year, day.month, day.day, hour, tzinfo=zone)
        events.add((first.astimezone(UTC), slot))
        second = first.replace(fold=1).astimezone(UTC)
        if second.astimezone(zone).hour == hour:   # a real second pass of the hour, not a skipped one
            events.add((second, slot))
    return sorted(events, key=lambda item: (item[0], item[1].key))


def planned(now: datetime, horizon: timedelta) -> list[Planned]:
    """
    Tournaments that are running now or will start within the nearest horizon, over all active conferences, in start order.
    Local conference days from yesterday to the day after tomorrow are scanned: this covers both a tournament started
    before midnight and a horizon of several hours.
    """
    out: dict[tuple[str, datetime], Planned] = {}
    for conference in active_conferences():
        today = now.astimezone(ZoneInfo(CONFERENCE_ZONES[conference])).date()
        for offset in (-1, 0, 1, 2):
            for starts_at, slot in day_events(conference, today + timedelta(days=offset)):
                if not (starts_at < now + horizon and starts_at + slot.duration > now):
                    continue
                key = f"{conference}:{slot.key}"
                # The switch to winter time repeats an hour: one key and moment is one tournament.
                out.setdefault((key, starts_at), Planned(key, conference, slot, starts_at))
    return sorted(out.values(), key=lambda item: (item.starts_at, item.schedule_key))


def is_evening(schedule_key: str | None) -> bool:
    """The evening 5+3 arena is the main arena of its conference's day; recognised by the key part after ":"."""
    return bool(schedule_key) and str(schedule_key).split(":")[-1] == EVENING.key
