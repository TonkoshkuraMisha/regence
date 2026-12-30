"""
The organiser's tools and log of a custom tournament, task 47.5 (section 15.7 of docs/owner-decisions/README.md): the
organiser removes a player with a reason code - before the start the seat is freed, after it the player gets no new
pairing and keeps the results so far; the removed player is told and cannot come back; every action (announced,
cancelled, removed) is in the log the tournament's players see, strangers do not; a hidden child's name is masked
there as everywhere; the organiser's list names entries, never account ids.
"""

from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select

from src.core.config import settings
from src.core.security import create_user_token
from src.models.arena import Arena, ArenaPlayer
from src.models.event import EVENT_ACTIONS, REMOVE_REASONS
from src.models.social import Notification
from src.models.user import User
from src.services import arena

API = "/api/v1/events"


def auth(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture(autouse=True)
def events_on(monkeypatch):
    monkeypatch.setattr(settings, "CUSTOM_EVENTS_ENABLED", True)


def _announce(client, token: str, **changes) -> dict:
    start = datetime.now(UTC) + timedelta(minutes=10)
    body = {"format": "swiss", "title": "Club Friday", "base_time_ms": 180_000, "increment_ms": 2_000,
            "starts_at": start.isoformat(), "max_players": 16, "rounds": 5, **changes}
    made = client.post(API, json=body, headers=auth(token))
    assert made.status_code == 201, made.text
    return made.json()


def _code(response) -> str:
    return response.json()["detail"]["code"]


def _entry(client, event: dict, token: str, username: str) -> int:
    listed = client.get(f"{API}/{event['id']}/players", headers=auth(token))
    assert listed.status_code == 200, listed.text
    return next(p["entry"] for p in listed.json()["players"] if p["username"] == username)


def _remove(client, event: dict, token: str, entry: int, reason: str = "conduct"):
    return client.post(f"{API}/{event['id']}/remove", json={"entry": entry, "reason": reason}, headers=auth(token))


def test_the_reasons_and_actions_are_codes():
    assert REMOVE_REASONS == ("no_show", "conduct", "request", "other")
    assert set(EVENT_ACTIONS) == {"created", "cancelled", "removed", "pair_forbidden", "pair_allowed",  # 47.3c
                                  "withdrawn"}                                                       # 47.5e


async def test_removed_before_the_start_frees_the_seat_and_cannot_come_back(client, db_session, test_user_2,
                                                                            token_user_1, token_user_2):
    event = _announce(client, token_user_1)
    assert client.post(f"{API}/{event['id']}/join", headers=auth(token_user_2)).status_code == 200
    entry = _entry(client, event, token_user_1, "player2")
    done = _remove(client, event, token_user_1, entry, "no_show")
    assert done.status_code == 200, done.text
    assert done.json()["players"] == 0                                           # the seat is free
    told = (await db_session.execute(select(Notification).where(Notification.user_id == test_user_2.id))).scalars()
    assert [(n.kind, n.payload) for n in told] == [
        ("event_removed", {"event_id": event["id"], "title": "Club Friday", "reason": "no_show"})]
    again = client.post(f"{API}/{event['id']}/join", headers=auth(token_user_2))
    assert (again.status_code, _code(again)) == (403, "event_removed")
    card = client.get(f"{API}/{event['id']}", headers=auth(token_user_2)).json()
    assert card["me"]["removed"] is True and card["me"]["may_enter"] is False
    twice = _remove(client, event, token_user_1, entry)
    assert (twice.status_code, _code(twice)) == (409, "arena_not_joined")


async def test_removed_after_the_start_is_withdrawn_and_keeps_the_results(client, db_session, token_user_1):
    users = [User(username=f"field{i}", hashed_password="x") for i in range(3)]
    db_session.add_all(users)
    await db_session.commit()
    event = _announce(client, token_user_1)
    for user in users:
        assert client.post(f"{API}/{event['id']}/join", headers=auth(create_user_token(user))).status_code == 200
    row = await db_session.get(Arena, event["arena"]["id"])
    row.starts_at = datetime.now(UTC) - timedelta(seconds=1)
    await db_session.commit()
    await arena.advance_swiss(db_session, row)
    await db_session.commit()
    entry = _entry(client, event, token_user_1, "field0")
    done = _remove(client, event, token_user_1, entry)
    assert done.status_code == 200, done.text
    player = (await db_session.execute(select(ArenaPlayer).where(ArenaPlayer.id == entry)
                                       .execution_options(populate_existing=True))).scalar_one()
    assert player.withdrawn_at is not None                    # stays in the table with its results, no new pairing
    back = client.post(f"{API}/{event['id']}/join", headers=auth(create_user_token(users[0])))
    assert _code(back) == "event_removed"                     # leaving and coming back does not undo a removal
    repeat = _remove(client, event, token_user_1, entry, "other")   # a double click or a retry after the start
    assert repeat.status_code == 200
    logged = client.get(f"{API}/{event['id']}/log", headers=auth(token_user_1)).json()["entries"]
    assert [(e["kind"], e["reason"]) for e in logged if e["kind"] == "removed"] == [("removed", "conduct")]
    told = (await db_session.execute(select(Notification.kind).where(Notification.user_id == users[0].id))).scalars()
    assert list(told) == ["event_removed"]


async def test_only_the_organiser_removes_and_never_themselves(client, db_session, test_user_1, token_user_1,
                                                               token_user_2):
    test_user_1.blitz_games_played = 300       # two tournaments ahead
    await db_session.commit()
    event = _announce(client, token_user_1)
    client.post(f"{API}/{event['id']}/join", headers=auth(token_user_2))
    client.post(f"{API}/{event['id']}/join", headers=auth(token_user_1))
    entry = _entry(client, event, token_user_1, "player2")
    stranger = _remove(client, event, token_user_2, entry)
    assert (stranger.status_code, _code(stranger)) == (403, "event_organizer_only")
    listed = client.get(f"{API}/{event['id']}/players", headers=auth(token_user_2))
    assert _code(listed) == "event_organizer_only"
    bad = _remove(client, event, token_user_1, entry, "rude words")
    assert _code(bad) == "event_reason_invalid"
    own = await db_session.scalar(select(ArenaPlayer.id).where(ArenaPlayer.user_id == test_user_1.id))
    myself = _remove(client, event, token_user_1, own)
    assert (myself.status_code, _code(myself)) == (409, "event_remove_self")
    other = _announce(client, token_user_1)                   # an entry of another tournament is not this one's
    assert _code(_remove(client, other, token_user_1, entry)) == "arena_not_joined"


async def test_the_log_is_for_the_players_and_names_every_action(client, db_session, token_user_1, token_user_2):
    outsider = User(username="outsider", hashed_password="x")
    db_session.add(outsider)
    await db_session.commit()
    event = _announce(client, token_user_1)
    client.post(f"{API}/{event['id']}/join", headers=auth(token_user_2))
    _remove(client, event, token_user_1, _entry(client, event, token_user_1, "player2"), "request")
    client.post(f"{API}/{event['id']}/cancel", headers=auth(token_user_1))
    for token in (token_user_1, token_user_2):               # the organiser and the removed player
        shown = client.get(f"{API}/{event['id']}/log", headers=auth(token))
        assert shown.status_code == 200, shown.text
        assert [(e["kind"], e["username"], e["reason"]) for e in shown.json()["entries"]] == [
            ("cancelled", None, None), ("removed", "player2", "request"), ("created", None, None)]
    closed = client.get(f"{API}/{event['id']}/log", headers=auth(create_user_token(outsider)))
    assert (closed.status_code, _code(closed)) == (403, "event_log_closed")
    assert client.get(f"{API}/{event['id']}/log").status_code == 401


async def test_a_hidden_child_is_masked_in_the_log_and_the_list(client, db_session, token_user_1, token_user_2):
    child = User(username="kidplayer", hashed_password="x", kid_mode=True)
    db_session.add(child)
    await db_session.commit()
    event = _announce(client, token_user_1)
    client.post(f"{API}/{event['id']}/join", headers=auth(token_user_2))
    client.post(f"{API}/{event['id']}/join", headers=auth(create_user_token(child)))
    listed = client.get(f"{API}/{event['id']}/players", headers=auth(token_user_1)).json()["players"]
    hidden = next(p for p in listed if p.get("hidden"))
    assert hidden["username"] is None and "kidplayer" not in str(listed)
    assert "user_id" not in hidden and "id" not in hidden       # the handle is the entry, not the account
    assert _remove(client, event, token_user_1, hidden["entry"], "other").status_code == 200
    shown = client.get(f"{API}/{event['id']}/log", headers=auth(token_user_2)).json()["entries"]
    assert "kidplayer" not in str(shown) and shown[0]["username"] is None


async def test_nothing_is_removed_from_a_cancelled_tournament(client, token_user_1, token_user_2):
    event = _announce(client, token_user_1)
    client.post(f"{API}/{event['id']}/join", headers=auth(token_user_2))
    entry = _entry(client, event, token_user_1, "player2")
    client.post(f"{API}/{event['id']}/cancel", headers=auth(token_user_1))
    late = _remove(client, event, token_user_1, entry)
    assert (late.status_code, _code(late)) == (409, "event_cancelled")


async def test_a_cancelled_tournament_sends_no_reminder_and_takes_no_new_one(client, db_session, token_user_1,
                                                                            token_user_2):
    """Task 39.233 (cold audit 30.12): a cancel used to keep the "remind me" rows, and the reminder pass still sent
    "starting soon" five minutes before the old start, after "cancelled". Now the cancel deletes them, a new "remind me"
    is refused (arena_finished), and the pass skips a finished arena - also a reminder written after the cancel by a
    request that read the arena before it."""
    from src.models.arena import ArenaReminder

    event = _announce(client, token_user_1)
    arena_id = event["arena"]["id"]
    assert client.post(f"/api/v1/arenas/{arena_id}/remind", headers=auth(token_user_2)).status_code == 200
    assert client.post(f"{API}/{event['id']}/cancel", headers=auth(token_user_1)).status_code == 200
    assert (await db_session.execute(select(ArenaReminder).where(ArenaReminder.arena_id == arena_id))).first() is None
    late = client.post(f"/api/v1/arenas/{arena_id}/remind", headers=auth(token_user_2))
    assert (late.status_code, _code(late)) == (409, "arena_finished")

    row = await db_session.get(Arena, arena_id)
    starts_at = arena.as_utc(row.starts_at)
    # A "remind me" that checked the arena before the cancel committed and wrote its row after it.
    db_session.add(ArenaReminder(arena_id=arena_id, user_id=(await _user_id(db_session, "player2"))))
    await db_session.commit()
    assert await arena.send_reminders(db_session, starts_at - timedelta(minutes=4)) == 0
    assert not (await db_session.execute(select(Notification).where(Notification.kind == "arena_reminder"))).first()


async def _user_id(db_session, username: str) -> int:
    return (await db_session.execute(select(User.id).where(User.username == username))).scalar_one()
