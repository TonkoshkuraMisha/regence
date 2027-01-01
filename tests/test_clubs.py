"""
Coaching clubs (task 25.3, src/services/clubs.py) through the HTTP routes: the coach opens a club, a student joins with
the invite code and the coach is told, a homework reaches the students as a notification, the coach's progress table
shows the students' course facts and recent games, and the club stays hidden from outsiders. Refusals: a student acting
as the coach, joining one's own club, a replaced code, a block, the club limit, a past due date. The account export
and deletion handle the club rows.
"""

import datetime as dt

from sqlalchemy import select

from src.core.security import create_user_token
from src.models.club import Club, ClubMember
from src.models.lesson import LessonProgress
from src.models.social import Block, Notification
from src.models.user import User
from src.services import account, club_rules
from src.services import clubs as clubs_service

API = "/api/v1/clubs"


def _auth(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


async def _third(db_session) -> tuple[User, str]:
    user = User(username="player3", hashed_password="x")
    db_session.add(user)
    await db_session.commit()
    return user, create_user_token(user)


def _club(client, token: str, name: str = "Kyiv juniors") -> dict:
    response = client.post(API, json={"name": name, "about": "Tuesdays and Thursdays"}, headers=_auth(token))
    assert response.status_code == 201, response.text
    return response.json()


async def test_coach_student_homework_and_progress(client, token_user_1, token_user_2, test_user_2, db_session):
    club = _club(client, token_user_1)
    assert club["is_coach"] and club["students"] == 0 and len(club["invite_code"]) == club_rules.CODE_LENGTH

    code = club["invite_code"].lower()
    preview = client.get(f"{API}/join/{code}", headers=_auth(token_user_2)).json()
    assert preview["name"] == "Kyiv juniors" and preview["coach"] == "player1" and not preview["joined"]
    joined = client.post(f"{API}/join", json={"code": code}, headers=_auth(token_user_2)).json()
    assert joined["members"] == ["player2"] and not joined["is_coach"] and "invite_code" not in joined
    kinds = (await db_session.execute(select(Notification.kind))).scalars().all()
    assert "club_joined" in kinds

    due = (dt.datetime.now(dt.UTC) + dt.timedelta(days=3)).isoformat()
    homework = client.post(f"{API}/{club['id']}/assignments", headers=_auth(token_user_1), json={
        "title": "Pins", "note": "Two lessons", "due_at": due,
        "items": [{"kind": "lesson", "id": "tactics-pin"}, {"kind": "theme", "id": "pin"}]})
    assert homework.status_code == 201, homework.text
    student_view = client.get(f"{API}/{club['id']}", headers=_auth(token_user_2)).json()
    assert [a["title"] for a in student_view["assignments"]] == ["Pins"]
    note = (await db_session.execute(select(Notification).where(Notification.kind == "club_assignment"))).scalar_one()
    assert note.user_id == test_user_2.id and note.payload["title"] == "Pins"

    db_session.add(LessonProgress(user_id=test_user_2.id, lesson_id="tactics-pin",
                                  completed_at=dt.datetime.now(dt.UTC)))
    await db_session.commit()
    table = client.get(f"{API}/{club['id']}/progress", headers=_auth(token_user_1)).json()
    row = table["students"][0]
    assert row["username"] == "player2" and row["facts"]["lessons"] == ["tactics-pin"]
    assert row["games_recent"] == 0 and table["active_days"] == 30

    mine = client.get(API, headers=_auth(token_user_2)).json()
    assert [c["name"] for c in mine["joined"]] == ["Kyiv juniors"] and mine["coached"] == []


async def test_a_member_who_blocked_the_coach_still_gets_the_homework(client, token_user_1, token_user_2, test_user_1,
                                                                    test_user_2, db_session):
    """Club membership is a channel a block does not close (owner decision 16.12.2026): leaving the club stops it."""
    club = _club(client, token_user_1)
    joined = client.post(f"{API}/join", json={"code": club["invite_code"]}, headers=_auth(token_user_2))
    assert joined.status_code == 200, joined.text
    db_session.add(Block(blocker_id=test_user_2.id, blocked_id=test_user_1.id))
    await db_session.commit()

    due = (dt.datetime.now(dt.UTC) + dt.timedelta(days=3)).isoformat()
    homework = client.post(f"{API}/{club['id']}/assignments", headers=_auth(token_user_1), json={
        "title": "Forks", "due_at": due, "items": [{"kind": "theme", "id": "fork"}]})
    assert homework.status_code == 201, homework.text
    note = (await db_session.execute(select(Notification).where(Notification.kind == "club_assignment"))).scalar_one()
    assert note.user_id == test_user_2.id and note.payload["title"] == "Forks"


async def test_a_student_cannot_act_as_the_coach(client, token_user_1, token_user_2, db_session):
    club = _club(client, token_user_1)
    client.post(f"{API}/join", json={"code": club["invite_code"]}, headers=_auth(token_user_2))
    assert client.get(f"{API}/{club['id']}/progress", headers=_auth(token_user_2)).status_code == 403
    response = client.post(f"{API}/{club['id']}/assignments", headers=_auth(token_user_2),
                           json={"title": "x", "items": [{"kind": "lesson", "id": "tactics-pin"}]})
    assert response.json()["detail"]["code"] == "club_coach_only"


async def test_outsiders_do_not_see_the_club(client, token_user_1, db_session):
    club = _club(client, token_user_1)
    _, outsider = await _third(db_session)
    response = client.get(f"{API}/{club['id']}", headers=_auth(outsider))
    assert response.status_code == 404 and response.json()["detail"]["code"] == "club_not_found"


async def test_join_refusals(client, token_user_1, token_user_2, test_user_1, test_user_2, db_session):
    club = _club(client, token_user_1)
    own = client.post(f"{API}/join", json={"code": club["invite_code"]}, headers=_auth(token_user_1))
    assert own.json()["detail"]["code"] == "own_club"

    db_session.add(Block(blocker_id=test_user_1.id, blocked_id=test_user_2.id))
    await db_session.commit()
    blocked = client.post(f"{API}/join", json={"code": club["invite_code"]}, headers=_auth(token_user_2))
    # The coach blocked the player: joining is closed, in the club's own words that do not reveal the block (46.8).
    assert blocked.status_code == 403 and blocked.json()["detail"]["code"] == "club_join_closed"

    renewed = client.post(f"{API}/{club['id']}/code", headers=_auth(token_user_1)).json()
    assert renewed["invite_code"] != club["invite_code"]
    stale = client.get(f"{API}/join/{club['invite_code']}", headers=_auth(token_user_2))
    assert stale.status_code == 404 and stale.json()["detail"]["code"] == "club_code_invalid"


async def test_leave_remove_and_disband(client, token_user_1, token_user_2, db_session):
    club = _club(client, token_user_1)
    third, third_token = await _third(db_session)
    for token in (token_user_2, third_token):
        client.post(f"{API}/join", json={"code": club["invite_code"]}, headers=_auth(token))
    assert client.delete(f"{API}/{club['id']}/membership", headers=_auth(token_user_2)).status_code == 204
    removed = client.delete(f"{API}/{club['id']}/members/Player3", headers=_auth(token_user_1)).json()
    assert removed["members"] == []
    assert client.delete(f"{API}/{club['id']}", headers=_auth(token_user_1)).status_code == 204
    assert (await db_session.execute(select(Club))).scalars().all() == []


async def test_limits_and_bad_homework(client, token_user_1, db_session):
    for index in range(club_rules.MAX_CLUBS_COACHED):
        club = _club(client, token_user_1, f"Club {index}")
    extra = client.post(API, json={"name": "One more"}, headers=_auth(token_user_1))
    assert extra.status_code == 409 and extra.json()["detail"]["code"] == "club_limit"

    past = (dt.datetime.now(dt.UTC) - dt.timedelta(hours=1)).isoformat()
    late = client.post(f"{API}/{club['id']}/assignments", headers=_auth(token_user_1),
                       json={"title": "Late", "due_at": past, "items": [{"kind": "theme", "id": "fork"}]})
    assert late.status_code == 400 and late.json()["detail"]["code"] == "club_due_past"
    # Task 39.242: a date without a timezone is taken as UTC instead of a 500 (naive against the aware clock).
    naive_past = (dt.datetime.now(dt.UTC) - dt.timedelta(hours=1)).replace(tzinfo=None).isoformat()
    naive_late = client.post(f"{API}/{club['id']}/assignments", headers=_auth(token_user_1),
                             json={"title": "Late", "due_at": naive_past, "items": [{"kind": "theme", "id": "fork"}]})
    assert naive_late.status_code == 400 and naive_late.json()["detail"]["code"] == "club_due_past"
    naive_future = (dt.datetime.now(dt.UTC) + dt.timedelta(days=2)).replace(tzinfo=None, microsecond=0)
    given = client.post(f"{API}/{club['id']}/assignments", headers=_auth(token_user_1),
                        json={"title": "Next week", "due_at": naive_future.isoformat(),
                              "items": [{"kind": "theme", "id": "fork"}]})
    assert given.status_code in (200, 201), given.text
    assert dt.datetime.fromisoformat(given.json()["due_at"]) == naive_future.replace(tzinfo=dt.UTC)



async def test_homeworks_are_capped_per_club_and_day(client, token_user_1, monkeypatch):
    """Task 39.245: each homework notifies every student, so a club gets at most ASSIGNMENTS_PER_DAY in a day."""
    monkeypatch.setattr(club_rules, "ASSIGNMENTS_PER_DAY", 2)
    club = _club(client, token_user_1)
    other = _club(client, token_user_1, "Second club")
    homework = {"title": "Forks", "items": [{"kind": "theme", "id": "fork"}]}
    for _ in range(2):
        assert client.post(f"{API}/{club['id']}/assignments", json=homework, headers=_auth(token_user_1)).status_code == 201
    third = client.post(f"{API}/{club['id']}/assignments", json=homework, headers=_auth(token_user_1))
    assert third.status_code == 409
    assert third.json()["detail"]["code"] == "club_assignments_daily" and third.json()["detail"]["params"] == {"max": 2}
    assert client.post(f"{API}/{other['id']}/assignments", json=homework,
                       headers=_auth(token_user_1)).status_code == 201          # the cap is per club
    # A day later the window has moved on.
    monkeypatch.setattr(clubs_service, "_now", lambda: dt.datetime.now(dt.UTC) + dt.timedelta(days=1, minutes=1))
    assert client.post(f"{API}/{club['id']}/assignments", json=homework, headers=_auth(token_user_1)).status_code == 201
    unknown = client.post(f"{API}/{club['id']}/assignments", headers=_auth(token_user_1),
                          json={"title": "Odd", "items": [{"kind": "theme", "id": "not_a_theme"}]})
    assert unknown.json()["detail"]["code"] == "club_assignment_invalid"


async def test_a_deleted_homework_still_counts_toward_the_day_and_its_text_goes(client, token_user_1, monkeypatch,
                                                                              db_session):
    """
    Task 39.248 (cold audit 01.01.2027): a real delete took a homework out of the count, so a create-delete loop
    notified every student without end. A deleted homework counts for the day; its text goes at once, it leaves every
    list, a second delete is not found, and its emptied row is purged once outside the window.
    """
    from sqlalchemy import select

    from src.models.club import ClubAssignment

    monkeypatch.setattr(club_rules, "ASSIGNMENTS_PER_DAY", 2)
    club = _club(client, token_user_1)
    homework = {"title": "Forks", "note": "Secret note", "items": [{"kind": "theme", "id": "fork"}]}
    url = f"{API}/{club['id']}/assignments"
    for _ in range(2):
        given = client.post(url, json=homework, headers=_auth(token_user_1))
        assert given.status_code == 201
        assert client.delete(f"{url}/{given.json()['id']}", headers=_auth(token_user_1)).status_code == 204
    third = client.post(url, json=homework, headers=_auth(token_user_1))
    assert third.status_code == 409 and third.json()["detail"]["code"] == "club_assignments_daily"
    assert client.get(f"{API}/{club['id']}", headers=_auth(token_user_1)).json()["assignments"] == []
    assert client.delete(f"{url}/{given.json()['id']}", headers=_auth(token_user_1)).json()["detail"]["code"] == \
        "club_assignment_not_found"
    rows = (await db_session.execute(select(ClubAssignment).where(ClubAssignment.club_id == club["id"]))).scalars().all()
    assert len(rows) == 2 and all(r.deleted_at is not None and (r.title, r.note, r.items) == ("", "", []) for r in rows)

    # A day later: a new homework is allowed, and deleting it purges the emptied rows now outside the window.
    monkeypatch.setattr(clubs_service, "_now", lambda: dt.datetime.now(dt.UTC) + dt.timedelta(days=1, minutes=1))
    fresh = client.post(url, json=homework, headers=_auth(token_user_1))
    assert fresh.status_code == 201
    assert client.delete(f"{url}/{fresh.json()['id']}", headers=_auth(token_user_1)).status_code == 204
    db_session.expire_all()
    left = (await db_session.execute(select(ClubAssignment.id).where(ClubAssignment.club_id == club["id"]))).scalars()
    assert list(left) == [fresh.json()["id"]]


async def test_deleting_an_old_homework_purges_it_at_once_and_a_second_delete_is_not_found(
        client, token_user_1, test_user_1, monkeypatch, db_session):
    """
    Review of #1920: sessions do not autoflush, so the purge ran before this row was stamped and an old homework's
    emptied row stayed. The due date goes with the text, the export skips a deleted homework, a repeated delete is
    not found.
    """
    from sqlalchemy import select

    from src.models.club import ClubAssignment
    from src.services import account

    club = _club(client, token_user_1)
    url = f"{API}/{club['id']}/assignments"
    due = (dt.datetime.now(dt.UTC) + dt.timedelta(days=7)).isoformat()
    kept = client.post(url, json={"title": "Kept", "items": [{"kind": "theme", "id": "fork"}]}, headers=_auth(token_user_1))
    old = client.post(url, json={"title": "Old", "due_at": due, "items": [{"kind": "theme", "id": "fork"}]},
                      headers=_auth(token_user_1))
    assert old.status_code == 201 and old.json()["due_at"] is not None
    monkeypatch.setattr(clubs_service, "_now", lambda: dt.datetime.now(dt.UTC) + dt.timedelta(days=3))
    assert client.delete(f"{url}/{old.json()['id']}", headers=_auth(token_user_1)).status_code == 204
    assert client.delete(f"{url}/{old.json()['id']}", headers=_auth(token_user_1)).json()["detail"]["code"] == \
        "club_assignment_not_found"
    left = (await db_session.execute(select(ClubAssignment.id).where(ClubAssignment.club_id == club["id"]))).scalars()
    assert list(left) == [kept.json()["id"]]

    fresh = client.post(url, json={"title": "Fresh", "due_at": (dt.datetime.now(dt.UTC) + dt.timedelta(days=9)).isoformat(),
                                   "items": [{"kind": "theme", "id": "fork"}]}, headers=_auth(token_user_1))
    assert client.delete(f"{url}/{fresh.json()['id']}", headers=_auth(token_user_1)).status_code == 204
    row = await db_session.scalar(select(ClubAssignment).where(ClubAssignment.id == fresh.json()["id"])
                                  .execution_options(populate_existing=True))
    assert row.due_at is None and row.deleted_at is not None
    exported = await account.export_data(db_session, test_user_1)
    assert [a["title"] for c in exported["clubs"]["coached"] for a in c["assignments"]] == ["Kept"]


async def test_export_and_deletion(client, token_user_1, token_user_2, test_user_1, test_user_2, db_session):
    club = _club(client, token_user_1)
    client.post(f"{API}/join", json={"code": club["invite_code"]}, headers=_auth(token_user_2))
    exported = await account.export_data(db_session, test_user_2)
    assert exported["clubs"]["joined"][0]["name"] == "Kyiv juniors"
    assert (await account.export_data(db_session, test_user_1))["clubs"]["coached"][0]["about"]

    await account.anonymise(db_session, test_user_2)
    assert (await db_session.execute(select(ClubMember))).scalars().all() == []
    await account.anonymise(db_session, test_user_1)
    assert (await db_session.execute(select(Club))).scalars().all() == []


async def test_listed_club_pages(client, token_user_1, token_user_2, db_session):
    """Task 26.2: a listed club is in the public catalogue, shows guests its public page and is joined without the code."""
    hidden = _club(client, token_user_1, "Private group")
    listed = _club(client, token_user_1, "Open school")
    assert client.get(f"{API}/catalog").json()["clubs"] == []
    response = client.patch(f"{API}/{listed['id']}", headers=_auth(token_user_1),
                            json={"name": "Open school", "about": "Everyone welcome", "listed": True})
    assert response.json()["listed"] is True

    catalog = client.get(f"{API}/catalog").json()["clubs"]
    assert [c["name"] for c in catalog] == ["Open school"] and catalog[0]["coach"] == "player1"
    page = client.get(f"{API}/{listed['id']}").json()
    assert page["public"] and "members" not in page and "invite_code" not in page
    assert client.get(f"{API}/{hidden['id']}").status_code == 404
    assert client.post(f"{API}/{listed['id']}/join").status_code == 401

    joined = client.post(f"{API}/{listed['id']}/join", headers=_auth(token_user_2)).json()
    assert joined["public"] is False and joined["members"] == ["player2"]
    refused = client.post(f"{API}/{hidden['id']}/join", headers=_auth(token_user_2))
    assert refused.status_code == 404 and refused.json()["detail"]["code"] == "club_not_found"

    kept = client.patch(f"{API}/{listed['id']}", headers=_auth(token_user_1), json={"name": "Open school 2"}).json()
    assert kept["listed"] is True and kept["about"] == ""


def test_an_offensive_club_text_is_refused_without_a_review_offer(client, token_user_1):
    """Task 46.9: a club has no "send it for review", so its refusal is text_offensive (rephrase), not text_flagged."""
    refused = client.post(API, json={"name": "Idiot squad"}, headers=_auth(token_user_1))
    assert refused.status_code == 400 and refused.json()["detail"]["code"] == "text_offensive"
    about = client.post(API, json={"name": "Kyiv juniors", "about": "for idiots"}, headers=_auth(token_user_1))
    assert about.json()["detail"]["code"] == "text_offensive"


async def test_a_child_in_the_student_list_is_hidden_from_classmates(client, token_user_1, token_user_2, db_session):
    """
    Task 39.91: an adult who joins a listed club without the code reads the student list - a child in it (joined with the
    guardian's consent) is "Hidden player" there, as in arenas and leagues; the coach and the child still see the name.
    """
    club = _club(client, token_user_1, "Open school")
    client.patch(f"{API}/{club['id']}", headers=_auth(token_user_1), json={"name": "Open school", "listed": True})
    child, child_token = await _third(db_session)
    child.kid_mode = True
    db_session.add(ClubMember(club_id=club["id"], user_id=child.id))
    await db_session.commit()

    joined = client.post(f"{API}/{club['id']}/join", headers=_auth(token_user_2)).json()
    assert sorted(joined["members"], key=str) == [None, "player2"]
    assert "player3" not in client.get(f"{API}/{club['id']}", headers=_auth(token_user_2)).text
    assert sorted(client.get(f"{API}/{club['id']}", headers=_auth(token_user_1)).json()["members"]) == ["player2", "player3"]
    assert "player3" in client.get(f"{API}/{club['id']}", headers=_auth(child_token)).json()["members"]
