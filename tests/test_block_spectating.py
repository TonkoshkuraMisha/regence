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
