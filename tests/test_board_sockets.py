"""
Boards, not tabs (task 45.13, cold review 08.12, A-2, A-3, A-5). Every signed-in tab holds a socket (task 44.1), so:
- leaving the last board - the board tab closed or the page left for another one - tells the game the player left and
  takes the lobby challenge down, even while other tabs of the site stay open;
- a board that comes back within BOARD_GRACE_S (a reload, a remount) shows the opponent nothing;
- for a client that announces its boards, a new plain tab never says "back" (review of #817); a client that does not
  keeps the old rules - any new socket is back, closing the last socket is the disconnect;
- the socket caps bound all sockets and a board is never refused;
- one heartbeat write per player and key, however many tabs.
"""

import asyncio

import pytest

from src.core.config import settings
from src.services import connection_manager as cm
from src.services.connection_manager import ConnectionManager


class _Socket:
    def __init__(self, ip: str = "10.0.0.1"):
        self.client = type("Client", (), {"host": ip})()

    async def accept(self) -> None:
        return None

    async def send_text(self, text: str) -> None:
        return None

    async def close(self, code: int = 1000) -> None:
        return None


@pytest.fixture
def heard(monkeypatch):
    """What the game, the lobby and spectating heard, in order."""
    log: list[str] = []
    from src.services.game_state import state_manager
    from src.services.matchmaker import matchmaker

    def record(name: str):
        async def call(*args, **kwargs):
            log.append(name)
        return call

    monkeypatch.setattr(state_manager, "handle_player_disconnect", record("left"))
    monkeypatch.setattr(state_manager, "handle_player_reconnect", record("back"))
    monkeypatch.setattr(matchmaker, "leave_queue", record("queue_left"))
    monkeypatch.setattr(ConnectionManager, "remove_user_from_all_spectating", record("spectating_left"))
    return log


@pytest.fixture
def manager(monkeypatch) -> ConnectionManager:
    monkeypatch.setattr(cm, "BOARD_GRACE_S", 0)
    worker = ConnectionManager()
    monkeypatch.setattr(worker, "_ensure_background_tasks", lambda: None)
    return worker


LEFT = ["spectating_left", "queue_left", "left"]


async def test_leaving_the_last_board_is_a_disconnect_while_another_tab_stays(manager, heard):
    board, leaderboard = _Socket(), _Socket()
    await manager.connect(board, 7, announces_boards=True)
    await manager.connect(leaderboard, 7, announces_boards=True)
    await manager.set_board(board, 7, True)
    heard.clear()

    await manager.disconnect(7, board)                  # the board tab is closed; the leaderboard tab stays

    assert await manager.is_user_online(7)              # still online for the status dot
    assert heard == LEFT


async def test_leaving_the_board_page_in_the_same_tab_and_coming_back(manager, heard):
    tab = _Socket()
    await manager.connect(tab, 7, announces_boards=True)
    await manager.set_board(tab, 7, True)
    heard.clear()

    await manager.set_board(tab, 7, False)              # the player went to another page of the site
    await manager.settle_boards()
    assert heard == LEFT
    heard.clear()
    await manager.set_board(tab, 7, True)               # and back to the board
    assert heard == ["back"]


async def test_a_new_plain_tab_does_not_bring_the_player_back(manager, heard):
    """The review of #817: a player away from every board opens /settings - the opponent keeps the "left" mark."""
    tab = _Socket()
    await manager.connect(tab, 7, announces_boards=True)
    await manager.set_board(tab, 7, True)
    await manager.set_board(tab, 7, False)
    await manager.settle_boards()
    heard.clear()
    await manager.connect(_Socket(), 7, announces_boards=True)
    assert heard == []


async def test_a_reloaded_board_within_the_grace_shows_the_opponent_nothing(manager, heard, monkeypatch):
    monkeypatch.setattr(cm, "BOARD_GRACE_S", 0.2)
    old, other = _Socket(), _Socket()
    await manager.connect(old, 7, announces_boards=True)
    await manager.connect(other, 7, announces_boards=True)
    await manager.set_board(old, 7, True)
    heard.clear()

    async def reload() -> None:
        await asyncio.sleep(0.05)
        fresh = _Socket()
        await manager.connect(fresh, 7, announces_boards=True)
        await manager.set_board(fresh, 7, True)

    await asyncio.gather(manager.disconnect(7, old), reload())
    assert "left" not in heard and "queue_left" not in heard


async def test_another_board_keeps_the_player_at_the_game(manager, heard):
    first, second = _Socket(), _Socket()
    for tab in (first, second):
        await manager.connect(tab, 7, announces_boards=True)
        await manager.set_board(tab, 7, True)
    heard.clear()
    await manager.disconnect(7, first)
    assert heard == []


async def test_a_client_that_never_says_board_keeps_the_old_rules(manager, heard):
    one, two = _Socket(), _Socket()
    await manager.connect(one, 7)
    assert heard == ["back"]                            # any new socket is back, as before
    await manager.connect(two, 7)
    heard.clear()
    await manager.disconnect(7, one)
    assert heard == []                                  # a tab is still open
    await manager.disconnect(7, two)
    assert heard == LEFT


async def test_idle_tabs_never_keep_a_board_out(manager, heard, monkeypatch):
    monkeypatch.setattr(settings, "WS_MAX_SOCKETS_PER_USER", 12)
    for _ in range(11):                                 # eleven idle tabs of the site
        await manager.connect(_Socket(), 1, announces_boards=True)
    assert manager.has_room_for(1, "10.0.0.1")
    board = _Socket()
    await manager.connect(board, 1, announces_boards=True)
    await manager.set_board(board, 1, True)
    assert await manager.is_at_board(1)
    assert not manager.has_room_for(1, "10.0.0.1")      # all sockets are still bounded against a flood


async def test_all_sockets_are_capped_per_player_and_per_address(manager, heard, monkeypatch):
    monkeypatch.setattr(settings, "WS_MAX_SOCKETS_PER_USER", 2)
    monkeypatch.setattr(settings, "WS_MAX_SOCKETS_PER_IP", 3)
    for _ in range(2):
        assert manager.has_room_for(1, "10.0.0.1")
        await manager.connect(_Socket(), 1)
    assert not manager.has_room_for(1, "10.0.0.1")
    await manager.connect(_Socket(), 2)
    assert not manager.has_room_for(3, "10.0.0.1")
    assert manager.has_room_for(3, "10.0.0.2")


async def test_one_heartbeat_write_per_player_however_many_tabs(manager, heard, monkeypatch):
    tabs = [_Socket() for _ in range(5)]
    for tab in tabs:
        await manager.connect(tab, 7, announces_boards=True)
    await manager.set_board(tabs[0], 7, True)
    writes: list[str] = []
    original = manager.redis.zadd

    async def counted(name, mapping, **kwargs):
        writes.append(name)
        return await original(name, mapping, **kwargs)

    monkeypatch.setattr(manager.redis, "zadd", counted)
    await manager._heartbeat_once()
    assert sorted(writes) == sorted([cm._presence_key(7), cm._board_key(7)])


async def test_the_board_action_through_the_socket(client, monkeypatch):
    """The client's real path: boards=1 in the address, then the "board" action marks this connection as a board."""
    from src.api.deps import get_current_user_ws
    from src.main import app
    from src.models.user import User
    from src.services.connection_manager import manager

    async def player():
        return User(id=901, username="u901", bullet_rating=1500, blitz_rating=1500, rapid_rating=1500,
                    classical_rating=1500)

    monkeypatch.setitem(app.dependency_overrides, get_current_user_ws, player)
    with client.websocket_connect("/api/v1/ws/matchmaking?ticket=unused&boards=1") as ws:
        assert ws.receive_json()["event"] == "connected"
        ws.send_json({"action": "board", "on": True, "v": 1})
        ws.send_json({"action": "board", "on": "yes", "v": 1})       # a malformed one is refused, not obeyed
        refused = ws.receive_json()
        while refused.get("event") != "error":
            refused = ws.receive_json()
        assert refused["code"] == "invalid_message"
        assert await manager.is_at_board(901)


async def test_a_board_closed_with_the_last_tab_is_left_even_if_a_plain_tab_opens_within_the_grace(manager, heard,
                                                                                                    monkeypatch):
    """External review 27.12 (task 39.205): the last socket's close judged the leave with "any new socket is back", so a
    player who closed the board tab and opened their profile within BOARD_GRACE_S was never shown as gone - no
    opponent_disconnected, no claim window, the lobby challenge stayed. For a client that announces its boards only a
    board is back."""
    monkeypatch.setattr(cm, "BOARD_GRACE_S", 0.2)
    board = _Socket()
    await manager.connect(board, 7, announces_boards=True)
    await manager.set_board(board, 7, True)
    heard.clear()

    leaving = asyncio.create_task(manager.disconnect(7, board))     # the only tab, a board, is closed
    await asyncio.sleep(0.05)
    await manager.connect(_Socket(), 7, announces_boards=True)      # the profile opens within the grace
    await leaving

    assert heard == LEFT


async def test_an_old_client_closing_its_last_socket_is_still_back_on_any_new_socket(manager, heard, monkeypatch):
    """The old rule stays for a client that never says "board": its new socket within the grace is back."""
    monkeypatch.setattr(cm, "BOARD_GRACE_S", 0.2)
    old = _Socket()
    await manager.connect(old, 7)
    heard.clear()

    leaving = asyncio.create_task(manager.disconnect(7, old))
    await asyncio.sleep(0.05)
    await manager.connect(_Socket(), 7)                               # a reload of the old client
    await leaving

    assert "left" not in heard
