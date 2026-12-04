"""
Task 41.10: the owner pauses a heavy feature during an incident and announces maintenance without a deploy - a paused
route answers 503 feature_paused, the rest keeps working; the banner time reaches every page through /site-status.
"""

import importlib.util
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from src.services import switches

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "site_switches.py"


@pytest.fixture(autouse=True)
def fresh_switch_cache():
    switches.forget_cache()
    yield
    switches.forget_cache()


def _script():
    spec = importlib.util.spec_from_file_location("site_switches", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def auth(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


async def test_a_paused_import_answers_503_and_resumes(client, token_user_1):
    script = _script()
    assert await script.main("pause", "game_import") == ["paused: game_import"]
    paused = client.post("/api/v1/imports/pgn", json={"pgn": "1. e4 e5"}, headers=auth(token_user_1))
    assert paused.status_code == 503 and paused.json()["detail"]["code"] == "feature_paused"
    # Other parts of the site go on.
    assert client.get("/api/v1/imports/games", headers=auth(token_user_1)).status_code == 200

    await script.main("resume", "game_import")
    resumed = client.post("/api/v1/imports/pgn", json={"pgn": "1. e4 e5"}, headers=auth(token_user_1))
    assert resumed.status_code != 503


async def test_arenas_and_analysis_have_their_switches(client, token_user_1):
    await switches.pause("arenas")
    await switches.pause("game_analysis")
    assert client.post("/api/v1/arenas/1/join", headers=auth(token_user_1)).json()["detail"]["code"] == "feature_paused"
    assert client.post("/api/v1/analysis/game/1", headers=auth(token_user_1)).json()["detail"]["code"] == "feature_paused"
    with pytest.raises(KeyError):
        await switches.pause("no_such_switch")


async def test_the_banner_shows_the_announced_maintenance_until_it_passes(client):
    script = _script()
    assert client.get("/api/v1/site-status").json() == {"maintenance_at": None}
    soon = (datetime.now(UTC) + timedelta(hours=2)).replace(microsecond=0)
    await script.main("announce", soon.isoformat())
    assert datetime.fromisoformat(client.get("/api/v1/site-status").json()["maintenance_at"]) == soon
    status = await script.main("status", None)
    assert any(line.startswith("maintenance: ") and "none" not in line for line in status)
    await script.main("clear", None)
    assert client.get("/api/v1/site-status").json() == {"maintenance_at": None}
    await switches.announce(datetime.now(UTC) - timedelta(minutes=1))  # a moment in the past is not shown
    assert client.get("/api/v1/site-status").json() == {"maintenance_at": None}
