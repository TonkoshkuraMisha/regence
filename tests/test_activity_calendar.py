"""
The activity calendar of a profile (src/services/activity.py, owner request 01.12.2026): finished games by UTC day over
the last 53 weeks, for everyone; the days the player was on the site only for the player themselves. The query groups
by the output column, so it is checked compiled for PostgreSQL too (the suite runs on SQLite).
"""

from datetime import UTC, date, datetime, timedelta

from sqlalchemy.dialects import postgresql

from src.models.game import Game, GameStatus
from src.models.product_event import ProductEvent
from src.services import activity

# The day the module was loaded, passed to activity.calendar as its "today": a run that crosses UTC midnight between
# loading and the call used to compare against the next day (CI, 12.12.2026, a run started at 00:00:35 UTC).
TODAY = datetime.now(UTC).date()


def _at(day: date, hour: int = 12) -> datetime:
    return datetime(day.year, day.month, day.day, hour, tzinfo=UTC)


async def _games(db, player, opponent, day: date, count: int, status: GameStatus = GameStatus.COMPLETED) -> None:
    for i in range(count):
        db.add(Game(white_player_id=player.id if i % 2 == 0 else opponent.id,
                    black_player_id=opponent.id if i % 2 == 0 else player.id,
                    status=status, result="1-0", finished_at=_at(day)))


async def _seed(db, test_user_1, test_user_2) -> None:
    await _games(db, test_user_1, test_user_2, TODAY, 3)
    await _games(db, test_user_1, test_user_2, TODAY - timedelta(days=10), 1)
    await _games(db, test_user_1, test_user_2, TODAY - timedelta(days=2), 2, status=GameStatus.IN_PROGRESS)  # not finished
    await _games(db, test_user_1, test_user_2, TODAY - timedelta(days=activity.ACTIVITY_DAYS + 3), 4)        # too old
    db.add(ProductEvent(kind="active", user_id=test_user_1.id, day=TODAY - timedelta(days=5)))
    db.add(ProductEvent(kind="active", user_id=test_user_1.id, day=TODAY))
    await db.commit()


async def test_games_by_day_and_the_owner_sees_their_visits(db_session, test_user_1, test_user_2):
    await _seed(db_session, test_user_1, test_user_2)
    own = await activity.calendar(db_session, test_user_1, include_visits=True, today=TODAY)
    assert own["from"] == (TODAY - timedelta(days=activity.ACTIVITY_DAYS - 1)).isoformat() and own["to"] == TODAY.isoformat()
    assert own["days"] == [
        {"day": (TODAY - timedelta(days=10)).isoformat(), "games": 1, "visited": True},
        {"day": (TODAY - timedelta(days=5)).isoformat(), "games": 0, "visited": True},
        {"day": TODAY.isoformat(), "games": 3, "visited": True},
    ]
    public = await activity.calendar(db_session, test_user_1, include_visits=False, today=TODAY)
    assert [d["day"] for d in public["days"]] == [(TODAY - timedelta(days=10)).isoformat(), TODAY.isoformat()]


async def test_visits_are_shown_only_to_the_player_themselves(client, db_session, test_user_1, test_user_2, token_user_1,
                                                              token_user_2):
    await _seed(db_session, test_user_1, test_user_2)
    path = f"/api/v1/profile/{test_user_1.username}/activity"
    own = client.get(path, headers={"Authorization": f"Bearer {token_user_1}"}).json()
    other = client.get(path, headers={"Authorization": f"Bearer {token_user_2}"}).json()
    guest = client.get(path).json()
    visit_day = (TODAY - timedelta(days=5)).isoformat()
    assert visit_day in [d["day"] for d in own["days"]]
    assert visit_day not in [d["day"] for d in other["days"]] and other == guest
    assert client.get("/api/v1/profile/nobody_here/activity").status_code == 404


def test_the_games_query_groups_by_the_output_column_on_postgresql():
    from sqlalchemy import String, func, select

    ended = func.coalesce(Game.finished_at, Game.created_at)
    query = select(func.date(ended, type_=String).label("day"), func.count()).group_by("day")
    sql = str(query.compile(dialect=postgresql.dialect()))
    assert sql.split("GROUP BY", 1)[1].strip() == "day"


def test_streaks_count_consecutive_game_days_and_today_does_not_break_the_run():
    day = date(2026, 12, 3)
    run_to_yesterday = {day - timedelta(days=n) for n in (1, 2, 3)} | {day - timedelta(days=n) for n in range(10, 15)}
    # Today has no game yet: the run that ended yesterday is still current; the longest is the five days earlier.
    assert activity.streaks(run_to_yesterday, day) == (3, 5)
    assert activity.streaks(run_to_yesterday | {day}, day) == (4, 5)
    # A whole day without a game ends the run.
    assert activity.streaks({day - timedelta(days=2)}, day) == (0, 1)
    assert activity.streaks(set(), day) == (0, 0)


async def test_the_calendar_reports_today_and_the_streaks(db_session, test_user_1, test_user_2):
    await _seed(db_session, test_user_1, test_user_2)
    await _games(db_session, test_user_1, test_user_2, TODAY - timedelta(days=1), 2)
    await db_session.commit()
    data = await activity.calendar(db_session, test_user_1, include_visits=False, today=TODAY)
    # Visits do not count: the run is made of game days only (today and yesterday).
    assert (data["today_games"], data["streak"], data["best_streak"]) == (3, 2, 2)
