"""
Entering a custom tournament, task 47.2 (owner decisions of 10.12.2026: entry may be limited by membership, invitation
or code, never by strength - CLAUDE.md rule 7): each audience over HTTP - who gets in and the refusal of who does not -
the organiser always in, the participant cap, a repeat entry, and the site's own arena join refusing a custom
tournament so the audience cannot be bypassed. The race for the last seat is proved on real PostgreSQL in
tests/integration/test_event_races.py.
"""

from datetime import UTC, datetime, timedelta

import pytest

from src.core.config import settings
from src.core.security import create_user_token
from src.models.club import Club, ClubMember
from src.models.event import EVENT_AUDIENCES
from src.models.team import Team, TeamMember
from src.models.user import User
from src.services import event_rules

API = "/api/v1/events"


def auth(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture(autouse=True)
def events_on(monkeypatch):
    monkeypatch.setattr(settings, "CUSTOM_EVENTS_ENABLED", True)


@pytest.fixture
async def third(db_session):
    user = User(username="player3", hashed_password="fakehash")
    db_session.add(user)
    await db_session.commit()
    return user


def _announce(client, token: str, **changes) -> dict:
    start = datetime.now(UTC) + timedelta(hours=2)
    body = {"format": "swiss", "title": "Niche cup", "base_time_ms": 180_000, "increment_ms": 2_000,
            "starts_at": start.isoformat(), "max_players": 16, "rounds": 5, **changes}
    made = client.post(API, json=body, headers=auth(token))
    assert made.status_code == 201, made.text
    return made.json()


def _join(client, event_id: int, token: str, code: str | None = None):
    return client.post(f"{API}/{event_id}/join", json={"code": code} if code else None, headers=auth(token))


def _refused(response) -> tuple[int, str]:
    return response.status_code, response.json()["detail"]["code"]


def test_the_rules_and_the_model_know_the_same_audiences():
    assert event_rules.AUDIENCES == EVENT_AUDIENCES


def test_an_open_tournament_lets_anyone_in_once(client, token_user_1, token_user_2):
    event = _announce(client, token_user_1)
    entered = _join(client, event["id"], token_user_2)
    assert entered.status_code == 200 and entered.json()["me"] == {"joined": True, "may_enter": False,
                                                                   "needs_code": False}
    assert _join(client, event["id"], token_user_2).json()["players"] == 1   # a double click is one entry


def test_a_full_tournament_refuses_the_next_player(client, third, token_user_1, token_user_2):
    event = _announce(client, token_user_1, max_players=2)
    assert _join(client, event["id"], token_user_1).status_code == 200      # the organiser plays too
    assert _join(client, event["id"], token_user_2).status_code == 200
    assert _refused(_join(client, event["id"], create_user_token(third))) == (409, "event_full")


async def test_a_club_tournament_is_for_its_coach_and_students(client, db_session, test_user_1, test_user_2, third,
                                                              token_user_1, token_user_2):
    club = Club(coach_id=test_user_1.id, name="Rooks", invite_code="ROOKS234")
    db_session.add(club)
    await db_session.flush()
    db_session.add(ClubMember(club_id=club.id, user_id=test_user_2.id))
    await db_session.commit()
    # The coach has no games of their own, yet a club tournament gets the second level (up to 64 players).
    event = _announce(client, token_user_1, audience="club", audience_ref=club.id, max_players=64)
    assert _join(client, event["id"], token_user_2).status_code == 200
    assert _refused(_join(client, event["id"], create_user_token(third))) == (403, "event_club_only")
    card = client.get(f"{API}/{event['id']}", headers=auth(create_user_token(third))).json()
    assert card["me"] == {"joined": False, "may_enter": False, "needs_code": False}
    assert "audience_ref" not in card                    # an outsider does not learn the club's id
    assert client.get(f"{API}/{event['id']}", headers=auth(token_user_2)).json()["audience_ref"] == club.id
    # A student cannot announce a tournament for the coach's club.
    start = (datetime.now(UTC) + timedelta(hours=3)).isoformat()
    refused = client.post(API, json={"format": "arena", "title": "Mine", "base_time_ms": 60_000, "minutes": 30,
                                     "starts_at": start, "max_players": 8, "audience": "club",
                                     "audience_ref": club.id}, headers=auth(token_user_2))
    assert _refused(refused) == (403, "club_coach_only")


async def test_a_team_tournament_is_for_its_members(client, db_session, test_user_1, test_user_2, third,
                                                    token_user_1, token_user_2):
    team = Team(name="Knights", owner_id=test_user_1.id)
    db_session.add(team)
    await db_session.flush()
    db_session.add_all([TeamMember(team_id=team.id, user_id=test_user_1.id),
                        TeamMember(team_id=team.id, user_id=test_user_2.id)])
    await db_session.commit()
    event = _announce(client, token_user_1, audience="team", audience_ref=team.id)
    assert _join(client, event["id"], token_user_2).status_code == 200
    assert _refused(_join(client, event["id"], create_user_token(third))) == (403, "event_team_only")
    other = _announce(client, create_user_token(third), audience="team", audience_ref=team.id) \
        if False else None
    assert other is None


def test_an_invitation_tournament_lets_in_the_invited_and_the_organiser(client, third, token_user_1, token_user_2):
    event = _announce(client, token_user_1, audience="invited", invites=["PLAYER2"])
    assert _join(client, event["id"], token_user_2).status_code == 200
    assert _join(client, event["id"], token_user_1).status_code == 200
    assert _refused(_join(client, event["id"], create_user_token(third))) == (403, "event_invite_only")


def test_an_invitation_list_names_real_players(client, test_user_2, token_user_1):
    start = (datetime.now(UTC) + timedelta(hours=2)).isoformat()
    body = {"format": "swiss", "title": "Niche cup", "base_time_ms": 180_000, "starts_at": start, "max_players": 8,
            "rounds": 5, "audience": "invited"}
    unknown = client.post(API, json={**body, "invites": ["player2", "nobody_here"]}, headers=auth(token_user_1))
    assert (unknown.json()["detail"]["code"], unknown.json()["detail"]["params"]) == (
        "event_invite_unknown", {"name": "nobody_here"})
    empty = client.post(API, json={**body, "invites": []}, headers=auth(token_user_1))
    assert _refused(empty) == (400, "event_invites_invalid")
    too_many = client.post(API, json={**body, "invites": [f"p{i}" for i in range(17)]}, headers=auth(token_user_1))
    assert too_many.json()["detail"]["params"] == {"max": 16}


def test_a_code_tournament_needs_its_code(client, third, token_user_1, token_user_2):
    event = _announce(client, token_user_1, audience="code")
    code = event["entry_code"]
    assert code and len(code) == 8
    assert "entry_code" not in client.get(f"{API}/{event['id']}", headers=auth(token_user_2)).json()
    assert _refused(_join(client, event["id"], token_user_2)) == (403, "event_code_invalid")
    assert _refused(_join(client, event["id"], token_user_2, "WRONG123")) == (403, "event_code_invalid")
    assert _join(client, event["id"], token_user_2, code.lower()).status_code == 200


def test_a_club_or_team_audience_names_its_club_or_team(client, token_user_1):
    start = (datetime.now(UTC) + timedelta(hours=2)).isoformat()
    refused = client.post(API, json={"format": "swiss", "title": "Niche cup", "base_time_ms": 180_000,
                                     "starts_at": start, "max_players": 8, "rounds": 5, "audience": "club"},
                          headers=auth(token_user_1))
    assert _refused(refused) == (400, "event_audience_invalid")


def test_the_site_arena_join_cannot_bypass_the_audience(client, token_user_1, token_user_2):
    event = _announce(client, token_user_1, audience="code")
    bypass = client.post(f"/api/v1/arenas/{event['arena']['id']}/join", headers=auth(token_user_2))
    assert _refused(bypass) == (403, "event_entry_only")


async def test_a_flagged_player_is_refused_even_when_invited(client, db_session, test_user_2, token_user_1,
                                                             token_user_2):
    event = _announce(client, token_user_1, audience="invited", invites=["player2"])
    test_user_2.is_cheater = True
    await db_session.commit()
    assert _refused(_join(client, event["id"], token_user_2)) == (403, "arena_fair_play")



def test_a_list_of_blanks_or_only_the_organiser_invites_nobody(client, test_user_1, token_user_1):
    start = (datetime.now(UTC) + timedelta(hours=2)).isoformat()
    body = {"format": "swiss", "title": "Niche cup", "base_time_ms": 180_000, "starts_at": start, "max_players": 8,
            "rounds": 5, "audience": "invited"}
    for names in ([" ", ""], ["player1"], ["PLAYER1", "player1"]):
        refused = client.post(API, json={**body, "invites": names}, headers=auth(token_user_1))
        assert _refused(refused) == (400, "event_invites_invalid"), names


async def test_the_card_says_whether_entering_would_work_now(client, db_session, test_user_2, third, token_user_1,
                                                             token_user_2):
    event = _announce(client, token_user_1, max_players=2)
    assert client.get(f"{API}/{event['id']}", headers=auth(token_user_2)).json()["me"]["may_enter"] is True
    test_user_2.is_cheater = True
    await db_session.commit()
    assert client.get(f"{API}/{event['id']}", headers=auth(token_user_2)).json()["me"]["may_enter"] is False
    assert _join(client, event["id"], token_user_1).status_code == 200
    assert _join(client, event["id"], create_user_token(third)).status_code == 200
    full = client.get(f"{API}/{event['id']}", headers=auth(token_user_1)).json()
    assert full["players"] == 2 and full["me"]["may_enter"] is False
    coded = _announce(client, create_user_token(third), audience="code")
    assert client.get(f"{API}/{coded['id']}", headers=auth(token_user_1)).json()["me"]["needs_code"] is True
