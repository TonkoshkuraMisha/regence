# --- FILE: tests/test_moderation_transparency.py ---
"""
Task 36.5 (DSA): the public transparency report (the pure count and GET /moderation/transparency without sign-in), the
moderator's note in the statement of reasons, the fair-play flag notice, and the report limit per player.
"""

from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select

from src.models.moderation import Report
from src.models.social import Notification
from src.models.user import User
from src.services import moderation, moderation_report

# Moderators act only with two-step sign-in on (task 35.13): the test moderators have it.
TWO_STEP_ON = datetime(2026, 12, 1, tzinfo=UTC)

API = "/api/v1/moderation"
NOW = datetime(2026, 12, 2, 12, tzinfo=UTC)


def auth(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture
async def moderator(db_session):
    from src.core.security import create_user_token

    user = User(username="mod", hashed_password="x", is_moderator=True, totp_enabled_at=TWO_STEP_ON)
    db_session.add(user)
    await db_session.commit()
    return user, create_user_token(user)


def _report(kind: str, target: int, reason: str = "abuse", action: str | None = None, hours: float = 2,
            age_days: float = 1, reporter: int | None = None, subject: str | None = None) -> Report:
    created = NOW - timedelta(days=age_days)
    resolved = created + timedelta(hours=hours) if action else None
    return Report(kind=kind, reporter_id=reporter, target_id=target, reason=reason, subject=subject,
                  status="resolved" if action else "open", action=action, created_at=created, resolved_at=resolved)


async def test_transparency_counts_without_names(db_session, test_user_1, test_user_2):
    target = test_user_2.id
    db_session.add_all([
        _report("player", target, "abuse", "warn", hours=2, reporter=test_user_1.id),
        _report("content", target, "spam", "hide", hours=4, reporter=test_user_1.id, subject="post:1"),
        _report("message", target, "abuse", reporter=test_user_1.id),  # still open
        _report("held", target, "auto", "release", hours=1),
        _report("cheat_review", target, "cheating", "mark_cheater", hours=10),
        _report("appeal", target, "other", "clear_cheater", hours=5, reporter=target),
        _report("decision_appeal", target, "other", "dismiss", hours=3, reporter=target),
        _report("sponsor_claim", target, "other", "grant_sponsor", reporter=target),  # not moderation
        _report("player", target, "abuse", "warn", age_days=60, reporter=test_user_1.id),  # outside 30 days
    ])
    await db_session.commit()
    report = await moderation_report.transparency(db_session, 30, now=NOW)
    assert report["notices"] == 3 and report["notices_by_reason"] == {"abuse": 2, "spam": 1}
    assert report["automated"] == {"held": 1, "cheat_review": 1}
    assert report["decisions_by_action"] == {"warn": 1, "hide": 1, "release": 1, "mark_cheater": 1,
                                             "clear_cheater": 1, "dismiss": 1}
    assert report["appeals_filed"] == 2 and report["appeals_upheld"] == 1
    assert report["median_hours_to_decision"] == 3.0  # notices decided in 2 h and 4 h
    assert "player2" not in str(report)
    year = await moderation_report.transparency(db_session, 365, now=NOW)
    assert year["notices"] == 4


def test_transparency_is_open_and_takes_only_known_periods(client):
    response = client.get(f"{API}/transparency")
    assert response.status_code == 200 and response.json()["days"] == 30
    assert client.get(f"{API}/transparency?days=365").json()["days"] == 365
    assert client.get(f"{API}/transparency?days=7").status_code == 422


async def test_statement_of_reasons_carries_the_note_and_the_flag_is_announced(
        client, db_session, token_user_1, test_user_1, test_user_2, moderator):
    _, mod_token = moderator
    body = {"target": "player2", "kind": "player", "reason": "abuse", "comment": "rude"}
    report_id = client.post(f"{API}/reports", json=body, headers=auth(token_user_1)).json()["id"]
    client.post(f"{API}/reports/{report_id}/resolve", json={"action": "warn", "note": "insults in game 12"},
                headers=auth(mod_token))
    review = Report(kind="cheat_review", target_id=test_user_2.id, reason="cheating")
    db_session.add(review)
    await db_session.commit()
    client.post(f"{API}/reports/{review.id}/resolve", json={"action": "mark_cheater", "note": "engine match 98%"},
                headers=auth(mod_token))
    notes = (await db_session.execute(select(Notification).where(Notification.user_id == test_user_2.id)
                                      .order_by(Notification.id))).scalars().all()
    assert [(n.kind, n.payload["action"], n.payload["note"]) for n in notes] == [
        ("moderation_action", "warn", "insults in game 12"),
        (moderation.FAIR_PLAY_NOTICE, "mark_cheater", "engine match 98%")]


async def test_reports_have_their_own_limit(client, db_session, token_user_1, monkeypatch):
    monkeypatch.setattr(moderation, "REPORTS_PER_WINDOW", 2)
    names = []
    for i in range(3):
        user = User(username=f"target{i}", hashed_password="x")
        db_session.add(user)
        names.append(user.username)
    await db_session.commit()
    codes = [client.post(f"{API}/reports", json={"target": name, "kind": "player", "reason": "spam"},
                         headers=auth(token_user_1)).status_code for name in names]
    assert codes[:2] == [201, 201]
    third = client.post(f"{API}/reports", json={"target": names[2], "kind": "player", "reason": "spam"},
                        headers=auth(token_user_1))
    assert codes[2] == 429 and third.json()["detail"]["code"] == "too_many_reports"
