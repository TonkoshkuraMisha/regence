"""
A child joins a coaching club only with a guardian's consent (task 36.2b, owner paper 09, A2/A3): the request is pending,
a letter with a one-time link goes to the account's confirmed address, the coach neither sees the child nor is told until
the guardian opens the link; a child account without a confirmed address is refused; an adult joins at once as before.
At the guardian's answer the club must still take the child: places, a coach who became a hidden child, and a block
either way set while the letter waited (task 39.167).
"""

import re
from pathlib import Path

import pytest
from sqlalchemy import select

from src.models.club import ClubMember
from src.models.social import Block, Follow, Notification
from src.services import mailer

API = "/api/v1/clubs"


def _auth(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture
def letters(monkeypatch):
    sent: list[tuple[str, str, str]] = []

    async def capture(to: str, subject: str, body: str) -> None:
        sent.append((to, subject, body))

    monkeypatch.setattr(mailer, "send", capture)
    return sent


# The owner's script that checks a coach (task 41.11), loaded by path: scripts/ is not a package.
VERIFY_COACH_SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "verify_coach.py"


@pytest.fixture(autouse=True)
async def checked_coach(db_session, test_user_1):
    """player1 coaches the clubs of these tests and is a coach the owner has checked (task 41.11)."""
    from datetime import UTC, datetime

    test_user_1.coach_verified_at = datetime.now(UTC)
    await db_session.commit()
    return test_user_1


def _club(client, token: str) -> dict:
    response = client.post(API, json={"name": "Kyiv juniors", "about": "Tuesdays"}, headers=_auth(token))
    assert response.status_code == 201
    return response.json()


async def _kid(db_session, user, email: str | None = "parent@example.org"):
    user.kid_mode = True
    user.email = email
    await db_session.commit()


async def _coach_told(db_session) -> bool:
    return "club_joined" in (await db_session.execute(select(Notification.kind))).scalars().all()


async def test_a_child_waits_for_the_guardian_and_joins_after_the_link(
        client, db_session, letters, token_user_1, token_user_2, test_user_2):
    await _kid(db_session, test_user_2)
    club = _club(client, token_user_1)

    asked = client.post(f"{API}/join", json={"code": club["invite_code"]}, headers=_auth(token_user_2))
    assert asked.status_code == 200
    assert asked.json() == {"pending_guardian": True, "club_id": club["id"], "club": "Kyiv juniors",
                            "email": "pa***@example.org"}
    to, subject, body = letters[0]
    assert to == "parent@example.org" and "Kyiv juniors" in body and "player1" in body and "player2" in subject

    # Until the guardian answers: the coach sees no student and is not told; the child does not see the club inside.
    coach_view = client.get(f"{API}/{club['id']}", headers=_auth(token_user_1)).json()
    assert coach_view["members"] == [] and coach_view["students"] == 0
    assert not await _coach_told(db_session)
    assert client.get(f"{API}/{club['id']}", headers=_auth(token_user_2)).status_code == 404
    assert client.get(f"{API}/join/{club['invite_code']}", headers=_auth(token_user_2)).json()["pending_guardian"] is True

    token = re.search(r"token=([\w-]+)", body).group(1)
    confirmed = client.post(f"{API}/guardian-confirm", json={"token": token})
    assert confirmed.status_code == 200 and confirmed.json() == {"club": "Kyiv juniors", "username": "player2"}
    assert client.get(f"{API}/{club['id']}", headers=_auth(token_user_1)).json()["members"] == ["player2"]
    assert await _coach_told(db_session)
    again = client.post(f"{API}/guardian-confirm", json={"token": token})
    assert again.status_code == 400 and again.json()["detail"]["code"] == "email_link_invalid"


async def test_a_child_without_a_confirmed_address_is_refused(client, db_session, letters, token_user_1, token_user_2,
                                                              test_user_2):
    await _kid(db_session, test_user_2, email=None)
    club = _club(client, token_user_1)
    refused = client.post(f"{API}/join", json={"code": club["invite_code"]}, headers=_auth(token_user_2))
    assert refused.status_code == 409 and refused.json()["detail"]["code"] == "club_guardian_email_required"
    assert letters == [] and (await db_session.execute(select(ClubMember))).scalars().all() == []


async def test_a_child_may_withdraw_a_pending_request(client, db_session, letters, token_user_1, token_user_2, test_user_2):
    await _kid(db_session, test_user_2)
    club = _club(client, token_user_1)
    client.post(f"{API}/join", json={"code": club["invite_code"]}, headers=_auth(token_user_2))
    assert client.delete(f"{API}/{club['id']}/membership", headers=_auth(token_user_2)).status_code in (200, 204)
    token = re.search(r"token=([\w-]+)", letters[0][2]).group(1)
    late = client.post(f"{API}/guardian-confirm", json={"token": token})
    assert late.status_code == 404 and late.json()["detail"]["code"] == "club_not_found"


async def test_a_request_made_again_soon_after_a_withdrawal_is_kept(client, db_session, letters, token_user_1,
                                                                    token_user_2, test_user_2):
    """
    Review of 39.246: asked again within the resend window, the letter still waits and no link is issued - the new
    membership was never committed and the session rolled it back, while the child was told it waits for the guardian.
    """
    await _kid(db_session, test_user_2)
    club = _club(client, token_user_1)
    client.post(f"{API}/join", json={"code": club["invite_code"]}, headers=_auth(token_user_2))
    assert client.delete(f"{API}/{club['id']}/membership", headers=_auth(token_user_2)).status_code in (200, 204)
    again = client.post(f"{API}/join", json={"code": club["invite_code"]}, headers=_auth(token_user_2))
    assert again.status_code == 200 and again.json()["pending_guardian"] is True and len(letters) == 1
    kid_id = test_user_2.id
    db_session.expire_all()
    kept = (await db_session.execute(select(ClubMember).where(ClubMember.user_id == kid_id))).scalars().all()
    assert [(m.club_id, m.pending_guardian) for m in kept] == [(club["id"], True)]


async def test_an_adult_joins_at_once_without_a_letter(client, letters, token_user_1, token_user_2):
    club = _club(client, token_user_1)
    joined = client.post(f"{API}/join", json={"code": club["invite_code"]}, headers=_auth(token_user_2)).json()
    assert joined["members"] == ["player2"] and letters == []


async def test_a_child_joins_only_the_club_of_a_checked_coach(client, db_session, letters, checked_coach, token_user_1,
                                                              token_user_2, test_user_2, monkeypatch):
    """Task 41.11 (owner decision P4): anyone may coach, but a child joins only a coach the owner has checked."""
    import importlib.util

    from src.db.session import make_session_factory

    checked_coach.coach_verified_at = None
    await db_session.commit()
    await _kid(db_session, test_user_2)
    club = _club(client, token_user_1)
    refused = client.post(f"{API}/join", json={"code": club["invite_code"]}, headers=_auth(token_user_2))
    assert refused.status_code == 403 and refused.json()["detail"]["code"] == "club_coach_not_verified"
    assert letters == []

    spec = importlib.util.spec_from_file_location("verify_coach", VERIFY_COACH_SCRIPT)
    script = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(script)
    monkeypatch.setattr("src.db.session.AsyncSessionLocal",
                        make_session_factory(db_session.bind))
    assert "checked coach" in await script.main("player1", revoke=False)
    from sqlalchemy import select as _select

    from src.models.moderation import ModerationLogEntry
    logged = (await db_session.execute(_select(ModerationLogEntry.action).where(
        ModerationLogEntry.target_id == checked_coach.id, ModerationLogEntry.moderator_id.is_(None)))).scalars().all()
    assert logged == ["verify_coach"]  # the owner's action is in the audit log (gate G-9)
    asked = client.post(f"{API}/join", json={"code": club["invite_code"]}, headers=_auth(token_user_2))
    assert asked.status_code == 200 and asked.json()["pending_guardian"] is True


# --- Cold audit, task 39.20 ----------------------------------------------------------------------------------------------

async def test_asking_again_sends_no_new_letter_while_the_last_one_is_fresh(
        client, db_session, letters, token_user_1, token_user_2, test_user_2):
    await _kid(db_session, test_user_2)
    club = _club(client, token_user_1)
    for _ in range(3):
        asked = client.post(f"{API}/join", json={"code": club["invite_code"]}, headers=_auth(token_user_2))
        assert asked.status_code == 200 and asked.json()["pending_guardian"] is True
    assert len(letters) == 1


async def test_one_address_gets_a_bounded_number_of_consent_letters_a_day(db_session, letters, test_user_2):
    from src.core.errors import ApiError
    from src.services import email_links

    await _kid(db_session, test_user_2)
    for club_id in range(1, email_links.CLUB_CONSENT_LETTERS_PER_DAY + 1):
        await email_links.request_club_consent(db_session, test_user_2, club_id, f"club {club_id}", "coach")
    with pytest.raises(ApiError) as refused:
        await email_links.request_club_consent(db_session, test_user_2, 99, "club 99", "coach")
    assert refused.value.code == "too_many_emails"
    assert len(letters) == email_links.CLUB_CONSENT_LETTERS_PER_DAY


async def test_the_guardian_cannot_fill_a_club_past_its_limit(client, db_session, letters, monkeypatch, token_user_1,
                                                              token_user_2, test_user_2):
    from src.core.security import create_user_token
    from src.models.user import User
    from src.services import club_rules

    third = User(username="player3", hashed_password="fakehash")
    db_session.add(third)
    await db_session.commit()
    token_user_3 = create_user_token(third)
    await _kid(db_session, test_user_2)
    club = _club(client, token_user_1)
    client.post(f"{API}/join", json={"code": club["invite_code"]}, headers=_auth(token_user_2))
    monkeypatch.setattr(club_rules, "MAX_STUDENTS", 1)
    assert client.post(f"{API}/join", json={"code": club["invite_code"]}, headers=_auth(token_user_3)).status_code == 200
    token = re.search(r"token=([\w-]+)", letters[0][2]).group(1)
    full = client.post(f"{API}/guardian-confirm", json={"token": token})
    assert full.status_code == 409 and full.json()["detail"]["code"] == "club_full"
    # A place frees up: the same link still works.
    client.delete(f"{API}/{club['id']}/membership", headers=_auth(token_user_3))
    assert client.post(f"{API}/guardian-confirm", json={"token": token}).status_code == 200



async def test_a_pending_child_who_leaves_kid_mode_joins_on_their_own(
        client, db_session, letters, token_user_1, token_user_2, test_user_2):
    """
    Task 39.93: a child's request waits for the guardian; kid mode is then switched off (the guardian's code). Joining
    again used to insert a second row, hit uq_club_member, roll back silently and leave the request pending for ever;
    the pending row is now confirmed, and the coach is told.
    """
    await _kid(db_session, test_user_2)
    club = _club(client, token_user_1)
    asked = client.post(f"{API}/join", json={"code": club["invite_code"]}, headers=_auth(token_user_2))
    assert asked.json()["pending_guardian"] is True
    test_user_2.kid_mode = False
    await db_session.commit()
    joined = client.post(f"{API}/join", json={"code": club["invite_code"]}, headers=_auth(token_user_2))
    assert joined.status_code == 200 and joined.json()["public"] is False and joined.json()["members"] == ["player2"]
    assert client.get(f"{API}/{club['id']}", headers=_auth(token_user_1)).json()["members"] == ["player2"]
    assert await _coach_told(db_session)


async def test_the_guardian_cannot_bring_a_child_to_a_coach_who_became_a_hidden_child(
        client, db_session, letters, test_user_1, token_user_1, token_user_2, test_user_2):
    """
    Task 39.162 (independent review): the coach turned kid mode on while the letter waited. The child gets in only if
    the coach follows them - the rule of the invite code (clubs._admit); a refusal keeps the link usable and tells the
    coach nothing.
    """
    await _kid(db_session, test_user_2)
    club = _club(client, token_user_1)
    assert client.post(f"{API}/join", json={"code": club["invite_code"]}, headers=_auth(token_user_2)).status_code == 200
    test_user_1.kid_mode = True
    await db_session.commit()
    token = re.search(r"token=([\w-]+)", letters[0][2]).group(1)

    closed = client.post(f"{API}/guardian-confirm", json={"token": token})
    assert closed.status_code == 403 and closed.json()["detail"]["code"] == "club_join_closed"
    member = await db_session.scalar(select(ClubMember).where(ClubMember.user_id == test_user_2.id)
                                     .execution_options(populate_existing=True))
    assert member is not None and member.pending_guardian is True
    assert not await _coach_told(db_session)
    # The coach follows the child: the same link lets the child in.
    db_session.add(Follow(follower_id=test_user_1.id, followee_id=test_user_2.id))
    await db_session.commit()
    assert client.post(f"{API}/guardian-confirm", json={"token": token}).status_code == 200
    assert await _coach_told(db_session)


@pytest.mark.parametrize("blocker", ["child", "coach"])
async def test_a_block_set_while_the_letter_waited_stops_the_guardian(client, db_session, letters, blocker, test_user_1,
                                                                       token_user_1, token_user_2, test_user_2):
    """
    Task 39.167 (cold audit 24.12): the guardian's link counted only the club's places, so a block between the child and
    the coach set while the letter waited let the child in anyway. Now a block either way stops the link as a closed club
    does (club_join_closed: the guardian learns neither who blocked nor that anyone did). The request stays pending, the
    link stays usable and the coach is told nothing; with the block lifted the same link lets the child in.
    """
    await _kid(db_session, test_user_2)
    club = _club(client, token_user_1)
    assert client.post(f"{API}/join", json={"code": club["invite_code"]}, headers=_auth(token_user_2)).status_code == 200
    blocker_id, blocked_id = ((test_user_2.id, test_user_1.id) if blocker == "child" else (test_user_1.id, test_user_2.id))
    block = Block(blocker_id=blocker_id, blocked_id=blocked_id)
    db_session.add(block)
    await db_session.commit()
    token = re.search(r"token=([\w-]+)", letters[0][2]).group(1)

    closed = client.post(f"{API}/guardian-confirm", json={"token": token})
    assert (closed.status_code, closed.json()["detail"]["code"]) == (403, "club_join_closed")
    member = await db_session.scalar(select(ClubMember).where(ClubMember.user_id == test_user_2.id)
                                     .execution_options(populate_existing=True))
    assert member is not None and member.pending_guardian is True
    assert not await _coach_told(db_session)
    await db_session.delete(block)
    await db_session.commit()
    assert client.post(f"{API}/guardian-confirm", json={"token": token}).status_code == 200
    assert await _coach_told(db_session)
