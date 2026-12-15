"""
A moderator's communication ban covers every text other players read (task 46.9, S-1 of the consistency review of
09.12.2026). It was checked in the game chat, direct messages, the feed and the study chat, but not in a club's name,
description and homework, a team's name or a study question - a banned player kept writing there.
moderation.ensure_may_write is the one check (code writing_banned); a study question also gets the insult filter the
study chat has (study_text_flagged).
"""

from datetime import UTC, datetime, timedelta

import pytest

from src.core.errors import DomainError
from src.services import clubs, league

API = "/api/v1/study"


def auth(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


async def _ban(db_session, user) -> None:
    user.chat_banned_until = datetime.now(UTC) + timedelta(days=1)
    await db_session.commit()


async def test_a_banned_player_cannot_name_a_club_or_a_team(db_session, test_user_1):
    club = await clubs.create(db_session, test_user_1, name="Morning tactics", about="Fridays")
    await _ban(db_session, test_user_1)
    for write in (lambda: clubs.create(db_session, test_user_1, name="Evening tactics", about=None),
                  lambda: clubs.update(db_session, test_user_1, club["id"], name="Renamed", about="New"),
                  lambda: clubs.assign(db_session, test_user_1, club["id"], title="Forks", note="Do it", due_at=None,
                                       items=[{"kind": "theme", "id": "fork"}]),
                  lambda: league.create_team(db_session, test_user_1, "Night owls")):
        with pytest.raises(DomainError) as refused:
            await write()
        assert refused.value.code == "writing_banned"


async def test_a_study_question_follows_the_ban_and_the_insult_filter(client, db_session, test_user_1, token_user_1):
    code = client.post(API, headers=auth(token_user_1)).json()["code"]
    insult = client.post(f"{API}/{code}/question", headers=auth(token_user_1),
                         json={"kind": "move", "prompt": "you idiot", "correct": ["e2e4"]})
    assert insult.status_code == 400 and insult.json()["detail"]["code"] == "study_text_flagged"
    await _ban(db_session, test_user_1)
    banned = client.post(f"{API}/{code}/question", headers=auth(token_user_1),
                         json={"kind": "move", "prompt": "Your move?", "correct": ["e2e4"]})
    assert banned.status_code == 403 and banned.json()["detail"]["code"] == "writing_banned"


def test_a_ban_refusal_names_its_end_and_a_lapsed_ban_refuses_nothing():
    """ensure_may_write (task 46.9): writing_banned carries until; a ban past its end (an injected clock) is no ban."""
    from datetime import UTC, datetime, timedelta

    import pytest

    from src.core.errors import DomainError
    from src.models.user import User
    from src.services import moderation

    end = datetime(2026, 12, 20, 10, 0, tzinfo=UTC)
    user = User(username="banned", hashed_password="x", chat_banned_until=end.replace(tzinfo=None))
    assert moderation.ban_until(user, now=end - timedelta(minutes=1)) == end.isoformat()
    assert moderation.ban_until(user, now=end) is None
    assert moderation.chat_banned(user, now=end + timedelta(days=1)) is False
    with pytest.raises(DomainError) as refusal:
        moderation.ensure_may_write(User(username="b2", hashed_password="x",
                                         chat_banned_until=datetime.now(UTC) + timedelta(hours=1)))
    assert refusal.value.code == "writing_banned" and "until" in refusal.value.params
