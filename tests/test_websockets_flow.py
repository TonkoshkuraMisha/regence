# --- FILE: tests/test_websockets_flow.py ---

import json

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from tests.state_setup import add_move_row


@pytest.mark.parametrize("query", ["ticket=invalid_ticket", "token=some.jwt.token"])
def test_websocket_unauthorized_access(client: TestClient, query: str):
    """Without a valid one-time ticket the connection is closed with 1008 (a JWT in the URL is no longer accepted)."""
    with (
        pytest.raises(WebSocketDisconnect) as exc_info,
        client.websocket_connect(f"/api/v1/ws/matchmaking?{query}") as websocket,
    ):
        websocket.receive_json()
    assert exc_info.value.code == 1008


@pytest.mark.asyncio
async def test_premove_telemetry_saved_and_bot_thinking_time():
    """Checks that the is_premove=True flag is stored in Redis telemetry and the bot's move time is computed."""
    import chess

    from src.api.bots import calculate_authentic_thinking_time_ms
    from src.services.game_state import state_manager

    game_id = 999123
    await state_manager.redis.delete(f"game:{game_id}:moves")

    await add_move_row(game_id, {
        "player_id": 1,
        "move_number": 1,
        "notation": "g1f3",
        "san": "Nf3",
        "fen_after": chess.Board().fen(),
        "time_taken_ms": 0,
        "window_blurred_before_move": False,
        "is_premove": True,
        "network_lag_ms": 5,
    })

    raw_moves = await state_manager.redis.lrange(f"game:{game_id}:moves", 0, -1)
    assert len(raw_moves) == 1
    saved = json.loads(raw_moves[0])
    assert saved["is_premove"] is True
    assert saved["time_taken_ms"] == 0

    # Timing check: Morphy from the book thinks faster than Paulsen calculating
    board = chess.Board()
    morphy_book_ms = calculate_authentic_thinking_time_ms("morphy", board, "e2e4", "book")
    paulsen_engine_ms = calculate_authentic_thinking_time_ms("paulsen", board, "e2e4", "engine")
    assert 200 <= morphy_book_ms < paulsen_engine_ms <= 3000


@pytest.mark.asyncio
async def test_rematch_swaps_colors(db_session):
    """Checks that accepting a rematch creates a new game with swapped colors (white_id <-> black_id)."""
    from src.api.websockets import create_rematch_game
    from src.models.user import User
    from src.services.game_state import state_manager

    p1 = User(
        username="rematch_p1", hashed_password="pw", bullet_rating=1600,
        blitz_rating=1600, rapid_rating=1600, classical_rating=1600
    )
    p2 = User(
        username="rematch_p2", hashed_password="pw", bullet_rating=1650,
        blitz_rating=1650, rapid_rating=1650, classical_rating=1650
    )
    db_session.add_all([p1, p2])
    await db_session.commit()
    await db_session.refresh(p1)
    await db_session.refresh(p2)

    prev_state = {
        "white_id": str(p1.id),
        "black_id": str(p2.id),
        "base_time_ms": "300000",
        "increment_ms": "3000",
    }

    rematch_info = await create_rematch_game(db_session, prev_state)
    assert rematch_info["white_id"] == p2.id
    assert rematch_info["black_id"] == p1.id
    assert rematch_info["base_time_ms"] == 300000
    assert rematch_info["increment_ms"] == 3000

    new_state = await state_manager.get_game_state(rematch_info["game_id"])
    assert int(new_state["white_id"]) == p2.id
    assert int(new_state["black_id"]) == p1.id


@pytest.mark.asyncio
async def test_spectator_receives_live_moves_and_chat():
    """Checks spectator subscription to a game and the broadcast of moves and chat messages."""
    from src.api.websockets import broadcast_to_game_participants_and_spectators
    from src.services.connection_manager import manager

    received: dict[int, list[dict]] = {}

    async def fake_send(message: dict, user_id: int):
        received.setdefault(user_id, []).append(message)

    orig_send = manager.send_personal_message
    manager.send_personal_message = fake_send
    try:
        game_id = 777001
        white_id, black_id, spectator_id = 11, 22, 33
        await manager.add_spectator(game_id, spectator_id)

        move_event = {"event": "move_made", "game_id": game_id, "san": "e4"}
        await broadcast_to_game_participants_and_spectators(game_id, white_id, black_id, move_event)
        await manager.settle_spectators()             # spectators are sent to in the background (task 39.40)

        assert received[white_id][0]["san"] == "e4"
        assert received[black_id][0]["san"] == "e4"
        assert received[spectator_id][0]["san"] == "e4"

        chat_event = {"event": "chat_message", "game_id": game_id, "sender": "Spectator", "text": "👏 Nice move!"}
        await broadcast_to_game_participants_and_spectators(game_id, white_id, black_id, chat_event)
        await manager.settle_spectators()
        assert received[spectator_id][1]["event"] == "chat_message"
        assert received[white_id][1]["text"] == "👏 Nice move!"

        await manager.remove_spectator(game_id, spectator_id)
    finally:
        manager.send_personal_message = orig_send
