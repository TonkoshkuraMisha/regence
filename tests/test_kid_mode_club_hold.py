"""
Kid mode turned on for an account already in coaching clubs (task 39.165, cold audit 24.12, owner decision 24.12). Every
membership waits for the guardian's consent again, whoever the coach, so the child leaves the coach's list at once. The
guardian gets a letter per club: right away to the address the switch left, or, when a guardian code set with the switch
forgot that address, once the guardian confirms their own. Nothing is deleted: the guardian's link brings the membership
back, and so does the player's own join once kid mode is off again.
"""

import re
from datetime import UTC, datetime

import pytest
from sqlalchemy import func, select

from src.core.security import create_user_token, get_password_hash
from src.models.social import Notification
from src.models.user import User
from src.services import email_links, mailer

CLUBS = "/api/v1/clubs"
ACCOUNT = "/api/v1/account"
PASSWORD = "secret-pass-1"
GUARDIAN_CODE = "4711"
FAMILY = "family@example.org"


def _auth(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


def _link(body: str) -> str:
    found = re.search(r"token=([\w-]+)", body)
    assert found is not None
    return found.group(1)


@pytest.fixture
def letters(monkeypatch):
    sent: list[tuple[str, str, str]] = []

    async def capture(to: str, subject: str, body: str) -> None:
        sent.append((to, subject, body))

    monkeypatch.setattr(mailer, "send", capture)
    return sent


async def _coach(db_session, name: str, *, checked: bool) -> str:
    """A coach the owner checked or not (task 41.11), and the coach's token."""
    coach = User(username=name, hashed_password="x", coach_verified_at=datetime.now(UTC) if checked else None)
    db_session.add(coach)
    await db_session.commit()
    return create_user_token(coach)


def _club(client, coach_token: str, name: str) -> dict:
    response = client.post(CLUBS, json={"name": name, "about": "Tuesdays"}, headers=_auth(coach_token))
    assert response.status_code == 201
    return response.json()


async def _student(client, db_session, user: User, token: str, clubs: list[dict]) -> None:
    """An adult with a password and a confirmed address who joined the clubs (no letter: an adult joins at once)."""
    user.hashed_password = get_password_hash(PASSWORD)
    user.email = FAMILY
    await db_session.commit()
    for club in clubs:
        joined = client.post(f"{CLUBS}/join", json={"code": club["invite_code"]}, headers=_auth(token))
        assert joined.status_code == 200 and joined.json()["members"] == [user.username]


def _turn_on(client, token: str, **extra: str) -> dict:
    response = client.post(f"{ACCOUNT}/kid-mode", headers=_auth(token), json={"enabled": True, "password": PASSWORD,
                                                                               **extra})
    assert response.status_code == 200 and response.json()["kid_mode"] is True
    return response.json()


def _members(client, club: dict, coach_token: str) -> list:
    return client.get(f"{CLUBS}/{club['id']}", headers=_auth(coach_token)).json()["members"]


async def _coaches_told(db_session) -> int:
    return int(await db_session.scalar(select(func.count()).select_from(Notification)
                                       .where(Notification.kind == "club_joined")) or 0)


async def test_kid_mode_turned_on_holds_every_club_until_the_guardian_allows_it(
        client, db_session, letters, test_user_2, token_user_2):
    checked = await _coach(db_session, "coach_checked", checked=True)
    unchecked = await _coach(db_session, "coach_unchecked", checked=False)
    coaches = (checked, unchecked)
    clubs = [_club(client, checked, "Kyiv juniors"), _club(client, unchecked, "Lviv knights")]
    await _student(client, db_session, test_user_2, token_user_2, clubs)
    told = await _coaches_told(db_session)

    _turn_on(client, token_user_2)

    # Out of both clubs at once, whoever the coach (owner decision 24.12): the coaches' lists, the child's own list and
    # the club pages; the coaches are told nothing.
    for club, coach in zip(clubs, coaches, strict=True):
        assert _members(client, club, coach) == []
        assert client.get(f"{CLUBS}/{club['id']}", headers=_auth(token_user_2)).status_code == 404
    assert client.get(CLUBS, headers=_auth(token_user_2)).json()["joined"] == []
    assert await _coaches_told(db_session) == told
    # A letter per club, to the address the switch left.
    assert [to for to, _, _ in letters] == [FAMILY, FAMILY]
    bodies = {club["name"]: next(body for _, _, body in letters if club["name"] in body) for club in clubs}

    # The guardian allows both - the unchecked coach's club too: the child is back, and each coach is told once.
    for club, coach in zip(clubs, coaches, strict=True):
        allowed = client.post(f"{CLUBS}/guardian-confirm", json={"token": _link(bodies[club["name"]])})
        assert allowed.status_code == 200 and allowed.json() == {"club": club["name"], "username": "player2"}
        assert _members(client, club, coach) == ["player2"]
    assert await _coaches_told(db_session) == told + 2


async def test_a_guardian_code_set_with_the_switch_sends_the_letters_to_the_guardians_address(
        client, db_session, letters, test_user_2, token_user_2):
    checked = await _coach(db_session, "coach_checked", checked=True)
    club = _club(client, checked, "Kyiv juniors")
    await _student(client, db_session, test_user_2, token_user_2, [club])

    assert _turn_on(client, token_user_2, guardian_code=GUARDIAN_CODE)["email"] is None
    # The address the child may have bound is forgotten (task 39.21): no letter goes anywhere, and the child is out.
    assert letters == [] and _members(client, club, checked) == []

    # The guardian binds their own address with the code; once it is confirmed, the club's letter goes there.
    bound = client.post(f"{ACCOUNT}/email", headers=_auth(token_user_2),
                        json={"email": "guardian@example.org", "guardian_code": GUARDIAN_CODE})
    assert bound.status_code == 202
    assert client.post(f"{ACCOUNT}/email/verify", json={"token": _link(letters[-1][2])}).status_code == 200
    to, _, body = letters[-1]
    assert to == "guardian@example.org" and "Kyiv juniors" in body
    assert client.post(f"{CLUBS}/guardian-confirm", json={"token": _link(body)}).status_code == 200
    assert _members(client, club, checked) == ["player2"]


async def test_with_kid_mode_off_again_a_held_membership_comes_back_by_the_players_own_join(
        client, db_session, letters, monkeypatch, test_user_2, token_user_2):
    monkeypatch.setattr(email_links, "CLUB_CONSENT_RESEND_S", 0)   # a letter would not wait for the switch's one
    checked = await _coach(db_session, "coach_checked", checked=True)
    club = _club(client, checked, "Kyiv juniors")
    await _student(client, db_session, test_user_2, token_user_2, [club])
    _turn_on(client, token_user_2)
    off = client.post(f"{ACCOUNT}/kid-mode", headers=_auth(token_user_2), json={"enabled": False, "password": PASSWORD})
    assert off.status_code == 200 and off.json()["kid_mode"] is False

    assert _members(client, club, checked) == []   # turning the mode off decides nothing: the membership still waits
    # An adult's newly confirmed address brings no guardian letter (ask_guardian_for_pending is for a child only).
    letters.clear()
    assert client.post(f"{ACCOUNT}/email", headers=_auth(token_user_2),
                       json={"email": "adult@example.org", "password": PASSWORD}).status_code == 202
    assert client.post(f"{ACCOUNT}/email/verify", json={"token": _link(letters[-1][2])}).status_code == 200
    assert [to for to, _, _ in letters] == ["adult@example.org", FAMILY]   # the confirmation, then the old address told
    joined = client.post(f"{CLUBS}/join", json={"code": club["invite_code"]}, headers=_auth(token_user_2))
    assert joined.status_code == 200 and _members(client, club, checked) == ["player2"]


async def test_a_second_link_for_a_membership_already_allowed_tells_the_coach_once(
        client, db_session, letters, monkeypatch, test_user_2, token_user_2):
    monkeypatch.setattr(email_links, "CLUB_CONSENT_RESEND_S", 0)   # the switch's letter and a new address's letter
    checked = await _coach(db_session, "coach_checked", checked=True)
    club = _club(client, checked, "Kyiv juniors")
    await _student(client, db_session, test_user_2, token_user_2, [club])
    _turn_on(client, token_user_2)
    first = _link(letters[-1][2])
    # A new address bound with the password (no guardian code) brings a second letter for the same club.
    assert client.post(f"{ACCOUNT}/email", headers=_auth(token_user_2),
                       json={"email": "family2@example.org", "password": PASSWORD}).status_code == 202
    assert client.post(f"{ACCOUNT}/email/verify", json={"token": _link(letters[-1][2])}).status_code == 200
    to, _, body = letters[-1]
    assert to == "family2@example.org" and "Kyiv juniors" in body
    told = await _coaches_told(db_session)

    assert client.post(f"{CLUBS}/guardian-confirm", json={"token": first}).status_code == 200
    again = client.post(f"{CLUBS}/guardian-confirm", json={"token": _link(body)})
    assert again.status_code == 200 and again.json() == {"club": "Kyiv juniors", "username": "player2"}
    assert await _coaches_told(db_session) == told + 1
    assert _members(client, club, checked) == ["player2"]


async def test_the_switch_succeeds_when_the_address_is_out_of_letters(
        client, db_session, letters, monkeypatch, test_user_2, token_user_2):
    monkeypatch.setattr(email_links, "CLUB_CONSENT_LETTERS_PER_DAY", 1)
    checked = await _coach(db_session, "coach_checked", checked=True)
    unchecked = await _coach(db_session, "coach_unchecked", checked=False)
    clubs = [_club(client, checked, "Kyiv juniors"), _club(client, unchecked, "Lviv knights")]
    await _student(client, db_session, test_user_2, token_user_2, clubs)

    _turn_on(client, token_user_2)

    # One letter (the address's allowance), and both memberships held all the same.
    assert len(letters) == 1 and "Kyiv juniors" in letters[0][2]
    assert _members(client, clubs[0], checked) == [] and _members(client, clubs[1], unchecked) == []
