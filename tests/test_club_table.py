"""
The club table for the club's own website (task 41.34, owner decision of 06.12.2026): the coach's key, the public
address that needs it, what the table holds, and children - shown only after the guardian's e-mailed consent. All
through real HTTP requests; time is injected where a window matters.
"""

import datetime as dt
import re

import pytest

from src.core.security import create_user_token
from src.models.club import ClubMember
from src.models.game import Game, GameStatus
from src.models.user import User
from src.services import club_table, email_links, mailer

CLUBS = "/api/v1/clubs"
PUBLIC = "/api/v1/public"
PGN = '[Event "t"]\n[Result "{result}"]\n\n1. e4 e5 {result}'

KID_PHRASE = "rook on the open file"


def _auth(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture
def letters(monkeypatch):
    sent: list[tuple[str, str, str]] = []

    async def capture(to: str, subject: str, body: str) -> None:
        sent.append((to, subject, body))

    monkeypatch.setattr(mailer, "send", capture)
    return sent


@pytest.fixture
async def club(client, db_session, test_user_1, token_user_1):
    """player1 coaches a club (a checked coach, so children may join) with player2 (adult) as a student."""
    test_user_1.coach_verified_at = dt.datetime.now(dt.UTC)
    await db_session.commit()
    created = client.post(CLUBS, json={"name": "AIK juniors", "about": ""}, headers=_auth(token_user_1)).json()
    return created


async def _join(client, club_row: dict, user: User) -> None:
    assert client.post(f"{CLUBS}/join", json={"code": club_row["invite_code"]},
                       headers=_auth(create_user_token(user))).status_code == 200


async def _kid(db_session, name: str, email: str | None = "parent@example.org") -> User:
    kid = User(username=name, hashed_password="x", kid_mode=True, email=email, blitz_rating=1100)
    db_session.add(kid)
    await db_session.commit()
    await db_session.refresh(kid)
    return kid


def _link_token(body: str) -> str:
    return re.search(r"token=([\w-]+)", body).group(1)


def test_the_key_is_kept_as_a_hash_and_compared_in_constant_time():
    key = "rct_" + "x" * 40
    assert len(club_table.key_hash(key)) == 64 and club_table.key_hash(key) != key
    assert club_table.key_matches(club_table.key_hash(key), key)
    assert not club_table.key_matches(club_table.key_hash(key), key + "y")
    assert not club_table.key_matches(None, key) and not club_table.key_matches(club_table.key_hash(key), None)


async def test_no_key_a_wrong_key_and_an_unknown_club_look_the_same(client, club, token_user_1):
    table = f"{PUBLIC}/clubs/{club['id']}/table"
    assert client.get(table).status_code == 404   # no key made yet
    key = client.post(f"{CLUBS}/{club['id']}/table/key", headers=_auth(token_user_1)).json()["key"]
    for response in (client.get(table), client.get(table, headers={"X-Club-Key": key + "x"}),
                     client.get(f"{PUBLIC}/clubs/999999/table", headers={"X-Club-Key": key})):
        assert response.status_code == 404 and response.json()["detail"]["code"] == "club_table_unavailable"
    assert client.get(table, headers={"X-Club-Key": key}).status_code == 200


async def test_the_table_holds_ratings_and_the_last_30_days_and_nothing_private(
        client, db_session, club, test_user_1, test_user_2, token_user_1):
    test_user_2.email = "secret@example.org"
    test_user_2.blitz_rating = 1500
    await db_session.commit()
    await _join(client, club, test_user_2)
    now = dt.datetime.now(dt.UTC)
    db_session.add_all([
        Game(white_player_id=test_user_2.id, black_player_id=test_user_1.id, status=GameStatus.COMPLETED, result="1-0",
             termination="checkmate", base_time_ms=180000, increment_ms=0, pgn=PGN.format(result="1-0"),
             finished_at=now - dt.timedelta(days=1)),
        Game(white_player_id=test_user_1.id, black_player_id=test_user_2.id, status=GameStatus.COMPLETED,
             result="1/2-1/2", termination="draw_agreement", base_time_ms=180000, increment_ms=0,
             pgn=PGN.format(result="1/2-1/2"), finished_at=now - dt.timedelta(days=2)),
        # Outside the 30 days: not counted.
        Game(white_player_id=test_user_1.id, black_player_id=test_user_2.id, status=GameStatus.COMPLETED, result="1-0",
             termination="checkmate", base_time_ms=180000, increment_ms=0, pgn=PGN.format(result="1-0"),
             finished_at=now - dt.timedelta(days=31)),
    ])
    await db_session.commit()
    key = client.post(f"{CLUBS}/{club['id']}/table/key", headers=_auth(token_user_1)).json()["key"]

    body = client.get(f"{PUBLIC}/clubs/{club['id']}/table", headers={"X-Club-Key": key}).json()
    assert body["club"] == "AIK juniors" and body["period_days"] == 30
    (row,) = body["players"]
    assert row == {"username": "player2",
                   "ratings": {"bullet": 1200, "blitz": 1500, "rapid": 1200, "classical": 1200},
                   "games": 2, "wins": 1, "draws": 1, "losses": 0}
    assert "secret@example.org" not in str(body)


async def test_a_child_is_shown_only_after_the_guardian_allows_it(
        client, db_session, club, letters, token_user_1):
    kid = await _kid(db_session, "young_one")
    await _join(client, club, kid)
    # The membership consent of task 36.2b first: the child joins.
    member_link = _link_token(letters[-1][2])
    assert client.post(f"{CLUBS}/guardian-confirm", json={"token": member_link}).status_code == 200
    key = client.post(f"{CLUBS}/{club['id']}/table/key", headers=_auth(token_user_1)).json()["key"]
    table = f"{PUBLIC}/clubs/{club['id']}/table"

    assert client.get(table, headers={"X-Club-Key": key}).json()["players"] == []   # a member, but not allowed yet
    status = client.get(f"{CLUBS}/{club['id']}/table", headers=_auth(token_user_1)).json()
    assert status["key_set"] is True and status["kids"] == 1 and status["kids_allowed"] == 0

    asked = client.post(f"{CLUBS}/{club['id']}/table/consents", headers=_auth(token_user_1)).json()
    assert asked == {"asked": 1, "pending": 0, "no_email": 0, "undeliverable": 0, "limited": 0}
    to, subject, body = letters[-1]
    assert to == "parent@example.org" and "AIK juniors" in subject and "/clubs/table-consent?token=" in body

    confirmed = client.post(f"{CLUBS}/table-consent-confirm", json={"token": _link_token(body)})
    assert confirmed.status_code == 200 and confirmed.json() == {"club": "AIK juniors", "username": "young_one"}
    assert [p["username"] for p in client.get(table, headers={"X-Club-Key": key}).json()["players"]] == ["young_one"]
    # The link works once.
    again = client.post(f"{CLUBS}/table-consent-confirm", json={"token": _link_token(body)})
    assert again.status_code == 400 and again.json()["detail"]["code"] == "email_link_invalid"


async def test_a_child_without_an_address_is_counted_not_mailed(client, db_session, club, letters, token_user_1):
    kid = await _kid(db_session, "no_mail_kid", email=None)
    # Membership as if the guardian had confirmed it (the join itself needs an address).
    from src.models.club import ClubMember

    db_session.add(ClubMember(club_id=club["id"], user_id=kid.id, pending_guardian=False))
    await db_session.commit()
    asked = client.post(f"{CLUBS}/{club['id']}/table/consents", headers=_auth(token_user_1)).json()
    assert asked == {"asked": 0, "pending": 0, "no_email": 1, "undeliverable": 0, "limited": 0} and letters == []


async def test_only_the_coach_manages_the_key_and_a_new_key_or_a_revoke_stops_the_old_one(
        client, club, test_user_2, token_user_1, token_user_2):
    await _join(client, club, test_user_2)
    assert client.post(f"{CLUBS}/{club['id']}/table/key", headers=_auth(token_user_2)).status_code == 403
    assert client.get(f"{CLUBS}/{club['id']}/table", headers=_auth(token_user_2)).status_code == 403
    table = f"{PUBLIC}/clubs/{club['id']}/table"

    first = client.post(f"{CLUBS}/{club['id']}/table/key", headers=_auth(token_user_1)).json()["key"]
    second = client.post(f"{CLUBS}/{club['id']}/table/key", headers=_auth(token_user_1)).json()["key"]
    assert first != second and first.startswith("rct_")
    assert client.get(table, headers={"X-Club-Key": first}).status_code == 404
    assert client.get(table, headers={"X-Club-Key": second}).status_code == 200

    assert client.delete(f"{CLUBS}/{club['id']}/table/key", headers=_auth(token_user_1)).status_code == 204
    assert client.get(table, headers={"X-Club-Key": second}).status_code == 404
    assert client.get(f"{CLUBS}/{club['id']}/table", headers=_auth(token_user_1)).json()["key_set"] is False


async def _allowed_kid(client, db_session, club_row: dict, letters, coach_token: str, name: str = "young_one") -> User:
    """A child member of the club whose guardian allowed the table."""
    kid = await _kid(db_session, name)
    await _join(client, club_row, kid)
    assert client.post(f"{CLUBS}/guardian-confirm", json={"token": _link_token(letters[-1][2])}).status_code == 200
    client.post(f"{CLUBS}/{club_row['id']}/table/consents", headers=_auth(coach_token))
    assert client.post(f"{CLUBS}/table-consent-confirm", json={"token": _link_token(letters[-1][2])}).status_code == 200
    return kid


async def test_asking_again_soon_sends_no_second_letter_and_says_so(client, db_session, club, letters, token_user_1):
    kid = await _kid(db_session, "waiting_kid")
    await _join(client, club, kid)
    client.post(f"{CLUBS}/guardian-confirm", json={"token": _link_token(letters[-1][2])})
    first = client.post(f"{CLUBS}/{club['id']}/table/consents", headers=_auth(token_user_1)).json()
    again = client.post(f"{CLUBS}/{club['id']}/table/consents", headers=_auth(token_user_1)).json()
    assert first["asked"] == 1 and again == {"asked": 0, "pending": 1, "no_email": 0, "undeliverable": 0, "limited": 0}
    assert sum(1 for _, subject, _ in letters if "AIK juniors" in subject and "results" in subject) == 1


async def test_the_coach_can_take_a_child_out_of_the_table(client, db_session, club, letters, token_user_1):
    await _allowed_kid(client, db_session, club, letters, token_user_1)
    key = client.post(f"{CLUBS}/{club['id']}/table/key", headers=_auth(token_user_1)).json()["key"]
    table = f"{PUBLIC}/clubs/{club['id']}/table"
    assert [p["username"] for p in client.get(table, headers={"X-Club-Key": key}).json()["players"]] == ["young_one"]
    assert client.get(f"{CLUBS}/{club['id']}/table", headers=_auth(token_user_1)).json()["allowed"] == ["young_one"]

    assert client.delete(f"{CLUBS}/{club['id']}/table/consents/young_one", headers=_auth(token_user_1)).status_code == 204
    assert client.get(table, headers={"X-Club-Key": key}).json()["players"] == []
    assert client.delete(f"{CLUBS}/{club['id']}/table/consents/nobody", headers=_auth(token_user_1)).status_code == 404


async def test_turning_kid_mode_off_clears_the_consent(client, db_session, club, letters, token_user_1):
    from sqlalchemy import select

    from src.core.security import get_password_hash
    from src.models.club import ClubMember

    kid = await _allowed_kid(client, db_session, club, letters, token_user_1)
    # A phrase, not a token-like string: the secret scan (gitleaks) takes those for keys.
    kid.hashed_password = get_password_hash(KID_PHRASE)
    await db_session.commit()
    kid_id, kid_token = kid.id, create_user_token(kid)
    # Through the real route: no guardian code on this account, so the password turns kid mode off.
    off = client.post("/api/v1/account/kid-mode", json={"enabled": False, "password": KID_PHRASE},
                      headers=_auth(kid_token))
    assert off.status_code == 200 and off.json()["kid_mode"] is False
    db_session.expire_all()
    member = await db_session.scalar(select(ClubMember).where(ClubMember.user_id == kid_id))
    assert member.table_consent_at is None


async def test_table_letters_have_their_own_daily_allowance(client, db_session, club, letters, token_user_1,
                                                            monkeypatch):
    from src.services import email_links

    # One letter of each kind per address a day: a table letter does not use up the membership one.
    monkeypatch.setattr(email_links, "CLUB_CONSENT_LETTERS_PER_DAY", 1)
    kid = await _kid(db_session, "allowance_kid")
    await _join(client, club, kid)   # the membership letter (1 of 1 for its purpose)
    client.post(f"{CLUBS}/guardian-confirm", json={"token": _link_token(letters[-1][2])})
    asked = client.post(f"{CLUBS}/{club['id']}/table/consents", headers=_auth(token_user_1)).json()
    assert asked["asked"] == 1 and asked["limited"] == 0


async def test_asking_for_kid_mode_again_keeps_the_consent(client, db_session, club, letters, token_user_1):
    """
    Task 39.50: kid mode asked again on an account already in it changes nothing, so it must not wipe the guardian's
    consent - with a guardian code set that request needs no password at all, and the child could reset the consents.
    """
    from sqlalchemy import select

    from src.core.security import get_password_hash
    from src.models.club import ClubMember

    kid = await _allowed_kid(client, db_session, club, letters, token_user_1)
    kid.kid_guardian_hash = get_password_hash("guardian phrase")
    await db_session.commit()
    kid_id, kid_token = kid.id, create_user_token(kid)
    again = client.post("/api/v1/account/kid-mode", json={"enabled": True}, headers=_auth(kid_token))
    assert again.status_code == 200 and again.json()["kid_mode"] is True
    db_session.expire_all()
    member = await db_session.scalar(select(ClubMember).where(ClubMember.user_id == kid_id))
    assert member.table_consent_at is not None


async def test_a_letter_of_an_earlier_kid_mode_period_gives_no_consent(client, db_session, club, letters,
                                                                       token_user_1):
    """
    Task 39.51: the mode turned off and on again starts a new period; a consent letter of the earlier one, not yet
    opened (maybe sent to another guardian), is spent and cannot allow the child in the table any more.
    """
    from sqlalchemy import select

    from src.core.security import get_password_hash
    from src.models.club import ClubMember

    kid = await _kid(db_session, "late_letter")
    await _join(client, club, kid)
    assert client.post(f"{CLUBS}/guardian-confirm", json={"token": _link_token(letters[-1][2])}).status_code == 200
    client.post(f"{CLUBS}/{club['id']}/table/consents", headers=_auth(token_user_1))
    old_letter = _link_token(letters[-1][2])
    kid.hashed_password = get_password_hash(KID_PHRASE)
    await db_session.commit()
    kid_id, kid_token = kid.id, create_user_token(kid)
    for enabled in (False, True):
        answer = client.post("/api/v1/account/kid-mode", json={"enabled": enabled, "password": KID_PHRASE},
                             headers=_auth(kid_token))
        assert answer.status_code == 200 and answer.json()["kid_mode"] is enabled
    late = client.post(f"{CLUBS}/table-consent-confirm", json={"token": old_letter})
    assert late.status_code == 400 and late.json()["detail"]["code"] == "email_link_invalid"
    db_session.expire_all()
    member = await db_session.scalar(select(ClubMember).where(ClubMember.user_id == kid_id))
    assert member.table_consent_at is None   # the late letter gave nothing


async def test_a_guardian_code_set_in_kid_mode_starts_a_new_period(client, db_session, club, letters, token_user_1):
    """Task 39.50: kid mode stays on, but a guardian code is set for the first time - a new period, consents cleared."""
    from sqlalchemy import select

    from src.core.security import get_password_hash
    from src.models.club import ClubMember

    kid = await _allowed_kid(client, db_session, club, letters, token_user_1)
    kid.hashed_password = get_password_hash(KID_PHRASE)
    await db_session.commit()
    kid_id, kid_token = kid.id, create_user_token(kid)
    member = await db_session.scalar(select(ClubMember).where(ClubMember.user_id == kid_id))
    assert member.table_consent_at is not None   # allowed before
    coded = client.post("/api/v1/account/kid-mode",
                        json={"enabled": True, "password": KID_PHRASE, "guardian_code": "a new guardian phrase"},
                        headers=_auth(kid_token))
    assert coded.status_code == 200 and coded.json()["kid_guardian_code"] is True
    db_session.expire_all()
    member = await db_session.scalar(select(ClubMember).where(ClubMember.user_id == kid_id))
    assert member.table_consent_at is None


async def test_the_guardians_are_asked_in_the_order_of_their_addresses_locks(client, db_session, club, letters,
                                                                             token_user_1):
    """
    Review of 39.246: each letter holds its address's lock (email_links._guardian_letter) until the transaction commits,
    so ask_consents asks in the order of the lock keys - not the members' order - and two requests never wait in a circle.
    """
    names = ["kid_a", "kid_b", "kid_c", "kid_d"]
    for name in names:
        kid = await _kid(db_session, name, f"{name}@example.org")
        db_session.add(ClubMember(club_id=club["id"], user_id=kid.id))
    await db_session.commit()
    by_key = sorted((f"{name}@example.org" for name in names), key=email_links.address_lock_key)
    assert by_key != sorted(by_key)                       # the keys' order is not the names' order, so this proves it
    client.post(f"{CLUBS}/{club['id']}/table/consents", headers=_auth(token_user_1))
    assert [to for to, _, _ in letters] == by_key
