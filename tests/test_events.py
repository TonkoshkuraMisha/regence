"""
Custom tournaments, task 47.1 (owner decisions of 10.12.2026; docs/owner-decisions/README.md, section 15): the
organiser's level by games played, the bounds of a new tournament (pure rules, src/services/event_rules.py) and the
client's real path - POST /events and GET /events/{id} (src/api/events.py). The race of two announcements at once is
proved on real PostgreSQL in tests/integration/test_event_races.py.
"""

from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select

from src.core.config import settings
from src.core.errors import DomainError
from src.models.arena import Arena
from src.models.event import Event
from src.services import arena, event_rules

API = "/api/v1/events"
NOW = datetime(2026, 12, 10, 12, 0, tzinfo=UTC)


def auth(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


def spec(**changes) -> event_rules.EventSpec:
    base = {"format": "swiss", "title": "Club Friday", "description": "", "base_time_ms": 180_000,
            "increment_ms": 2_000, "starts_at": NOW + timedelta(hours=2), "max_players": 16, "rounds": 5}
    return event_rules.EventSpec(**{**base, **changes})


def refusal(**kwargs) -> tuple[str, dict]:
    with pytest.raises(DomainError) as caught:
        event_rules.check_new_event(**{"spec": spec(), "games_played": 0, "upcoming": 0, "now": NOW, **kwargs})
    return caught.value.code, caught.value.params


@pytest.fixture
def events_on(monkeypatch):
    monkeypatch.setattr(settings, "CUSTOM_EVENTS_ENABLED", True)


# --- pure rules ---------------------------------------------------------------------------------------------------

@pytest.mark.parametrize(("games", "upcoming", "players"), [(0, 1, 16), (19, 1, 16), (20, 3, 64), (199, 3, 64),
                                                            (200, 5, None), (5000, 5, None)])
def test_the_level_follows_the_games_played(games, upcoming, players):
    assert event_rules.level(games) == event_rules.Level(upcoming=upcoming, max_players=players)


def test_the_top_level_gets_the_cap_of_the_format():
    assert event_rules.max_players(200, "arena") == 500
    assert event_rules.max_players(200, "swiss") == 256
    assert event_rules.max_players(20, "arena") == 64


def test_a_newcomer_may_organise_one_small_tournament():
    event_rules.check_new_event(spec(), games_played=0, upcoming=0, now=NOW)
    assert refusal(upcoming=1) == ("event_limit", {"max": 1})
    assert refusal(spec=spec(max_players=17)) == ("event_players_invalid", {"min": 2, "max": 16})
    event_rules.check_new_event(spec(max_players=64), games_played=20, upcoming=2, now=NOW)
    assert refusal(spec=spec(max_players=1)) == ("event_players_invalid", {"min": 2, "max": 16})


@pytest.mark.parametrize("start", [NOW, NOW + timedelta(minutes=4), NOW + timedelta(days=91)])
def test_the_start_is_ahead_but_not_too_far(start):
    assert refusal(spec=spec(starts_at=start)) == ("event_start_invalid", {"minutes": 5, "days": 90})


def test_the_bounds_of_an_arena_and_a_swiss():
    assert refusal(spec=spec(format="arena", minutes=19)) == ("event_length_invalid", {"min": 20, "max": 180})
    assert refusal(spec=spec(format="arena", minutes=181))[0] == "event_length_invalid"
    assert refusal(spec=spec(rounds=2)) == ("event_rounds_invalid", {"min": 3, "max": 15})
    assert refusal(spec=spec(rounds=16))[0] == "event_rounds_invalid"
    assert refusal(spec=spec(title="ab")) == ("event_title_invalid", {"min": 3, "max": 60})


def test_the_announced_end():
    length = timedelta(minutes=10)
    assert event_rules.ends_at(spec(format="arena", minutes=60), length) == NOW + timedelta(hours=3)
    assert event_rules.ends_at(spec(rounds=5), length) == NOW + timedelta(hours=2, minutes=50)


# --- the client's path --------------------------------------------------------------------------------------------

def _body(**changes) -> dict:
    start = datetime.now(UTC) + timedelta(hours=2)
    return {"format": "swiss", "title": "  Club   Friday ", "base_time_ms": 180_000, "increment_ms": 2_000,
            "starts_at": start.isoformat(), "max_players": 16, "rounds": 5, **changes}


def test_events_are_on_by_default_and_the_switch_still_turns_them_off(client, token_user_1, monkeypatch):
    # Owner decision 15.12.2026: custom tournaments are on; CUSTOM_EVENTS_ENABLED stays as a kill switch.
    from src.core.config import Settings

    assert Settings.model_fields["CUSTOM_EVENTS_ENABLED"].default is True
    monkeypatch.setattr(settings, "CUSTOM_EVENTS_ENABLED", False)
    refused = client.post(API, json=_body(), headers=auth(token_user_1))
    assert (refused.status_code, refused.json()["detail"]["code"]) == (404, "events_off")
    assert client.get(f"{API}/1").json()["detail"]["code"] == "events_off"


async def test_a_newcomer_announces_a_swiss_and_anyone_sees_its_card(client, db_session, events_on, test_user_1,
                                                                    token_user_1):
    made = client.post(API, json=_body(), headers=auth(token_user_1))
    assert made.status_code == 201, made.text
    event = made.json()
    assert (event["title"], event["organizer_id"], event["audience"], event["max_players"]) == (
        "Club Friday", test_user_1.id, "open", 16)
    assert (event["arena"]["format"], event["arena"]["rounds"], event["arena"]["status"]) == ("swiss", 5, "scheduled")
    card = client.get(f"{API}/{event['id']}").json()
    assert (card["id"], card["players"], card["cancelled"]) == (event["id"], 0, False)
    row = await db_session.scalar(select(Arena).join(Event, Event.arena_id == Arena.id))
    assert row.schedule_key is None and row.conference is None
    # The second one waits until the first is over: a newcomer has one ahead at a time.
    again = client.post(API, json=_body(), headers=auth(token_user_1))
    assert (again.status_code, again.json()["detail"]["code"]) == (409, "event_limit")


async def test_the_refusals_of_the_route(client, db_session, events_on, test_user_1, token_user_1):
    too_big = client.post(API, json=_body(max_players=40), headers=auth(token_user_1))
    assert (too_big.status_code, too_big.json()["detail"]["params"]) == (400, {"min": 2, "max": 16})
    bad_clock = client.post(API, json=_body(base_time_ms=5_000), headers=auth(token_user_1))
    assert bad_clock.json()["detail"]["code"] == "invalid_time_control"
    test_user_1.is_cheater = True
    await db_session.commit()
    flagged = client.post(API, json=_body(), headers=auth(token_user_1))
    assert (flagged.status_code, flagged.json()["detail"]["code"]) == (403, "event_fair_play")
    assert client.get(f"{API}/999").status_code == 404


async def test_a_player_with_games_gets_a_bigger_tournament(client, db_session, events_on, test_user_1, token_user_1):
    test_user_1.blitz_games_played, test_user_1.ladder_games = 150, 50
    await db_session.commit()
    made = client.post(API, json=_body(format="arena", minutes=60, max_players=500, rounds=0),
                       headers=auth(token_user_1))
    assert made.status_code == 201, made.text


async def test_a_custom_tournament_stays_out_of_the_site_arena_list(client, db_session, events_on, token_user_1):
    start = datetime.now(UTC) + timedelta(minutes=30)
    made = client.post(API, json=_body(starts_at=start.isoformat()), headers=auth(token_user_1)).json()
    listed = {a["id"] for a in client.get("/api/v1/arenas").json()["arenas"]}
    assert made["arena"]["id"] not in listed
    own = await db_session.get(Arena, made["arena"]["id"])
    assert own is not None and await db_session.scalar(select(arena.site_arena()).where(Arena.id == own.id)) is False


# --- the independent review of #796 -------------------------------------------------------------------------------

def test_a_start_without_a_time_zone_is_refused():
    # Read as UTC it would silently shift by the client's offset.
    assert refusal(spec=spec(starts_at=(NOW + timedelta(hours=2)).replace(tzinfo=None)))[0] == "event_start_invalid"


def test_the_daily_limit_counts_tournaments_created():
    event_rules.check_new_event(spec(), games_played=0, upcoming=0, now=NOW, created_today=9)
    assert refusal(created_today=10) == ("event_daily_limit", {"max": 10})


async def test_refused_attempts_do_not_use_up_the_day(client, events_on, token_user_1):
    for _ in range(event_rules.CREATED_PER_DAY + 1):
        assert client.post(API, json=_body(max_players=99), headers=auth(token_user_1)).status_code == 400
    assert client.post(API, json=_body(), headers=auth(token_user_1)).status_code == 201


async def test_a_swiss_counts_ahead_until_its_last_round_not_its_estimate(db_session, events_on, test_user_1):
    from src.services import events
    now = datetime.now(UTC)
    made = await events.create(db_session, test_user_1, spec(starts_at=now + timedelta(hours=1)))
    row = await db_session.get(Arena, made["arena"]["id"])
    later = row.ends_at + timedelta(hours=1)          # past the estimate, the last round still running
    assert await events._upcoming(db_session, test_user_1.id, later) == 1
    row.finished_at = now + timedelta(hours=2)        # finished early
    await db_session.commit()
    assert await events._upcoming(db_session, test_user_1.id, now + timedelta(hours=2)) == 0


# A fixed moment in the middle of a month: the arenas below start two hours before it, and at the real "now" they fell
# into the previous month's league season during the first two hours of every month (failed on 01.01.2027, 00:26 UTC).
MID_MONTH = datetime(2026, 12, 15, 12, 0, tzinfo=UTC)


async def _finished_arena(db_session, user, *, custom: bool, parent: Arena | None = None) -> Arena:
    from src.models.arena import ArenaPlayer
    now = MID_MONTH
    row = Arena(base_time_ms=180_000, increment_ms=2_000, starts_at=now - timedelta(hours=2),
                ends_at=now - timedelta(hours=1), parent_id=parent.id if parent else None,
                division=2 if parent else 1)
    db_session.add(row)
    await db_session.flush()
    if custom:
        db_session.add(Event(arena_id=row.id, organizer_id=user.id, title="Friends", max_players=2))
    db_session.add(ArenaPlayer(arena_id=row.id, user_id=user.id, score=8, games=4, rating=1500))
    await db_session.commit()
    return row


async def test_a_custom_tournament_gives_no_site_trophies_and_no_league_points(db_session, test_user_1):
    from src.services import arena_awards, arena_league
    await _finished_arena(db_session, test_user_1, custom=True)
    assert await arena_awards.award_finished(db_session, now=MID_MONTH) == 0
    assert (await arena_league.league(db_session, "blitz", user_id=test_user_1.id, now=MID_MONTH))["me"] is None
    await _finished_arena(db_session, test_user_1, custom=False)
    assert await arena_awards.award_finished(db_session, now=MID_MONTH) == 1
    assert (await arena_league.league(db_session, "blitz", user_id=test_user_1.id, now=MID_MONTH))["me"] is not None


async def test_a_division_of_a_custom_tournament_is_not_a_site_arena(db_session, test_user_1):
    root = await _finished_arena(db_session, test_user_1, custom=True)
    division = await _finished_arena(db_session, test_user_1, custom=False, parent=root)
    assert await db_session.scalar(select(arena.site_arena()).where(Arena.id == division.id)) is False
