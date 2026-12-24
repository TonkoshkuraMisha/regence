"""
A child does not lead a club or create a team (task 39.162, cold audit 24.12.2026; owner decision 9.1: a child is closed
to strangers), through the HTTP routes of src/api/clubs.py and src/api/teams.py:
- a player in kid mode opening a club, changing a club's name or description and giving homework are refused with
  club_kid_mode (403), creating a team with team_kid_mode (403); joining an adult's team stays open to a child;
- a coach whose kid mode was turned on after the club was opened is a child too: the club leaves the catalogue (a
  guest's and a player's), has no public page and cannot be joined from it (club_not_found), not even by a player the
  child follows; a card shows a viewer the child does not follow - the club's own students included - neither the
  coach's name (coach_hidden) nor the description, and the club page shows such a student the homework's exercises
  without its title and note (text_hidden), while a player the child follows and the coach see all of it; the invite
  code lets in only a player the child follows (club_join_closed);
- turning kid mode off brings the listing back: nothing was deleted.
"""

import datetime as dt

from sqlalchemy import func, select

from src.core.security import create_user_token
from src.models.club import Club, ClubAssignment
from src.models.social import Follow, Notification
from src.models.team import Team
from src.models.user import User

API = "/api/v1/clubs"
TEAMS = "/api/v1/teams"
ABOUT = "Tuesdays at school 5, call 0501234567"
NOTE = "My number is 0501234567"


def _auth(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


async def _player(db_session, name: str) -> tuple[User, str]:
    user = User(username=name, hashed_password="x")
    db_session.add(user)
    await db_session.commit()
    return user, create_user_token(user)


def _listed_club(client, token: str) -> dict:
    """An adult coach's club with a description, listed in the catalogue."""
    club = client.post(API, json={"name": "Kyiv juniors", "about": ABOUT}, headers=_auth(token)).json()
    listed = client.patch(f"{API}/{club['id']}", json={"name": "Kyiv juniors", "about": ABOUT, "listed": True},
                          headers=_auth(token))
    assert listed.status_code == 200, listed.text
    return listed.json()


def _refused(response, status: int, code: str) -> bool:
    return response.status_code == status and response.json()["detail"]["code"] == code


async def test_a_child_neither_opens_a_club_nor_creates_a_team(client, db_session, test_user_1, token_user_1,
                                                              token_user_2):
    test_user_1.kid_mode = True
    await db_session.commit()

    opened = client.post(API, json={"name": "My club", "about": ABOUT}, headers=_auth(token_user_1))
    assert _refused(opened, 403, "club_kid_mode")
    assert await db_session.scalar(select(func.count()).select_from(Club)) == 0

    team = client.post(TEAMS, json={"name": "Little rooks"}, headers=_auth(token_user_1))
    assert _refused(team, 403, "team_kid_mode")
    assert await db_session.scalar(select(func.count()).select_from(Team)) == 0

    # Playing in a team is open to a child: only the free-text name is closed.
    adults = client.post(TEAMS, json={"name": "Grown rooks"}, headers=_auth(token_user_2))
    assert adults.status_code == 201, adults.text
    joined = client.post(f"{TEAMS}/{adults.json()['id']}/join", headers=_auth(token_user_1))
    assert joined.status_code == 200, joined.text


async def test_a_coach_put_in_kid_mode_neither_edits_the_club_nor_gives_homework(client, db_session, test_user_1,
                                                                                token_user_1, token_user_2):
    club = _listed_club(client, token_user_1)
    code = club["invite_code"]
    assert client.post(f"{API}/join", json={"code": code}, headers=_auth(token_user_2)).status_code == 200
    test_user_1.kid_mode = True
    await db_session.commit()

    renamed = client.patch(f"{API}/{club['id']}", json={"name": "Renamed", "about": "my phone"},
                           headers=_auth(token_user_1))
    assert _refused(renamed, 403, "club_kid_mode")
    due = (dt.datetime.now(dt.UTC) + dt.timedelta(days=3)).isoformat()
    homework = client.post(f"{API}/{club['id']}/assignments", headers=_auth(token_user_1), json={
        "title": "Write to me", "note": "my phone", "due_at": due, "items": [{"kind": "theme", "id": "pin"}]})
    assert _refused(homework, 403, "club_kid_mode")

    row = await db_session.get(Club, club["id"])
    await db_session.refresh(row)
    assert (row.name, row.about) == ("Kyiv juniors", ABOUT)
    assert await db_session.scalar(select(func.count()).select_from(ClubAssignment)) == 0
    kinds = (await db_session.execute(select(Notification.kind))).scalars().all()
    assert "club_assignment" not in kinds


async def test_a_child_coachs_club_leaves_the_catalogue_and_its_public_page(client, db_session, test_user_1,
                                                                           token_user_1, test_user_2, token_user_2):
    club = _listed_club(client, token_user_1)
    assert [c["id"] for c in client.get(f"{API}/catalog").json()["clubs"]] == [club["id"]]

    test_user_1.kid_mode = True
    await db_session.commit()
    assert client.get(f"{API}/catalog").json()["clubs"] == []
    assert client.get(f"{API}/catalog", headers=_auth(token_user_2)).json()["clubs"] == []
    assert _refused(client.get(f"{API}/{club['id']}"), 404, "club_not_found")
    page = client.get(f"{API}/{club['id']}", headers=_auth(token_user_2))
    assert _refused(page, 404, "club_not_found") and "player1" not in page.text and ABOUT not in page.text
    assert _refused(client.post(f"{API}/{club['id']}/join", headers=_auth(token_user_2)), 404, "club_not_found")
    # No public page for anyone: a player the child follows joins by the invite code, not from the catalogue.
    db_session.add(Follow(follower_id=test_user_1.id, followee_id=test_user_2.id))
    await db_session.commit()
    assert _refused(client.get(f"{API}/{club['id']}", headers=_auth(token_user_2)), 404, "club_not_found")
    assert _refused(client.post(f"{API}/{club['id']}/join", headers=_auth(token_user_2)), 404, "club_not_found")

    # Nothing was deleted: the mode turned off, the club is listed again as the coach left it.
    test_user_1.kid_mode = False
    await db_session.commit()
    assert [c["coach"] for c in client.get(f"{API}/catalog").json()["clubs"]] == ["player1"]


async def test_a_child_coach_is_hidden_from_the_players_the_child_does_not_follow(client, db_session, test_user_1,
                                                                                  token_user_1, test_user_2,
                                                                                  token_user_2):
    club = _listed_club(client, token_user_1)
    code = club["invite_code"]
    chosen, chosen_token = await _player(db_session, "chosen")
    stranger, stranger_token = await _player(db_session, "stranger")
    friend, friend_token = await _player(db_session, "friend")
    for token in (token_user_2, chosen_token):
        assert client.post(f"{API}/join", json={"code": code}, headers=_auth(token)).status_code == 200
    due = (dt.datetime.now(dt.UTC) + dt.timedelta(days=3)).isoformat()
    homework = client.post(f"{API}/{club['id']}/assignments", headers=_auth(token_user_1), json={
        "title": "Call me tonight", "note": NOTE, "due_at": due, "items": [{"kind": "theme", "id": "pin"}]})
    assert homework.status_code == 201, homework.text
    # The coach follows "chosen" and "friend", not player2 or "stranger"; then kid mode is turned on.
    db_session.add_all([Follow(follower_id=test_user_1.id, followee_id=chosen.id),
                        Follow(follower_id=test_user_1.id, followee_id=friend.id)])
    test_user_1.kid_mode = True
    await db_session.commit()

    # A student the child does not follow: no name, no description, the mark for "Hidden player".
    seen = client.get(f"{API}/{club['id']}", headers=_auth(token_user_2))
    card = seen.json()
    assert card["coach"] is None and card["coach_hidden"] is True and card["about"] == ""
    assert "player1" not in seen.text and ABOUT not in seen.text
    # The homework: its exercises, not the child's words.
    [task] = card["assignments"]
    assert (task["title"], task["note"], task["text_hidden"]) == ("", "", True)
    assert task["items"] == [{"kind": "theme", "id": "pin"}] and task["due_at"] is not None
    assert "Call me" not in seen.text and NOTE not in seen.text
    mine = client.get(API, headers=_auth(token_user_2)).json()["joined"][0]
    assert mine["coach"] is None and mine["coach_hidden"] is True and mine["about"] == ""
    # A student the child follows and the coach see both.
    for token in (chosen_token, token_user_1):
        own = client.get(f"{API}/{club['id']}", headers=_auth(token)).json()
        assert own["coach"] == "player1" and own["about"] == ABOUT and "coach_hidden" not in own
        assert (own["assignments"][0]["title"], own["assignments"][0]["note"]) == ("Call me tonight", NOTE)
        assert "text_hidden" not in own["assignments"][0]

    # The invite code is the child's own invitation: a stranger sees an anonymous card and is not let in...
    preview = client.get(f"{API}/join/{code}", headers=_auth(stranger_token))
    assert preview.json()["coach"] is None and "player1" not in preview.text and ABOUT not in preview.text
    assert _refused(client.post(f"{API}/join", json={"code": code}, headers=_auth(stranger_token)),
                    403, "club_join_closed")
    # ...a player the child follows is.
    friend_join = client.post(f"{API}/join", json={"code": code}, headers=_auth(friend_token))
    assert friend_join.status_code == 200 and friend_join.json()["coach"] == "player1"
