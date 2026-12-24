"""
Kid mode turned on for an account already in coaching clubs (task 39.165, cold audit 24.12, owner decision 24.12). Every
membership waits for the guardian's consent again, whoever the coach, so the child leaves the coach's list at once. The
guardian gets a letter per club: right away to the address the switch left, or, when a guardian code set with the switch
forgot that address, once the guardian confirms their own. Nothing is deleted: the guardian's link brings the membership
back, and so does the player's own join once kid mode is off again.

The waiting memberships (task 39.173): the player's list shows them apart ("pending"), and from there the player acts on
each by the club's id (rejoin) - a child asks the guardian again, also for an unchecked coach's club, which a child's new
request may not join; with kid mode off the player comes back at once. Only the player's own membership: rejoin never
adds one, not even when the membership was withdrawn while it ran, and a block still closes it.
"""

import re
from datetime import UTC, datetime

import pytest
from sqlalchemy import delete, func, select

from src.core.security import create_user_token, get_password_hash
from src.db.session import make_session_factory
from src.models.club import ClubMember
from src.models.social import Block, Notification
from src.models.user import User
from src.services import clubs as clubs_service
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


def _pending(client, token: str) -> list[str]:
    """The names of the player's clubs whose membership waits for the guardian (task 39.173)."""
    mine = client.get(CLUBS, headers=_auth(token))
    assert mine.status_code == 200
    return [club["name"] for club in mine.json()["pending"]]


async def test_the_list_shows_the_waiting_clubs_and_a_child_asks_the_guardian_again_for_each(
        client, db_session, letters, monkeypatch, test_user_2, token_user_2):
    monkeypatch.setattr(email_links, "CLUB_CONSENT_RESEND_S", 0)   # a new letter need not wait for the switch's one
    checked = await _coach(db_session, "coach_checked", checked=True)
    unchecked = await _coach(db_session, "coach_unchecked", checked=False)
    clubs = [_club(client, checked, "Kyiv juniors"), _club(client, unchecked, "Lviv knights")]
    await _student(client, db_session, test_user_2, token_user_2, clubs)
    _turn_on(client, token_user_2)

    # Both clubs wait, oldest first - out of "joined", not out of sight.
    mine = client.get(CLUBS, headers=_auth(token_user_2)).json()
    assert mine["joined"] == [] and _pending(client, token_user_2) == ["Kyiv juniors", "Lviv knights"]

    # From the list: a new letter for the unchecked coach's club, which a child's new request could not join.
    letters.clear()
    asked = client.post(f"{CLUBS}/{clubs[1]['id']}/rejoin", headers=_auth(token_user_2))
    assert asked.status_code == 200
    assert asked.json() == {"pending_guardian": True, "club_id": clubs[1]["id"], "club": "Lviv knights",
                            "email": email_links.masked(FAMILY)}
    assert [to for to, _, _ in letters] == [FAMILY] and "Lviv knights" in letters[0][2]
    # The invite link asks again the same way (it refused with club_coach_not_verified before).
    again = client.post(f"{CLUBS}/join", json={"code": clubs[1]["invite_code"]}, headers=_auth(token_user_2))
    assert again.status_code == 200 and again.json()["pending_guardian"] is True
    # Asking decides nothing: the coach still sees no child until the guardian opens the link.
    assert _members(client, clubs[1], unchecked) == []
    allowed = client.post(f"{CLUBS}/guardian-confirm", json={"token": _link(letters[-1][2])})
    assert allowed.status_code == 200 and _members(client, clubs[1], unchecked) == ["player2"]
    assert _pending(client, token_user_2) == ["Kyiv juniors"]


async def test_with_kid_mode_off_the_player_comes_back_from_the_list(
        client, db_session, letters, test_user_2, token_user_2):
    checked = await _coach(db_session, "coach_checked", checked=True)
    club = _club(client, checked, "Kyiv juniors")
    await _student(client, db_session, test_user_2, token_user_2, [club])
    _turn_on(client, token_user_2)
    off = client.post(f"{ACCOUNT}/kid-mode", headers=_auth(token_user_2), json={"enabled": False, "password": PASSWORD})
    assert off.status_code == 200 and _pending(client, token_user_2) == ["Kyiv juniors"]
    told = await _coaches_told(db_session)
    letters.clear()

    back = client.post(f"{CLUBS}/{club['id']}/rejoin", headers=_auth(token_user_2))

    assert back.status_code == 200 and back.json()["members"] == ["player2"]
    assert await _coaches_told(db_session) == told + 1 and letters == []
    mine = client.get(CLUBS, headers=_auth(token_user_2)).json()
    assert [c["name"] for c in mine["joined"]] == ["Kyiv juniors"] and mine["pending"] == []
    # Once real, rejoining again is the club page, and the coach is not told twice.
    assert client.post(f"{CLUBS}/{club['id']}/rejoin", headers=_auth(token_user_2)).json()["members"] == ["player2"]
    assert await _coaches_told(db_session) == told + 1


async def test_rejoin_opens_no_club_without_a_membership(client, db_session, letters, test_user_2, token_user_2):
    checked = await _coach(db_session, "coach_checked", checked=True)
    club = _club(client, checked, "Kyiv juniors")   # not listed: only its code lets a stranger in

    refused = client.post(f"{CLUBS}/{club['id']}/rejoin", headers=_auth(token_user_2))

    assert refused.status_code == 404 and refused.json()["detail"]["code"] == "club_not_found"
    assert await db_session.scalar(select(func.count()).select_from(ClubMember)) == 0
    assert client.post(f"{CLUBS}/999999/rejoin", headers=_auth(token_user_2)).status_code == 404


async def test_a_membership_withdrawn_while_rejoin_runs_is_not_a_new_join(
        client, db_session, letters, monkeypatch, test_user_2, token_user_2):
    checked = await _coach(db_session, "coach_checked", checked=True)
    club = _club(client, checked, "Kyiv juniors")
    await _student(client, db_session, test_user_2, token_user_2, [club])
    _turn_on(client, token_user_2)
    assert client.post(f"{ACCOUNT}/kid-mode", headers=_auth(token_user_2),
                       json={"enabled": False, "password": PASSWORD}).status_code == 200
    real_lock = clubs_service._lock_club

    async def withdrawn_meanwhile(db, club_id):
        """The player's withdrawal (leave) commits between rejoin's first read and its lock."""
        async with make_session_factory(db.bind)() as other:
            await other.execute(delete(ClubMember).where(ClubMember.club_id == club_id))
            await other.commit()
        await real_lock(db, club_id)

    monkeypatch.setattr(clubs_service, "_lock_club", withdrawn_meanwhile)
    refused = client.post(f"{CLUBS}/{club['id']}/rejoin", headers=_auth(token_user_2))

    assert refused.status_code == 404 and refused.json()["detail"]["code"] == "club_not_found"
    assert await db_session.scalar(select(func.count()).select_from(ClubMember)) == 0


@pytest.mark.parametrize("blocker", ["coach", "child"])
async def test_a_block_closes_rejoin_and_sends_no_letter(
        client, db_session, letters, monkeypatch, blocker, test_user_2, token_user_2):
    monkeypatch.setattr(email_links, "CLUB_CONSENT_RESEND_S", 0)
    checked = await _coach(db_session, "coach_checked", checked=True)
    club = _club(client, checked, "Kyiv juniors")
    await _student(client, db_session, test_user_2, token_user_2, [club])
    _turn_on(client, token_user_2)
    coach_id = await db_session.scalar(select(User.id).where(User.username == "coach_checked"))
    pair = (coach_id, test_user_2.id) if blocker == "coach" else (test_user_2.id, coach_id)
    db_session.add(Block(blocker_id=pair[0], blocked_id=pair[1]))
    await db_session.commit()
    letters.clear()

    refused = client.post(f"{CLUBS}/{club['id']}/rejoin", headers=_auth(token_user_2))

    expected = "club_join_closed" if blocker == "coach" else "contact_you_blocked"
    assert refused.status_code == 403 and refused.json()["detail"]["code"] == expected
    assert letters == [] and _pending(client, token_user_2) == ["Kyiv juniors"]
