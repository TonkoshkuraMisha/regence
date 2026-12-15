"""
Custom tournament lists, cancelling and notifications, task 47.5a: "open" shows what anyone may enter, "for_me" the
club, team and invitation tournaments that let the viewer in (never a code tournament), "mine" the organised and
entered ones; the organiser cancels before the start and every player who entered is told; the invited are told at
once; a hidden child organiser's name is masked like any other name the viewer may not see.
"""

from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select

from src.core.config import settings
from src.core.security import create_user_token
from src.models.club import Club, ClubMember
from src.models.social import Block, Follow, Notification
from src.models.user import User

API = "/api/v1/events"


def auth(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture(autouse=True)
def events_on(monkeypatch):
    monkeypatch.setattr(settings, "CUSTOM_EVENTS_ENABLED", True)


@pytest.fixture
async def busy_organizer(db_session, test_user_1):
    test_user_1.blitz_games_played = 300       # five tournaments ahead
    await db_session.commit()
    return test_user_1


def _announce(client, token: str, **changes) -> dict:
    start = datetime.now(UTC) + timedelta(hours=2)
    body = {"format": "swiss", "title": "Niche cup", "base_time_ms": 180_000, "increment_ms": 2_000,
            "starts_at": start.isoformat(), "max_players": 16, "rounds": 5, **changes}
    made = client.post(API, json=body, headers=auth(token))
    assert made.status_code == 201, made.text
    return made.json()


def _ids(client, scope: str, token: str | None = None) -> set[int]:
    headers = auth(token) if token else {}
    return {e["id"] for e in client.get(f"{API}?scope={scope}", headers=headers).json()["events"]}


async def test_each_list_shows_what_it_says(client, db_session, busy_organizer, test_user_2, token_user_1,
                                            token_user_2):
    club = Club(coach_id=busy_organizer.id, name="Rooks", invite_code="ROOKS234")
    db_session.add(club)
    await db_session.flush()
    db_session.add(ClubMember(club_id=club.id, user_id=test_user_2.id))
    await db_session.commit()
    open_one = _announce(client, token_user_1)
    club_one = _announce(client, token_user_1, audience="club", audience_ref=club.id)
    invited = _announce(client, token_user_1, audience="invited", invites=["player2"])
    coded = _announce(client, token_user_1, audience="code")
    assert _ids(client, "open") == {open_one["id"]}                                # guests too
    assert _ids(client, "for_me", token_user_2) == {club_one["id"], invited["id"]}  # never the code one
    assert _ids(client, "mine", token_user_1) == {open_one["id"], club_one["id"], invited["id"], coded["id"]}
    client.post(f"{API}/{coded['id']}/join", json={"code": coded["entry_code"]}, headers=auth(token_user_2))
    assert coded["id"] in _ids(client, "mine", token_user_2)
    assert _ids(client, "for_me") == set()                                          # a guest has none
    card = client.get(f"{API}/{open_one['id']}").json()
    assert card["organizer"] == "player1"


async def test_the_invited_are_told_at_once(client, db_session, test_user_2, token_user_1, published_pushes,
                                            monkeypatch):
    monkeypatch.setattr(settings, "WEB_PUSH_PRIVATE_KEY", "set")           # push is set up on this installation
    event = _announce(client, token_user_1, audience="invited", invites=["player2"])
    told = (await db_session.execute(select(Notification).where(Notification.user_id == test_user_2.id))).scalars()
    assert [(n.kind, n.payload) for n in told] == [("event_invite", {"event_id": event["id"], "title": "Niche cup"})]
    assert [(uid, n["kind"]) for uid, n in published_pushes] == [(test_user_2.id, "event_invite")]


@pytest.mark.parametrize("who_blocked", ["the invited player", "the organiser"])
async def test_a_block_either_way_stops_the_invitation(client, db_session, test_user_1, test_user_2, token_user_1,
                                                       token_user_2, published_pushes, monkeypatch, who_blocked):
    monkeypatch.setattr(settings, "WEB_PUSH_PRIVATE_KEY", "set")
    # Owner decision 15.12.2026: event_invite is a contact - a block either way stops it, and the organiser is not told.
    third = User(username="player3", email="p3@example.com", hashed_password="x")
    db_session.add(third)
    await db_session.flush()
    blocker, blocked = (test_user_2, test_user_1) if who_blocked == "the invited player" else (test_user_1, test_user_2)
    db_session.add(Block(blocker_id=blocker.id, blocked_id=blocked.id))
    await db_session.commit()
    event = _announce(client, token_user_1, audience="invited", invites=["player2", "player3"])
    kinds = (await db_session.execute(select(Notification.user_id, Notification.kind)
                                      .where(Notification.kind == "event_invite"))).tuples().all()
    assert kinds == [(third.id, "event_invite")]
    assert [uid for uid, _ in published_pushes] == [third.id]
    assert event["id"] not in _ids(client, "for_me", token_user_2)
    token_3 = create_user_token(third)
    assert _ids(client, "for_me", token_3) == {event["id"]}
    entry = client.post(f"{API}/{event['id']}/join", json={}, headers=auth(token_user_2))
    assert entry.status_code == 403 and entry.json()["detail"]["code"] == "event_invite_only"


async def test_a_hidden_child_on_the_invite_list_is_an_unknown_name(client, db_session, busy_organizer, test_user_2,
                                                                     token_user_1):
    # Task 44.5: a stranger naming a hidden child learns nothing - the same refusal as for a name that does not exist.
    test_user_2.kid_mode = True
    await db_session.commit()
    start = (datetime.now(UTC) + timedelta(hours=2)).isoformat()
    body = {"format": "swiss", "title": "Niche cup", "base_time_ms": 180_000, "increment_ms": 2_000,
            "starts_at": start, "max_players": 16, "rounds": 5, "audience": "invited"}
    answers = [client.post(API, json={**body, "invites": [name]}, headers=auth(token_user_1)) for name in
               ("player2", "nobody_zz")]
    assert [(a.status_code, a.json()["detail"]["code"]) for a in answers] == [(400, "event_invite_unknown")] * 2
    assert answers[0].json()["detail"]["params"] == {"name": "player2"}
    assert (await db_session.execute(select(Notification).where(Notification.user_id == test_user_2.id))).first() is None
    # A child who follows the organiser is not hidden from them and can be invited.
    db_session.add(Follow(follower_id=test_user_2.id, followee_id=busy_organizer.id))
    await db_session.commit()
    _announce(client, token_user_1, audience="invited", invites=["player2"])


async def test_the_organiser_cancels_before_the_start_and_the_players_are_told(client, db_session, test_user_2,
                                                                              token_user_1, token_user_2):
    event = _announce(client, token_user_1)
    client.post(f"{API}/{event['id']}/join", headers=auth(token_user_2))
    refused = client.post(f"{API}/{event['id']}/cancel", headers=auth(token_user_2))
    assert (refused.status_code, refused.json()["detail"]["code"]) == (403, "event_organizer_only")
    done = client.post(f"{API}/{event['id']}/cancel", headers=auth(token_user_1))
    assert done.status_code == 200 and done.json()["cancelled"] is True
    told = (await db_session.execute(select(Notification.kind).where(Notification.user_id == test_user_2.id))).scalars()
    assert list(told) == ["event_cancelled"]
    assert event["id"] not in _ids(client, "open")
    again = client.post(f"{API}/{event['id']}/cancel", headers=auth(token_user_1))
    assert again.json()["detail"]["code"] == "event_cancel_closed"
    assert client.post(f"{API}/{event['id']}/join", headers=auth(create_user_token(test_user_2))).json()[
        "detail"]["code"] == "event_cancelled"


async def test_a_hidden_child_organiser_is_masked(client, db_session, token_user_2):
    child = User(username="kidorganiser", hashed_password="x", kid_mode=True)
    db_session.add(child)
    await db_session.commit()
    event = _announce(client, create_user_token(child), title="Free words")
    assert event["title"] == "♞ 3+2"     # the server's name: no free text, never the nickname
    assert event["me"]["organizer"] is True and event["organizer_id"] == child.id      # the child sees their own
    card = client.get(f"{API}/{event['id']}", headers=auth(token_user_2)).json()
    listed = client.get(f"{API}?scope=open", headers=auth(token_user_2)).json()["events"][0]
    for shown in (card, listed):
        assert (shown["organizer"], shown["organizer_id"]) == (None, None)
        assert "kidorganiser" not in str(shown)


async def test_a_child_gives_no_description(client, db_session):
    child = User(username="kidwriter", hashed_password="x", kid_mode=True)
    db_session.add(child)
    await db_session.commit()
    start = (datetime.now(UTC) + timedelta(hours=2)).isoformat()
    refused = client.post(API, json={"format": "swiss", "title": "x", "description": "hello", "base_time_ms": 180_000,
                                     "starts_at": start, "max_players": 8, "rounds": 5},
                          headers=auth(create_user_token(child)))
    assert (refused.status_code, refused.json()["detail"]["code"]) == (403, "event_kid_mode_text")



async def test_a_waiting_child_sees_no_club_tournament_and_a_started_one_cannot_be_cancelled(
        client, db_session, busy_organizer, test_user_2, token_user_1, token_user_2):
    club = Club(coach_id=busy_organizer.id, name="Rooks", invite_code="ROOKS235")
    db_session.add(club)
    await db_session.flush()
    db_session.add(ClubMember(club_id=club.id, user_id=test_user_2.id, pending_guardian=True))
    await db_session.commit()
    club_one = _announce(client, token_user_1, audience="club", audience_ref=club.id)
    assert club_one["id"] not in _ids(client, "for_me", token_user_2)
    from src.models.arena import Arena
    row = await db_session.get(Arena, club_one["arena"]["id"])
    row.starts_at = datetime.now(UTC) - timedelta(seconds=1)
    await db_session.commit()
    late = client.post(f"{API}/{club_one['id']}/cancel", headers=auth(token_user_1))
    assert late.json()["detail"]["code"] == "event_cancel_closed"



def test_the_arena_page_names_its_custom_tournament(client, token_user_1):
    event = _announce(client, token_user_1)
    assert client.get(f"/api/v1/arenas/{event['arena']['id']}").json()["event_id"] == event["id"]


def test_the_site_config_tells_the_menu_whether_tournaments_by_players_are_on(client, monkeypatch):
    assert client.get("/api/v1/beta/config").json()["custom_events"] is True       # the autouse fixture switches it on
    monkeypatch.setattr(settings, "CUSTOM_EVENTS_ENABLED", False)
    assert client.get("/api/v1/beta/config").json()["custom_events"] is False
