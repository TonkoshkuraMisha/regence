# --- FILE: tests/test_product_metrics.py ---
"""Product metrics without third-party trackers (task 23.5): events, activation, retention, owner report."""

from datetime import UTC, date, datetime, timedelta

from sqlalchemy import func, select

from scripts.product_metrics import render
from src.db.session import get_session_factory
from src.main import app
from src.models.product_event import ProductEvent
from src.models.user import User
from src.services import product_metrics as pm
from tests.moderators import make_acting_moderator

DAY0 = date(2026, 11, 1)


async def _count(db, **filters) -> int:
    query = select(func.count()).select_from(ProductEvent)
    for column, value in filters.items():
        query = query.where(getattr(ProductEvent, column) == value)
    return await db.scalar(query)


async def test_event_is_recorded_once_per_day_and_kind(db_session, test_user_1):
    for _ in range(3):
        await pm.record_event(db_session, test_user_1.id, pm.PUZZLE_ATTEMPT)
    await pm.record_event(db_session, test_user_1.id, pm.GAME_FINISHED)
    await pm.record_event(db_session, test_user_1.id, "made_up_kind")  # not in the list: not recorded
    await pm.record_event(db_session, None, pm.GAME_FINISHED)  # guest: not recorded
    await db_session.commit()
    assert await _count(db_session, user_id=test_user_1.id) == 2
    assert await _count(db_session, kind=pm.PUZZLE_ATTEMPT) == 1


async def test_one_insert_records_the_event_for_several_players_once_a_day(db_session, test_user_1, test_user_2,
                                                                         monkeypatch):
    """Task 40.7: a finished game records both players' event in one statement; a repeat the same day is skipped."""
    monkeypatch.setattr(pm, "utc_today", lambda: DAY0)
    await pm.record_event(db_session, test_user_1.id, pm.GAME_FINISHED)        # already there today
    await pm.record_events(db_session, [test_user_2.id, test_user_1.id], pm.GAME_FINISHED)
    await pm.record_events(db_session, [test_user_1.id], "made_up_kind")        # not in the list: not recorded
    await pm.record_events(db_session, [], pm.GAME_FINISHED)                   # nobody: nothing to do
    await db_session.commit()
    assert await _count(db_session, kind=pm.GAME_FINISHED) == 2
    assert await _count(db_session, user_id=test_user_2.id) == 1


async def test_registration_is_an_event(client, db_session):
    newcomer = client.post("/api/v1/auth/register", json={"username": "Newcomer", "password": "secret-test-123"})
    assert newcomer.status_code == 201
    assert await _count(db_session, kind=pm.REGISTERED) == 1


async def test_active_mark_goes_to_the_database_once_a_day(db_session, test_user_1):
    for _ in range(2):
        await pm.mark_active(app.dependency_overrides[get_session_factory](), test_user_1.id)
    assert await _count(db_session, kind=pm.ACTIVE, user_id=test_user_1.id) == 1


async def test_the_days_first_request_frees_its_connection_before_the_activity_write(db_session, test_user_1):
    """
    Task 51.8: the day's first signed-in request opened a second pool connection for the ACTIVE event while its own
    read transaction was still open - under load, requests holding one connection and waiting for another drain the
    pool. Now the request's reads end first; later requests of the day only touch Redis and keep their transaction.
    """
    from sqlalchemy import text

    from src.api import deps
    from src.models.user import User

    factory = app.dependency_overrides[get_session_factory]()
    request_open_at_write: list[bool] = []

    async with factory() as request_db:
        def watching_factory():
            request_open_at_write.append(request_db.in_transaction())
            return factory()

        user = await request_db.get(User, test_user_1.id)
        assert request_db.in_transaction()
        await deps._mark_active(user, request_db, watching_factory)
        assert request_open_at_write == [False]                  # the request held no connection during the write

        await request_db.execute(text("SELECT 1"))
        await deps._mark_active(user, request_db, watching_factory)
        assert request_open_at_write == [False]                  # no second write the same day
        assert request_db.in_transaction()                       # and no extra commit on the hot path
    assert await _count(db_session, kind=pm.ACTIVE, user_id=test_user_1.id) == 1


async def test_a_signed_in_request_marks_the_day_through_the_real_path(client, db_session, token_user_1, test_user_1):
    response = client.get("/api/v1/profile/me", headers={"Authorization": f"Bearer {token_user_1}"})
    assert response.status_code == 200
    assert response.json()["username"] == "player1"              # the user stays readable after the reads end
    assert await _count(db_session, kind=pm.ACTIVE, user_id=test_user_1.id) == 1


def _event(user_id: int, kind: str, at: datetime) -> ProductEvent:
    return ProductEvent(user_id=user_id, kind=kind, day=at.date(), created_at=at)


async def test_report_counts_activation_and_retention(db_session, test_user_1, test_user_2):
    start = datetime(2026, 11, 1, 10, 0, tzinfo=UTC)
    fast, slow = test_user_1.id, test_user_2.id
    db_session.add_all([
        _event(fast, pm.REGISTERED, start),
        _event(fast, pm.GAME_FINISHED, start + timedelta(minutes=3)),  # first game within 3 minutes
        _event(fast, pm.ACTIVE, start + timedelta(days=1)),
        _event(fast, pm.PUZZLE_ATTEMPT, start + timedelta(days=7)),  # any action: an active day
        _event(slow, pm.REGISTERED, start + timedelta(hours=1)),
        _event(slow, pm.GAME_FINISHED, start + timedelta(hours=12)),  # the same day, but not within 5 minutes
    ])
    await db_session.commit()

    report = await pm.build_report(db_session, since=DAY0, until=DAY0 + timedelta(days=40))
    cohort = report.cohorts[0]
    assert (cohort.day, cohort.registered, cohort.activated_fast, cohort.activated_day) == (DAY0, 2, 1, 2)
    assert cohort.retained == {1: 1, 7: 1, 30: 0}
    assert report.reached[pm.GAME_FINISHED] == 2 and report.reached[pm.PUZZLE_ATTEMPT] == 1
    assert report.total_users == 2

    text = render(report)
    assert "2026-11-01" in text and " 50.0%" in text and "100.0%" in text


def test_render_marks_days_that_have_not_come_yet():
    today = pm.utc_today()
    report = pm.Report(cohorts=[pm.Cohort(today, registered=1, retained={n: 0 for n in pm.RETENTION_DAYS})],
                       reached={}, total_users=1)
    row = next(line for line in render(report).splitlines() if line.startswith(today.isoformat()))
    assert row.count("…") == len(pm.RETENTION_DAYS)


async def test_logged_in_requests_mark_the_player_active_once(client, db_session, test_user_1, token_user_1):
    for _ in range(2):
        assert client.get("/api/v1/profile/me", headers={"Authorization": f"Bearer {token_user_1}"}).status_code == 200
    assert await _count(db_session, kind=pm.ACTIVE, user_id=test_user_1.id) == 1


async def test_moderators_see_the_metrics(client, db_session, test_user_1, token_user_1):
    """Task 23.5: GET /moderation/metrics gives the summary to a moderator only; days not come yet are None."""
    headers = {"Authorization": f"Bearer {token_user_1}"}
    assert client.get("/api/v1/moderation/metrics", headers=headers).status_code == 403
    make_acting_moderator(test_user_1)  # the role with the endorsed two-step setup (35.13, 39.1)
    await pm.record_event(db_session, test_user_1.id, pm.REGISTERED)
    await db_session.commit()
    body = client.get("/api/v1/moderation/metrics?days=7", headers=headers).json()
    assert body["retention_days"] == [1, 7, 30] and body["total_users"] == 1
    today = body["cohorts"][-1]
    assert today["registered"] == 1 and today["retained"] == {"1": None, "7": None, "30": None}
    assert body["totals"]["retained"] == {"1": [0, 0], "7": [0, 0], "30": [0, 0]}
    assert client.get("/api/v1/moderation/metrics?days=0", headers=headers).status_code == 422


async def test_the_funnel_by_sign_up_method(db_session, test_user_1, test_user_2):
    """Task 55.4: password, Google and Lichess sign-ups - who played or solved, who came back on day 7."""
    start = datetime(2026, 11, 1, 10, 0, tzinfo=UTC)
    third = User(username="player3", hashed_password="fakehash")
    db_session.add(third)
    await db_session.commit()
    by_password, by_lichess, late_lichess = test_user_1.id, test_user_2.id, third.id
    db_session.add_all([
        _event(by_password, pm.REGISTERED, start),
        _event(by_lichess, pm.REGISTERED, start),
        # Dated a day later on purpose: an arrival kind is never an active day, so it is not a day-1 return.
        _event(by_lichess, pm.SIGNED_UP_LICHESS, start + timedelta(days=1)),
        _event(by_lichess, pm.PUZZLE_ATTEMPT, start + timedelta(minutes=2)),
        _event(by_lichess, pm.ACTIVE, start + timedelta(days=pm.FUNNEL_RETURN_DAY)),
        # Signed up five days before the report's end: day 7 has not come, so it does not count either way.
        _event(late_lichess, pm.REGISTERED, start + timedelta(days=10)),
        _event(late_lichess, pm.SIGNED_UP_LICHESS, start + timedelta(days=10)),
        _event(late_lichess, pm.GAME_FINISHED, start + timedelta(days=10, hours=1)),
    ])
    await db_session.commit()

    report = await pm.build_report(db_session, since=DAY0, until=DAY0 + timedelta(days=15))
    lichess = report.methods["lichess"]
    assert (lichess.registered, lichess.engaged, lichess.returned, lichess.could_return) == (2, 2, 1, 1)
    password = report.methods["password"]
    assert (password.registered, password.engaged, password.returned, password.could_return) == (1, 0, 0, 1)
    assert report.methods["google"].registered == 0
    # The sign-up event is not an active day: dated on day 1, it is no day-1 return.
    assert report.cohorts[0].retained[1] == 0
    data = pm.summary(report, today=DAY0 + timedelta(days=15))
    assert data["methods"]["lichess"] == {"registered": 2, "engaged": 2, "returned": [1, 1]}
    text = render(report)
    assert "By sign-up method" in text and "lichess" in text


async def test_a_player_from_before_the_sign_up_events_is_counted_by_the_identity(db_session, test_user_1, test_user_2):
    """Review of 55.4: a Google account registered before the events is not filed under password."""
    from src.models.oauth import OAuthIdentity

    start = datetime(2026, 11, 1, 10, 0, tzinfo=UTC)
    db_session.add_all([
        _event(test_user_1.id, pm.REGISTERED, start),
        OAuthIdentity(provider="google", subject="g-1", user_id=test_user_1.id, created_at=start),
        _event(test_user_2.id, pm.REGISTERED, start),
        # Linked a week later: the account was made with a password.
        OAuthIdentity(provider="lichess", subject="l-2", user_id=test_user_2.id, created_at=start + timedelta(days=7)),
    ])
    await db_session.commit()
    report = await pm.build_report(db_session, since=DAY0, until=DAY0 + timedelta(days=15))
    assert report.methods["google"].registered == 1
    assert report.methods["password"].registered == 1
    assert report.methods["lichess"].registered == 0
