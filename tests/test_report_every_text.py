"""
A report on every channel where players write for others (task 46.2, S-8 of the consistency review): a club's name
and description, a club homework, a team name (POST /moderation/reports/text with "club:", "homework:", "team:") and a
study room message (POST /moderation/reports with study_code). The text is copied into the request; only what the
reporter can see is reportable; a moderator's hide replaces a club or team name with the neutral "#<id>" that a player
cannot choose, clears the club description and erases the homework (it still counts toward the club's day, task
39.248); a study message is verified against the room.
"""

from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select

from src.core.security import create_user_token
from src.models.club import Club, ClubAssignment
from src.models.moderation import Report
from src.models.team import Team
from src.models.user import User
from src.services import moderation
from tests.moderators import ACTING_MODERATOR

MOD = "/api/v1/moderation"
CLUBS = "/api/v1/clubs"
TEAMS = "/api/v1/teams"
STUDY = "/api/v1/study"


def auth(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture
async def moderator(db_session):
    user = User(username="mod", hashed_password="x", **ACTING_MODERATOR)
    db_session.add(user)
    await db_session.commit()
    return create_user_token(user)


@pytest.fixture
async def outsider(db_session):
    user = User(username="player3", hashed_password="x", created_at=datetime.now(UTC) - timedelta(days=30))
    db_session.add(user)
    await db_session.commit()
    return create_user_token(user)


@pytest.fixture(autouse=True)
async def veterans(db_session, test_user_1, test_user_2):
    """Old accounts, so newcomer quotas do not interfere."""
    for user in (test_user_1, test_user_2):
        user.created_at = datetime.now(UTC) - timedelta(days=30)
    await db_session.commit()


def _report_text(client, token: str, subject: str):
    return client.post(f"{MOD}/reports/text", json={"subject": subject, "reason": "abuse"}, headers=auth(token))


def _hide_first(client, moderator: str) -> None:
    [item] = client.get(f"{MOD}/queue", headers=auth(moderator)).json()["reports"]
    resolved = client.post(f"{MOD}/reports/{item['id']}/resolve", json={"action": "hide"}, headers=auth(moderator))
    assert resolved.status_code == 200, resolved.text


async def test_club_text_report_and_hide(client, db_session, token_user_1, token_user_2, outsider, moderator):
    club = client.post(CLUBS, json={"name": "Rude name", "about": "Rude words"}, headers=auth(token_user_1)).json()
    subject = f"club:{club['id']}"
    assert _report_text(client, token_user_1, subject).json()["detail"]["code"] == "report_self"
    # An unlisted club is seen only by its members: a stranger cannot report what they cannot see.
    assert _report_text(client, outsider, subject).status_code == 404
    client.post(f"{CLUBS}/join", json={"code": club["invite_code"]}, headers=auth(token_user_2))
    created = _report_text(client, token_user_2, subject)
    assert created.status_code == 201, created.text
    report = await db_session.scalar(select(Report).where(Report.id == created.json()["id"]))
    assert (report.kind, report.message_text) == ("content", "Rude name\nRude words")

    _hide_first(client, moderator)
    row = await db_session.scalar(select(Club).where(Club.id == club["id"]).execution_options(populate_existing=True))
    assert (row.name, row.about) == (f"{moderation.HIDDEN_NAME_PREFIX}{club['id']}", "")


async def test_listed_club_is_reportable_by_anyone(client, db_session, token_user_1, outsider):
    club = client.post(CLUBS, json={"name": "Open club", "about": ""}, headers=auth(token_user_1)).json()
    row = await db_session.get(Club, club["id"])
    row.listed = True
    await db_session.commit()
    assert _report_text(client, outsider, f"club:{club['id']}").status_code == 201


async def test_homework_report_and_hide(client, db_session, token_user_1, token_user_2, outsider, moderator):
    club = client.post(CLUBS, json={"name": "Kyiv juniors", "about": ""}, headers=auth(token_user_1)).json()
    client.post(f"{CLUBS}/join", json={"code": club["invite_code"]}, headers=auth(token_user_2))
    homework = client.post(f"{CLUBS}/{club['id']}/assignments", headers=auth(token_user_1), json={
        "title": "Pins", "note": "Bad note", "items": [{"kind": "lesson", "id": "tactics-pin"}]}).json()
    subject = f"homework:{homework['id']}"
    assert _report_text(client, outsider, subject).status_code == 404
    created = _report_text(client, token_user_2, subject)
    assert created.status_code == 201, created.text
    report = await db_session.scalar(select(Report).where(Report.id == created.json()["id"]))
    assert report.message_text == "Pins\nBad note"
    _hide_first(client, moderator)
    # Erased, not deleted (task 39.248): a hide must not give the coach a notification slot back.
    row = await db_session.scalar(select(ClubAssignment).where(ClubAssignment.id == homework["id"])
                                  .execution_options(populate_existing=True))
    assert row.deleted_at is not None and (row.title, row.note, row.items) == ("", "", [])
    assert _report_text(client, token_user_2, subject).status_code == 404   # nothing left to judge


async def test_team_name_report_hide_and_reserved_prefix(client, db_session, token_user_1, outsider, moderator):
    team = client.post(TEAMS, json={"name": "Rude team"}, headers=auth(token_user_1)).json()
    created = _report_text(client, outsider, f"team:{team['id']}")
    assert created.status_code == 201, created.text
    _hide_first(client, moderator)
    row = await db_session.scalar(select(Team).where(Team.id == team["id"]).execution_options(populate_existing=True))
    assert row.name == f"{moderation.HIDDEN_NAME_PREFIX}{team['id']}"
    # A player cannot take the form of a hidden name, so "#<id>" stays unique and never passes for a chosen one.
    taken = client.post(TEAMS, json={"name": "#12 kings"}, headers=auth(outsider))
    assert taken.json()["detail"]["code"] == "name_reserved"
    club = client.post(CLUBS, json={"name": "#1 club", "about": ""}, headers=auth(outsider))
    assert club.json()["detail"]["code"] == "name_reserved"


async def test_study_room_message_report_is_verified(client, db_session, token_user_1, token_user_2):
    code = client.post(STUDY, headers=auth(token_user_1)).json()["code"]
    client.post(f"{STUDY}/{code}/chat", json={"text": "  rude   words "}, headers=auth(token_user_2))
    said = client.post(f"{MOD}/reports", headers=auth(token_user_1), json={
        "target": "player2", "kind": "message", "reason": "abuse", "message_text": "rude words", "study_code": code})
    assert said.status_code == 201, said.text
    report = await db_session.scalar(select(Report).where(Report.id == said.json()["id"]))
    assert (report.message_verified, report.context) == (True, f"{moderation.STUDY_CONTEXT}{code}")


async def test_study_room_report_of_words_never_said_is_unverified(client, db_session, token_user_1, token_user_2):
    code = client.post(STUDY, headers=auth(token_user_1)).json()["code"]
    made_up = client.post(f"{MOD}/reports", headers=auth(token_user_2), json={
        "target": "player1", "kind": "message", "reason": "abuse", "message_text": "never said", "study_code": code})
    assert made_up.status_code == 201, made_up.text
    report = await db_session.scalar(select(Report).where(Report.id == made_up.json()["id"]))
    assert report.message_verified is False
    bad_code = client.post(f"{MOD}/reports", headers=auth(token_user_2), json={
        "target": "player1", "kind": "message", "reason": "spam", "message_text": "x", "study_code": "../etc"})
    assert bad_code.status_code == 422
