"""
A player's activity calendar (owner request 01.12.2026, like the contribution grid of code hosting sites): for every day of
the last ACTIVITY_DAYS days, how many games the player finished and whether they came to the site.

* games - finished games (status COMPLETED) with the player on either side, against people and bots alike, counted on
  the UTC day they ended (finished_at, or created_at for old records without it). Games are public, so the count is
  shown to everyone.
* visited - the player was on the site that day (any product event: src/services/product_metrics.py writes at most one
  per kind, player and UTC day). Default decision (owner's instruction of 29.11): the days a player was seen are
  personal, so they are shown only to the player themselves; others see the games alone.

* today_games, streak, best_streak (owner request 03.12.2026, shown on the main page): games finished today, the run
  of consecutive days with at least one game up to today, and the longest run inside the period. A day not yet played
  does not break the run - it stays alive until today's UTC midnight passes without a game.

Only active days are returned; the client lays out the weeks (frontend/src/components/profile/activityGrid.ts).
Route: GET /profile/{username}/activity (src/api/profile.py).
"""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta

from sqlalchemy import String, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from src.core.types import JsonObject
from src.models.game import Game, GameStatus
from src.models.product_event import ProductEvent
from src.models.user import User

# The calendar covers 53 weeks: a full year of columns, as wide as the grid the client draws.
ACTIVITY_DAYS = 53 * 7


async def calendar(db: AsyncSession, user: User, include_visits: bool, today: date | None = None) -> JsonObject:
    """
    The active days of the last ACTIVITY_DAYS days, oldest first: {"from", "to", "days": [{day, games, visited}],
    "today_games", "streak", "best_streak"}.
    """
    end = today or datetime.now(UTC).date()
    start = end - timedelta(days=ACTIVITY_DAYS - 1)
    ended = func.coalesce(Game.finished_at, Game.created_at)
    # date() is the same function in PostgreSQL and SQLite (a CAST to DATE is not); its value type differs, see _as_date.
    day = func.date(ended, type_=String)
    since = datetime.combine(start, datetime.min.time(), tzinfo=UTC)
    rows = (await db.execute(
        select(day.label("day"), func.count())
        .where(or_(Game.white_player_id == user.id, Game.black_player_id == user.id),
               Game.status == GameStatus.COMPLETED, ended >= since)
        .group_by("day")
    )).all()
    games: dict[date, int] = {_as_date(d): int(n) for d, n in rows if d is not None}
    visits: set[date] = set()
    if include_visits:
        visits = {_as_date(d) for d in (await db.execute(
            select(ProductEvent.day).where(ProductEvent.user_id == user.id, ProductEvent.day >= start).distinct()
        )).scalars().all()}
    days = sorted(d for d in set(games) | visits if start <= d <= end)
    current, best = streaks({d for d in games if start <= d <= end}, end)
    return {
        "from": start.isoformat(),
        "to": end.isoformat(),
        "days": [{"day": d.isoformat(), "games": games.get(d, 0), "visited": d in visits or d in games} for d in days],
        "today_games": games.get(end, 0),
        "streak": current,
        "best_streak": best,
    }


def streaks(game_days: set[date], today: date) -> tuple[int, int]:
    """
    The current and the longest run of consecutive days with a game. The current run ends today, or yesterday when
    today has no game yet (the day is not over); the longest is counted over the given days.
    """
    best = run = 0
    previous: date | None = None
    for day in sorted(game_days):
        run = run + 1 if previous is not None and day - previous == timedelta(days=1) else 1
        best = max(best, run)
        previous = day
    anchor = today if today in game_days else today - timedelta(days=1)
    current = 0
    while anchor - timedelta(days=current) in game_days:
        current += 1
    return current, best


def _as_date(value: date | datetime | str) -> date:
    """A day from the database: a date (PostgreSQL), or the text SQLite returns for date()."""
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    return date.fromisoformat(str(value)[:10])
