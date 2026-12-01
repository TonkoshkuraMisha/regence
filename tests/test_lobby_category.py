# --- FILE: tests/test_lobby_category.py ---
"""
The lobby filter by game type: lobby challenges and Live games carry the time-control ``category`` computed by the
server (``classify_time_control``), so the client filters by it without its own bounds.
"""

import pytest

from src.services.matchmaker import matchmaker

API = "/api/v1/profile"


@pytest.mark.parametrize(("base_ms", "inc_ms", "category"), [
    (60_000, 0, "bullet"),
    (180_000, 2_000, "blitz"),
    (600_000, 0, "rapid"),
    (1_800_000, 0, "classical"),
])
def test_queue_row_reports_the_category(client, test_user_1, token_user_1, base_ms, inc_ms, category):
    joined = client.post(
        f"{API}/matchmaking/join", json={"base_time_ms": base_ms, "increment_ms": inc_ms},
        headers={"Authorization": f"Bearer {token_user_1}"},
    )
    assert joined.json() == {"active": False, "queued": True}

    (row,) = client.get(f"{API}/matchmaking/queue").json()
    assert row["category"] == category


async def test_live_game_reports_the_category(client, db_session, test_user_1, test_user_2):
    await matchmaker.start_pvp_game(test_user_1.id, test_user_2.id, 60_000, 0, db=db_session)

    (game,) = client.get(f"{API}/games/live").json()
    assert game["category"] == "bullet"
