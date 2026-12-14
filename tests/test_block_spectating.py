"""
A block closes watching too (task 45.16, A-8): a blocked player could follow the blocker's live game through its link.
The refusal is the one of a finished game, so the block itself is not told.
"""

from src.models.social import Block
from src.models.user import User
from src.services.game_state import state_manager


async def test_a_blocked_player_cannot_watch_the_blockers_game(client, db_session, monkeypatch):
    from src.api.deps import get_current_user_ws
    from src.main import app

    blocker, other, watcher = (User(username=n, hashed_password="x") for n in ("blocker_b", "other_b", "watcher_b"))
    db_session.add_all([blocker, other, watcher])
    await db_session.flush()
    db_session.add(Block(blocker_id=blocker.id, blocked_id=watcher.id))
    await db_session.commit()
    await state_manager.initialize_game(game_id=611, white_id=blocker.id, black_id=other.id, base_time_ms=60000,
                                        increment_ms=0)

    async def as_watcher():
        return watcher

    monkeypatch.setitem(app.dependency_overrides, get_current_user_ws, as_watcher)
    with client.websocket_connect("/api/v1/ws/matchmaking?ticket=unused") as ws:
        assert ws.receive_json()["event"] == "connected"
        ws.send_json({"action": "spectate_game", "game_id": 611, "v": 1})
        answer = ws.receive_json()
        while answer.get("event") not in ("error", "spectate_started"):
            answer = ws.receive_json()
        assert answer == {**answer, "event": "error", "code": "spectate_unavailable"}


async def test_blocking_a_watcher_takes_the_view_away_mid_game(client, db_session):
    """
    Audit 39.84: spectate_game checks a block only on entry; a player blocked after they began watching kept getting
    the blocker's moves and free chat. The block now removes them from the blocker's live game (and the blocker from
    theirs), with the finished-game refusal; another spectator stays.
    """
    from src.api import websockets as ws_module
    from src.core.security import create_user_token

    blocker, other, watcher, bystander = users = [User(username=n, hashed_password="x")
                                                  for n in ("blocker_m", "other_m", "watcher_m", "bystander_m")]
    db_session.add_all(users)
    await db_session.commit()
    await state_manager.initialize_game(game_id=612, white_id=blocker.id, black_id=other.id, base_time_ms=60000,
                                        increment_ms=0)
    for spectator in (watcher, bystander):   # sockets that stay open (the WS test runner's close ends spectating)
        assert await ws_module.manager.add_spectator(612, spectator.id)
    assert await ws_module.manager.get_spectator_ids(612) == {watcher.id, bystander.id}

    response = client.post(f"/api/v1/messages/block/{watcher.username}",
                           headers={"Authorization": f"Bearer {create_user_token(blocker)}"})

    assert response.status_code == 200
    assert await ws_module.manager.get_spectator_ids(612) == {bystander.id}


async def test_a_block_still_answers_as_done_when_the_spectator_sweep_fails(client, db_session, monkeypatch):
    """The review of #1013: the block is stored before the sweep; Redis down in the sweep must not turn it into a 500."""
    from src.core.security import create_user_token
    from src.services import kid_watchers

    blocker, watcher = users = [User(username=n, hashed_password="x") for n in ("blocker_r", "watcher_r")]
    db_session.add_all(users)
    await db_session.commit()

    async def redis_down(*args, **kwargs):
        raise ConnectionError("redis is down")

    monkeypatch.setattr(kid_watchers, "drop_blocked_spectators", redis_down)
    response = client.post(f"/api/v1/messages/block/{watcher.username}",
                           headers={"Authorization": f"Bearer {create_user_token(blocker)}"})
    assert response.status_code == 200
    assert watcher.username in response.json()["blocked"]
