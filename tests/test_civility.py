# --- FILE: tests/test_civility.py ---
"""Respectful communication (task 30.3): a pre-send filter, holding until a moderator reviews, a one-step report on text,
restrictions for newcomers and offenders, hiding conversations."""

from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select

from src.models.moderation import Report
from src.models.social import DirectMessage, Post
from src.models.user import User
from src.services import civility
from tests.moderators import ACTING_MODERATOR

MSG = "/api/v1/messages"
FEED = "/api/v1/feed"
MOD = "/api/v1/moderation"


def auth(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture
async def moderator(db_session):
    from src.core.security import create_user_token

    user = User(username="mod", hashed_password="x", **ACTING_MODERATOR)
    db_session.add(user)
    await db_session.commit()
    return create_user_token(user)


@pytest.fixture(autouse=True)
async def veterans(db_session, test_user_1, test_user_2):
    """The test players are "old" so that newcomer restrictions do not interfere with the other checks."""
    for user in (test_user_1, test_user_2):
        user.created_at = datetime.now(UTC) - timedelta(days=30)
    await db_session.commit()


@pytest.mark.parametrize("text", [
    "ти ідіот", "Ти ІДІООООТ!", "you are an idiot", "f*ck off".replace("*", "u"),
    "кил yourself".replace("кил", "kill"), "дeбіл",  # Latin "e" inside a Cyrillic word
    "вбий себе",
])
def test_offensive_texts(text):
    assert civility.offensive(text) is True


@pytest.mark.parametrize("text", [
    "Чудова партія!", "коливання в ендшпілі", "застрахуй туру", "Great game, well played", "лохматий кінь",
    "assess the position", "Scunthorpe", "",
])
def test_harmless_texts(text):
    assert civility.offensive(text) is False


async def test_dm_flagged_then_held_until_released(client, token_user_1, token_user_2, moderator, db_session):
    flagged = client.post(f"{MSG}/with/player2", json={"body": "ти ідіот"}, headers=auth(token_user_1))
    assert flagged.status_code == 409 and flagged.json()["detail"]["code"] == "text_flagged"
    sent = client.post(f"{MSG}/with/player2", json={"body": "ти ідіот", "send_anyway": True}, headers=auth(token_user_1))
    assert sent.status_code == 200 and sent.json()["held"] is True
    # The sender sees their own held message, the recipient does not (and does not count it as unread).
    assert [m["held"] for m in client.get(f"{MSG}/with/player2", headers=auth(token_user_1)).json()["messages"]] == [True]
    assert client.get(f"{MSG}/with/player1", headers=auth(token_user_2)).json()["messages"] == []
    assert client.get(f"{MSG}/unread", headers=auth(token_user_2)).json() == {"unread": 0}

    queue = client.get(f"{MOD}/queue", headers=auth(moderator)).json()["reports"]
    assert [(r["kind"], r["subject"], r["message_text"], r["target"]) for r in queue] == [
        ("held", f"dm:{sent.json()['id']}", "ти ідіот", "player1")]
    client.post(f"{MOD}/reports/{queue[0]['id']}/resolve", json={"action": "release"}, headers=auth(moderator))
    released = client.get(f"{MSG}/with/player1", headers=auth(token_user_2)).json()["messages"]
    assert [m["body"] for m in released] == ["ти ідіот"]


async def test_held_post_and_comment_then_hidden(client, token_user_1, token_user_2, moderator, db_session):
    refused = client.post(FEED, json={"body": "всі дебіли"}, headers=auth(token_user_1))
    assert refused.json()["detail"]["code"] == "text_flagged"
    held = client.post(FEED, json={"body": "всі дебіли", "send_anyway": True}, headers=auth(token_user_1)).json()
    assert held["held"] is True
    assert client.get(f"{FEED}/user/player1").json()["posts"] == []           # not visible to others
    assert [p["held"] for p in client.get(f"{FEED}/user/player1", headers=auth(token_user_1)).json()["posts"]] == [True]

    post_id = client.post(FEED, json={"body": "A beautiful study"}, headers=auth(token_user_1)).json()["id"]
    comment = client.post(f"{FEED}/posts/{post_id}/comments", json={"body": "курва", "send_anyway": True},
                          headers=auth(token_user_2)).json()
    assert comment["held"] is True
    assert client.get(f"{FEED}/posts/{post_id}", headers=auth(token_user_1)).json()["comments"] == []

    queue = client.get(f"{MOD}/queue", headers=auth(moderator)).json()["reports"]
    assert sorted(r["subject"] for r in queue) == sorted([f"post:{held['id']}", f"comment:{comment['id']}"])
    for report in queue:
        client.post(f"{MOD}/reports/{report['id']}/resolve", json={"action": "hide"}, headers=auth(moderator))
    post = await db_session.get(Post, held["id"])
    await db_session.refresh(post)
    assert post.hidden_at is not None and post.held is False
    assert client.get(f"{FEED}/posts/{post_id}", headers=auth(token_user_2)).json()["comments"] == []


async def test_text_report_in_one_step(client, token_user_1, token_user_2, moderator, db_session):
    message = client.post(f"{MSG}/with/player2", json={"body": "give me the game"}, headers=auth(token_user_1)).json()
    subject = f"dm:{message['id']}"
    own = client.post(f"{MOD}/reports/text", json={"subject": subject}, headers=auth(token_user_1))
    assert own.json()["detail"]["code"] == "report_self"
    created = client.post(f"{MOD}/reports/text", json={"subject": subject, "reason": "spam"}, headers=auth(token_user_2))
    assert created.status_code == 201
    again = client.post(f"{MOD}/reports/text", json={"subject": subject}, headers=auth(token_user_2))
    assert again.status_code == 409
    bad = client.post(f"{MOD}/reports/text", json={"subject": "game:1"}, headers=auth(token_user_2))
    assert bad.status_code == 422
    [report] = (await db_session.execute(select(Report).where(Report.kind == "content"))).scalars().all()
    assert (report.subject, report.message_text, report.reason) == (subject, "give me the game", "spam")

    queue = client.get(f"{MOD}/queue", headers=auth(moderator)).json()["reports"]
    client.post(f"{MOD}/reports/{queue[0]['id']}/resolve", json={"action": "warn"}, headers=auth(moderator))
    assert await db_session.scalar(select(DirectMessage.id).where(DirectMessage.id == message["id"])) is None
    # After a warning the player is restricted for a month.
    user = await db_session.scalar(select(User).where(User.username == "player1"))
    assert await civility.restricted(db_session, user) is True


async def test_someone_elses_message_cannot_be_reported_by_outsider(client, token_user_1, token_user_2, db_session):
    from src.core.security import create_user_token

    outsider = User(username="player3", hashed_password="x", created_at=datetime.now(UTC) - timedelta(days=30))
    db_session.add(outsider)
    await db_session.commit()
    message = client.post(f"{MSG}/with/player2", json={"body": "hello"}, headers=auth(token_user_1)).json()
    peek = client.post(f"{MOD}/reports/text", json={"subject": f"dm:{message['id']}"},
                       headers=auth(create_user_token(outsider)))
    assert peek.status_code == 404


async def test_newcomer_quota(client, token_user_1, test_user_1, db_session, monkeypatch):
    test_user_1.created_at = datetime.now(UTC) - timedelta(hours=2)
    await db_session.commit()
    monkeypatch.setitem(civility.QUOTAS, "post", 2)
    for n in range(2):
        assert client.post(FEED, json={"body": f"#{n}"}, headers=auth(token_user_1)).status_code == 201
    limited = client.post(FEED, json={"body": "#3"}, headers=auth(token_user_1))
    assert limited.status_code == 429
    assert limited.json()["detail"]["code"] == "posting_limited" and limited.json()["detail"]["params"] == {"limit": 2}


async def test_everyone_has_a_daily_quota_and_it_frees_after_a_day(client, token_user_1, test_user_1, test_user_2,
                                                                     db_session, monkeypatch):
    # Owner decision 15.12.2026: a long-standing player is not "restricted", yet one day holds at most DAILY_QUOTAS.
    test_user_1.created_at = datetime.now(UTC) - timedelta(days=400)
    await db_session.commit()
    monkeypatch.setitem(civility.DAILY_QUOTAS, "dm", 2)
    for n in range(2):
        assert client.post(f"{MSG}/with/player2", json={"body": f"#{n}"}, headers=auth(token_user_1)).status_code == 200
    limited = client.post(f"{MSG}/with/player2", json={"body": "#3"}, headers=auth(token_user_1))
    assert limited.status_code == 429
    assert limited.json()["detail"] == {"code": "posting_daily_limit", "params": {"limit": 2},
                                        "message": "You can send at most 2 of these in a day - try again tomorrow"}
    # Time is the input: a day and a minute later the same two messages no longer count.
    later = datetime.now(UTC) + civility.DAILY_WINDOW + timedelta(minutes=1)
    await civility.check_quota(db_session, test_user_1, "dm", now=later)
    with pytest.raises(civility.DomainError) as refused:
        await civility.check_quota(db_session, test_user_1, "dm", now=later - timedelta(minutes=2))
    assert refused.value.code == "posting_daily_limit"
    await db_session.rollback()


async def test_hide_conversation_until_new_message(client, token_user_1, token_user_2):
    client.post(f"{MSG}/with/player1", json={"body": "1"}, headers=auth(token_user_2))
    assert client.post(f"{MSG}/with/player2/hide", headers=auth(token_user_1)).json() == {"unread": 0}
    assert client.get(MSG, headers=auth(token_user_1)).json()["conversations"] == []
    client.post(f"{MSG}/with/player1", json={"body": "2"}, headers=auth(token_user_2))
    [talk] = client.get(MSG, headers=auth(token_user_1)).json()["conversations"]
    assert (talk["last"]["body"], talk["unread"]) == ("2", 1)


async def test_the_newcomer_window_follows_the_injected_clock(db_session):
    """Cold audit 16.12, #3: check_quota takes `now`, and restricted() must judge by the same moment, not the wall
    clock - a newcomer stops being one NEWCOMER_DAYS after registration, at the time the quota is checked."""
    joined = datetime(2026, 12, 1, 12, tzinfo=UTC)
    user = User(username="newcomer_clock", hashed_password="x", created_at=joined)
    db_session.add(user)
    await db_session.commit()
    day = timedelta(days=civility.NEWCOMER_DAYS)
    assert await civility.restricted(db_session, user, now=joined + day - timedelta(minutes=1)) is True
    assert await civility.restricted(db_session, user, now=joined + day + timedelta(minutes=1)) is False
