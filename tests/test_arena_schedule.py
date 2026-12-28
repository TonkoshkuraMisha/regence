# --- FILE: tests/test_arena_schedule.py ---
"""Arena schedule by conferences (task 33.4, many time controls - task 48.39), the lobby announcement and start reminders."""

from datetime import UTC, date, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest
from sqlalchemy import func, select

from src.core.config import settings
from src.core.moments import as_utc
from src.models.arena import Arena, ArenaPlayer, ArenaReminder
from src.models.social import Notification
from src.services import arena, notifications
from src.services import arena_schedule as plan
from src.services import conference_match_rules as match_rules
from src.services.rating import classify_time_control

API = "/api/v1/arenas"
NOW = datetime(2026, 11, 18, 17, 30, tzinfo=UTC)          # Wednesday, 19:30 in Kyiv


def auth(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


def _home_hours(conference: str, day: date) -> dict[str, list[int]]:
    """Tournaments of a conference day: slot -> start hours in its local time."""
    zone = ZoneInfo(plan.CONFERENCE_ZONES[conference])
    hours: dict[str, list[int]] = {}
    for starts_at, slot in plan.day_events(conference, day):
        hours.setdefault(slot.key, []).append(starts_at.astimezone(zone).hour)
    return hours


# --- Schedule ------------------------------------------------------------------------------------------------


WEDNESDAY, SUNDAY, SUMMER = date(2026, 11, 18), date(2026, 11, 22), date(2026, 7, 15)
# Weeks with the daylight-saving changes in Europe (29.03, 25.10) and America (08.03, 01.11), and an ordinary one.
SCHEDULE_WEEKS = [date(2026, 11, 15), date(2026, 3, 6), date(2026, 3, 27), date(2026, 10, 23), date(2026, 10, 30)]


def _control(slot: plan.Slot) -> str:
    return f"{slot.base_time_ms // 60_000}+{slot.increment_ms // 1_000}"


def _week(conference: str, first_day: date) -> list[tuple[datetime, plan.Slot]]:
    """Nine schedule days from first_day; the first and last one are only a margin for the checks."""
    return [event for offset in range(9) for event in plan.day_events(conference, first_day + timedelta(days=offset))]


def test_central_day_follows_the_lanes():
    """
    Task 48.39: bullet and blitz every hour in turn, a rapid arena or a Swiss every two hours, the evening 5+3 at 20:00
    and the Sunday Swiss 15+10 at 11:00 (the central conference stands first in the turns).
    """
    odd = list(range(1, 24, 2))
    assert _home_hours("central", WEDNESDAY) == {
        "bullet-1+0": list(range(0, 24, 2)), "bullet-1+1": odd[::2], "bullet-2+1": odd[1::2],
        "blitz-5+0": [0, 3, 6, 8, 11, 14, 16, 19, 22], "blitz-5+3": [1, 9, 17],
        "blitz-3+2": [2, 5, 10, 13, 18, 21], "blitz-3+0": [4, 7, 12, 15, 20, 23],
        "rapid-10+0": [0, 8, 12, 20], "swiss-3+2": [2, 14], "swiss-10+5": [4, 16], "swiss-5+3": [6, 18],
        "swiss-15+10": [10, 22], "evening-5+3": [20],
    }
    assert _home_hours("central", SUNDAY)["swiss-15+10"] == [10, 11, 22]


@pytest.mark.parametrize("conference", list(plan.CONFERENCE_ZONES))
def test_a_conference_day_keeps_its_home_hours_in_summer_and_winter(conference):
    assert _home_hours(conference, SUMMER) == _home_hours(conference, WEDNESDAY)


@pytest.mark.parametrize("conference", list(plan.CONFERENCE_ZONES))
def test_popular_controls_come_more_often_but_never_95_to_5(conference):
    """
    The day's tournaments per control follow the popularity of tournaments on the big sites, flattened (docs/RESEARCH.md
    §6): the most popular control at most six times as often as the rarest one.
    """
    counts: dict[str, int] = {}
    for _, slot in plan.day_events(conference, WEDNESDAY):
        counts[_control(slot)] = counts.get(_control(slot), 0) + 1
    assert counts == {"1+0": 12, "5+0": 9, "3+2": 8, "3+0": 6, "5+3": 6, "1+1": 6, "2+1": 6, "10+0": 4, "10+5": 2,
                      "15+10": 2}
    assert max(counts.values()) <= 6 * min(counts.values())
    assert {category for category in map(lambda s: classify_time_control(s.base_time_ms, s.increment_ms),
                                         plan.SCHEDULE_SLOTS)} == {"bullet", "blitz", "rapid"}


@pytest.mark.parametrize("conference", list(plan.CONFERENCE_ZONES))
def test_every_two_hours_bring_many_controls_and_both_formats(conference):
    """
    The owner (27.12.2026): in every conference, every hour or two, many different time controls - arenas and Swiss
    alike. By the conference's clock (the day repeats, so the window runs over midnight): every two hours at least four
    controls start; every four hours both an arena and a Swiss start.
    """
    day = plan.day_plan(conference)
    for hour in range(24):
        controls = {_control(slot) for start, slot in day if (start - hour) % 24 < 2}
        formats = {slot.format for start, slot in day if (start - hour) % 24 < 4}
        assert len(controls) >= 4 and formats == {"arena", "swiss"}, (hour, controls, formats)


@pytest.mark.parametrize("conference", list(plan.CONFERENCE_ZONES))
@pytest.mark.parametrize("first_day", SCHEDULE_WEEKS)
def test_a_tournament_runs_at_any_moment_and_never_more_than_six(conference, first_day):
    """
    Never an empty quarter of an hour - the nights the clocks change included (the repeated autumn hour gets its own
    starts) - and never more than six tournaments at once in one conference: the few players are not spread over a dozen
    arenas. On an ordinary day at least two run at any moment.
    """
    events = _week(conference, first_day)
    ordinary = first_day == SCHEDULE_WEEKS[0]
    moment = events[0][0] + timedelta(days=1)
    while moment < events[-1][0] - timedelta(days=1):
        running = [slot.key for starts_at, slot in events if starts_at <= moment < starts_at + slot.duration]
        assert (2 if ordinary else 1) <= len(running) <= 6, (moment, running)
        moment += timedelta(minutes=15)


def test_conferences_offer_different_controls_at_the_same_hour():
    """Each lane's turn starts at another place in each conference, so the five never offer one set at one hour."""
    for hour in range(24):
        sets = {frozenset(slot.key for start, slot in plan.day_plan(conference) if start == hour)
                for conference in plan.CONFERENCE_ZONES}
        assert len(sets) >= 4, hour


@pytest.mark.parametrize("conference", list(plan.CONFERENCE_ZONES))
def test_an_hour_never_starts_two_arenas_of_one_control(conference):
    """
    Two arenas of one control at one hour would only split its players; nor does another 5+3 start next to the evening
    arena, the main one of the day. An arena and a Swiss of one control may share an hour - a choice of format.
    """
    day = plan.day_plan(conference)
    for hour in range(24):
        arenas = [_control(slot) for start, slot in day if start == hour and slot.format == "arena"]
        assert len(arenas) == len(set(arenas)), (hour, arenas)
    evening_hours = {hour for hour, _ in plan.EVENING_PLAN}
    assert [slot.key for start, slot in day if start in evening_hours and _control(slot) == "5+3"] == ["evening-5+3"]


def test_lanes_never_repeat_a_control_in_a_row():
    for lane in plan.LANES:
        turn = lane.turn
        assert all(_control(turn[i]) != _control(turn[i - 1]) for i in range(len(turn))), turn


def test_every_slot_fits_its_games():
    """An arena holds at least six games of full length; a Swiss window holds all its rounds."""
    for slot in plan.SCHEDULE_SLOTS:
        game = arena.game_length(Arena(base_time_ms=slot.base_time_ms, increment_ms=slot.increment_ms))
        if slot.format == "swiss":
            assert slot.duration >= slot.rounds * game, slot
        else:
            assert slot.duration >= 6 * game, slot


def test_planned_window_keys_and_active_conferences(monkeypatch):
    items = plan.planned(NOW, timedelta(hours=6))
    assert {item.conference for item in items} == set(plan.CONFERENCE_ZONES)
    assert all(item.starts_at < NOW + timedelta(hours=6) and item.ends_at > NOW for item in items)
    central = {(item.schedule_key, item.starts_at.hour) for item in items if item.conference == "central"}
    # Kyiv, 19:30 (UTC hours below): the 19:00 bullet 2+1 and blitz 5+0 and the 18:00 Swiss 5+3 are running; ahead the
    # lanes every hour, the evening 5+3 and the rapid 10+0 at 20:00, the Swiss 15+10 at 22:00.
    assert central == {
        ("central:bullet-2+1", 17), ("central:blitz-5+0", 17), ("central:swiss-5+3", 16),
        ("central:bullet-1+0", 18), ("central:blitz-3+0", 18), ("central:evening-5+3", 18), ("central:rapid-10+0", 18),
        ("central:bullet-1+1", 19), ("central:blitz-3+2", 19),
        ("central:bullet-1+0", 20), ("central:blitz-5+0", 20), ("central:swiss-15+10", 20),
        ("central:bullet-2+1", 21), ("central:blitz-3+0", 21),
        ("central:bullet-1+0", 22), ("central:blitz-5+0", 22), ("central:rapid-10+0", 22),
        ("central:bullet-1+1", 23), ("central:blitz-5+3", 23)}
    assert len({(item.schedule_key, item.starts_at) for item in items}) == len(items)

    assert max(len(item.schedule_key) for item in items) <= 32                 # length of the arenas.schedule_key field
    # The schedule has no arenas "up to such-and-such rating": the key is "conference:slot", with no cap.
    assert all(item.schedule_key == f"{item.conference}:{item.slot.key}" for item in items)

    monkeypatch.setattr(settings, "ARENA_CONFERENCES", "central, eastern, unknown")
    assert {item.conference for item in plan.planned(NOW, timedelta(hours=6))} == {"central", "eastern"}


async def test_a_schedule_slot_holds_one_arena(db_session):
    from sqlalchemy.exc import IntegrityError

    def slot() -> Arena:
        return Arena(schedule_key="central:blitz-3+2", base_time_ms=180_000, increment_ms=2_000, starts_at=NOW,
                     ends_at=NOW + timedelta(hours=1))

    db_session.add_all([slot(), Arena(schedule_key=None, base_time_ms=60_000, increment_ms=0, starts_at=NOW,
                                      ends_at=NOW + timedelta(hours=1))])
    await db_session.flush()  # a one-off arena at the same moment is not a slot
    db_session.add(slot())
    with pytest.raises(IntegrityError):
        await db_session.flush()


async def test_a_lost_race_for_a_slot_is_not_an_error(db_session, monkeypatch):
    """Two list requests fill the schedule at once (review 03.12.2026): the second one skips what the first created."""
    planned = plan.planned(NOW, arena.LOOKAHEAD)[0]
    original = db_session.begin_nested
    raced = []

    class AfterAParallelInsert:
        """The savepoint of the first slot: the parallel request inserts that slot right before it."""

        async def __aenter__(self):
            if not raced:
                raced.append(True)
                await db_session.execute(Arena.__table__.insert().values(
                    schedule_key=planned.schedule_key, conference=planned.conference,
                    base_time_ms=planned.slot.base_time_ms, increment_ms=planned.slot.increment_ms,
                    starts_at=planned.starts_at, ends_at=planned.ends_at, format=planned.slot.format,
                    rounds=planned.slot.rounds))
            self.inner = original()
            return await self.inner.__aenter__()

        async def __aexit__(self, *exc):
            return await self.inner.__aexit__(*exc)

    def begin_nested_after_a_parallel_insert():
        return AfterAParallelInsert()

    monkeypatch.setattr(db_session, "begin_nested", begin_nested_after_a_parallel_insert)
    await arena.ensure_schedule(db_session, NOW)
    copies = await db_session.scalar(select(func.count()).select_from(Arena).where(
        Arena.schedule_key == planned.schedule_key, Arena.starts_at == planned.starts_at))
    assert raced and copies == 1


async def test_schedule_is_created_once_with_its_conference(db_session):
    await arena.ensure_schedule(db_session, NOW)
    first = await db_session.scalar(select(func.count()).select_from(Arena))
    await arena.ensure_schedule(db_session, NOW)
    # Arenas LOOKAHEAD ahead and conference matches a week and a bit ahead (match_rules.MATCH_LOOKAHEAD).
    assert await db_session.scalar(select(func.count()).select_from(Arena)) == first == len(
        plan.planned(NOW, arena.LOOKAHEAD)) + len(match_rules.planned_matches(NOW, match_rules.MATCH_LOOKAHEAD))
    evening = (await db_session.execute(select(Arena).where(Arena.schedule_key == "central:evening-5+3"))).scalar_one()
    assert (evening.conference, evening.base_time_ms, evening.increment_ms) == ("central", 300_000, 3_000)
    view = arena.view(evening, NOW)
    assert (view["conference"], view["evening"], view["status"], view["berserk"]) == ("central", True, "scheduled", True)
    blitz = (await db_session.execute(select(Arena).where(Arena.schedule_key == "northern:blitz-3+2")
                                      .order_by(Arena.starts_at))).scalars().first()
    assert arena.view(blitz, NOW)["evening"] is False and blitz.conference == "northern"


async def test_retired_empty_arenas_are_removed_but_joined_ones_stay(db_session, test_user_1, monkeypatch):
    def old(key: str | None, starts_in: timedelta) -> Arena:
        return Arena(schedule_key=key, base_time_ms=60_000, increment_ms=0, starts_at=NOW + starts_in,
                     ends_at=NOW + starts_in + timedelta(minutes=30))

    # Arenas of the former schedule (before 33.4): empty future, future with a participant, already running; and a one-off.
    empty, joined, running, one_off = (old("bullet-1+0", timedelta(hours=1)), old("rapid-10+0", timedelta(hours=2)),
                                       old("blitz-3+2", timedelta(minutes=-10)), old(None, timedelta(hours=1)))
    db_session.add_all([empty, joined, running, one_off])
    await db_session.commit()
    db_session.add_all([ArenaPlayer(arena_id=joined.id, user_id=test_user_1.id, rating=1500),
                        ArenaReminder(arena_id=empty.id, user_id=test_user_1.id)])
    await db_session.commit()

    await arena.ensure_schedule(db_session, NOW)
    left = set((await db_session.execute(select(Arena.id))).scalars())
    assert empty.id not in left and {joined.id, running.id, one_off.id} <= left
    assert await db_session.scalar(select(func.count()).select_from(ArenaReminder)) == 0

    # The conference was disabled: its future empty arenas go away, those already running are played out.
    monkeypatch.setattr(settings, "ARENA_CONFERENCES", "central")
    await arena.ensure_schedule(db_session, NOW)
    rows = (await db_session.execute(select(Arena.conference, Arena.starts_at).where(
        Arena.conference.is_not(None)))).all()
    future = {conference for conference, starts_at in rows if as_utc(starts_at) > NOW}
    assert future == {"central"}
    assert {conference for conference, _ in rows} > {"central"}


# --- List and lobby announcement -----------------------------------------------------------------------------


async def test_lobby_banner_points_to_an_arena_one_can_play_in(client, db_session, test_user_1, monkeypatch):
    monkeypatch.setattr(settings, "ARENA_CONFERENCES", "")                      # only the arenas of this test
    now = datetime.now(UTC)

    def blitz(started: timedelta, left: timedelta) -> Arena:
        return Arena(base_time_ms=180_000, increment_ms=2_000, starts_at=now - started, ends_at=now + left,
                     conference="central")

    assert client.get(f"{API}/current").json() == {"arena": None}
    closing, upcoming = (blitz(timedelta(minutes=50), timedelta(minutes=5)),
                         blitz(timedelta(minutes=-10), timedelta(minutes=70)))
    finished_empty, finished_played = (blitz(timedelta(hours=2), timedelta(hours=-1)),
                                       blitz(timedelta(hours=3), timedelta(hours=-2)))
    db_session.add_all([closing, upcoming, finished_empty, finished_played])
    await db_session.commit()
    db_session.add(ArenaPlayer(arena_id=finished_played.id, user_id=test_user_1.id, rating=1500))
    await db_session.commit()

    # The running arena's last start has passed — the announcement leads to the nearest future one, with its start time.
    current = client.get(f"{API}/current").json()["arena"]
    assert (current["id"], current["status"], current["conference"]) == (upcoming.id, "scheduled", "central")
    assert datetime.fromisoformat(current["starts_at"]) == upcoming.starts_at

    quiet, busy = blitz(timedelta(minutes=5), timedelta(minutes=55)), blitz(timedelta(minutes=5), timedelta(minutes=55))
    db_session.add_all([quiet, busy])
    await db_session.commit()
    db_session.add(ArenaPlayer(arena_id=busy.id, user_id=test_user_1.id, rating=1500))
    await db_session.commit()
    current = client.get(f"{API}/current").json()["arena"]
    assert (current["id"], current["players"], current["status"]) == (busy.id, 1, "running")

    # List: a finished arena without participants is not shown, a played one stays.
    listed = {item["id"]: item for item in client.get(API).json()["arenas"]}
    assert set(listed) == {closing.id, upcoming.id, finished_played.id, quiet.id, busy.id}
    assert (listed[busy.id]["players"], listed[finished_played.id]["status"]) == (1, "finished")


# --- Reminders -----------------------------------------------------------------------------------------------


async def test_reminder_through_the_real_client_path(client, db_session, test_user_1, token_user_1, monkeypatch):
    monkeypatch.setattr(settings, "ARENA_CONFERENCES", "")
    delivered = []

    async def fake_deliver(user_id, notification):
        # Delivered only after the reminder is committed as sent (task 42.8): a failed commit must not leave a message
        # out that the next run sends again.
        assert not db_session.in_transaction()
        delivered.append((user_id, notification["kind"], notification["payload"]))

    monkeypatch.setattr(notifications, "deliver", fake_deliver)
    now = datetime.now(UTC)
    soon = Arena(base_time_ms=180_000, increment_ms=2_000, starts_at=now + timedelta(minutes=20),
                 ends_at=now + timedelta(minutes=80), conference="central")
    running = Arena(base_time_ms=180_000, increment_ms=2_000, starts_at=now - timedelta(minutes=5),
                    ends_at=now + timedelta(minutes=55))
    db_session.add_all([soon, running])
    await db_session.commit()
    headers = auth(token_user_1)

    assert client.post(f"{API}/{soon.id}/remind").status_code == 401            # without login — nobody to remind
    assert client.get(f"{API}/{soon.id}", headers=headers).json()["me"]["reminder"] is False
    for _ in range(2):                                                          # a repeat does not create a second reminder
        assert client.post(f"{API}/{soon.id}/remind", headers=headers).json() == {"reminder": True}
    assert await db_session.scalar(select(func.count()).select_from(ArenaReminder)) == 1
    assert client.get(f"{API}/{soon.id}", headers=headers).json()["me"]["reminder"] is True
    late = client.post(f"{API}/{running.id}/remind", headers=headers)
    assert late.status_code == 409 and late.json()["detail"]["code"] == "arena_reminder_too_late"
    assert client.post(f"{API}/999999/remind", headers=headers).status_code == 404

    # 20 minutes before the start — too early; 5 minutes before — a notification, and only one.
    assert await arena.send_reminders(db_session, now) == 0
    real_commit = db_session.commit
    commits: list[int] = []

    async def counted_commit():
        commits.append(1)
        await real_commit()

    monkeypatch.setattr(db_session, "commit", counted_commit)
    assert await arena.send_reminders(db_session, soon.starts_at - arena.REMIND_BEFORE) == 1
    # One commit for the claimed reminders and their notifications together (review of 42.8): a commit per notification
    # released the other claimed rows to a second run before their sent_at was stored.
    assert commits == [1]
    monkeypatch.setattr(db_session, "commit", real_commit)
    assert await arena.send_reminders(db_session, soon.starts_at - timedelta(minutes=1)) == 0
    assert delivered == [(test_user_1.id, "arena_reminder", {
        "arena_id": soon.id, "base_time_ms": 180_000, "increment_ms": 2_000, "starts_at": soon.starts_at.isoformat()})]
    bell = client.get("/api/v1/social/notifications", headers=headers).json()
    assert (bell["unread"], [item["kind"] for item in bell["items"]]) == (1, ["arena_reminder"])

    # "Do not remind" removes the reminder; the arena ended — a late reminder no longer goes out.
    assert client.delete(f"{API}/{soon.id}/remind", headers=headers).json() == {"reminder": False}
    assert client.get(f"{API}/{soon.id}", headers=headers).json()["me"]["reminder"] is False
    db_session.add(ArenaReminder(arena_id=soon.id, user_id=test_user_1.id))
    await db_session.commit()
    assert await arena.send_reminders(db_session, soon.ends_at + timedelta(minutes=1)) == 0
    assert await db_session.scalar(select(func.count()).select_from(Notification)) == 1


def test_arena_reminders_run_every_minute():
    from celery.schedules import crontab

    from src.worker.celery_app import celery_app

    entry = celery_app.conf.beat_schedule["arena-reminders"]
    assert entry["task"] == "arena_reminders" and entry["schedule"] == crontab()
    assert "arena_reminders" in celery_app.tasks
    assert celery_app.conf.task_routes["arena_reminders"] == {"queue": "notify"}  # the light queue (task 39.66)
