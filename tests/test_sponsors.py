"""
Supporting the project and the sponsor badge (task 25.4, src/services/sponsors.py): the ways come from the setting and
are checked; a guest sees them; a claim goes to the moderators' queue, the moderator's grant_sponsor gives the badge,
which then shows in the profile, the leaderboard and the player search; grant_sponsor is refused on other requests; the
claims and the badge are in the export and are erased with the account.
"""

from datetime import UTC, datetime

import pytest
from sqlalchemy import select

from src.core.config import settings
from src.models.moderation import Report
from src.services import account, sponsors

# Moderators act only with two-step sign-in on (task 35.13): the test moderators have it.
TWO_STEP_ON = datetime(2026, 12, 1, tzinfo=UTC)

API = "/api/v1/support"
METHODS = [
    {"kind": "patreon", "url": "https://www.patreon.com/regence"},
    {"kind": "crypto", "network": "btc", "address": "bc1qexample"},
    {"kind": "crypto", "network": "BTC", "address": "bc1qduplicate"},
    {"kind": "patreon", "url": "http://insecure.example"},
    {"kind": "unknown", "url": "https://example.com"},
]


def _auth(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture
def ways(monkeypatch):
    monkeypatch.setattr(settings, "SUPPORT_METHODS", METHODS)


def test_ways_are_checked(ways):
    assert sponsors.methods() == [
        {"key": "patreon", "kind": "patreon", "url": "https://www.patreon.com/regence"},
        {"key": "crypto:BTC", "kind": "crypto", "network": "BTC", "address": "bc1qexample"},
    ]


async def test_a_claim_granted_by_a_moderator_gives_the_badge(client, ways, token_user_1, token_user_2, test_user_1,
                                                               test_user_2, db_session):
    guest = client.get(API).json()
    assert [m["key"] for m in guest["methods"]] == ["patreon", "crypto:BTC"] and guest["claims"] == []

    bad = client.post(f"{API}/claims", json={"method": "crypto:ETH", "reference": "0xabc"}, headers=_auth(token_user_1))
    assert bad.status_code == 400 and bad.json()["detail"]["code"] == "sponsor_claim_invalid"
    made = client.post(f"{API}/claims", json={"method": "crypto:BTC", "reference": "  tx  123 "},
                       headers=_auth(token_user_1))
    assert made.status_code == 201
    again = client.post(f"{API}/claims", json={"method": "patreon", "reference": "me"}, headers=_auth(token_user_1))
    assert again.status_code == 409
    mine = client.get(API, headers=_auth(token_user_1)).json()
    assert mine["claims"][0]["reference"] == "tx 123" and mine["claims"][0]["status"] == "open" and not mine["sponsor"]

    test_user_2.is_moderator = True

    test_user_2.totp_enabled_at = TWO_STEP_ON  # moderators act only with two-step sign-in (35.13)
    await db_session.commit()
    queue = client.get("/api/v1/moderation/queue", headers=_auth(token_user_2)).json()["reports"]
    claim = next(item for item in queue if item["kind"] == "sponsor_claim")
    assert claim["subject"] == "crypto:BTC" and claim["comment"] == "tx 123"
    granted = client.post(f"/api/v1/moderation/reports/{claim['id']}/resolve", json={"action": "grant_sponsor"},
                          headers=_auth(token_user_2))
    assert granted.status_code == 200

    assert client.get("/api/v1/profile/player1", headers=_auth(token_user_2)).json()["sponsor"] is True
    me = client.get("/api/v1/profile/me", headers=_auth(token_user_1)).json()
    assert me["sponsor"] is True and me["sponsor_since"]
    board = client.get("/api/v1/profile/leaderboard").json()
    assert {row["username"]: row["sponsor"] for row in board} == {"player1": True, "player2": False}
    found = client.get("/api/v1/social/search", params={"q": "player"}, headers=_auth(token_user_2)).json()["players"]
    assert {p["username"]: p["sponsor"] for p in found}["player1"] is True


async def test_grant_sponsor_is_only_for_sponsor_claims(client, token_user_1, token_user_2, test_user_2, db_session):
    test_user_2.is_moderator = True
    test_user_2.totp_enabled_at = TWO_STEP_ON  # moderators act only with two-step sign-in (35.13)
    await db_session.commit()
    report = client.post("/api/v1/moderation/reports", json={"target": "player2", "reason": "spam"},
                         headers=_auth(token_user_1))
    assert report.status_code == 201, report.text
    refused = client.post(f"/api/v1/moderation/reports/{report.json()['id']}/resolve", json={"action": "grant_sponsor"},
                          headers=_auth(token_user_2))
    assert refused.json()["detail"]["code"] == "report_invalid"


async def test_claims_and_badge_are_exported_and_erased(ways, test_user_1, db_session):
    await sponsors.claim(db_session, test_user_1, "patreon", "my patreon name")
    exported = await account.export_data(db_session, test_user_1)
    assert exported["sponsor_claims"][0]["method"] == "patreon" and exported["profile"]["sponsor_since"] is None
    await account.anonymise(db_session, test_user_1)
    assert (await db_session.execute(select(Report).where(Report.kind == "sponsor_claim"))).scalars().all() == []
    assert test_user_1.sponsor_since is None
