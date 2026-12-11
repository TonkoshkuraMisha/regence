"""
Boards, not tabs (task 45.13, cold review 08.12, A-2, A-3, A-5). Every signed-in tab holds a socket (task 44.1), so:
- leaving the last board - the board tab closed or the page left for another one - tells the game the player left and
  takes the lobby challenge down, even while other tabs of the site stay open;
- a client that never says "board" keeps the old rule: only closing the last socket of any kind does that;
- the board limits count boards only; idle tabs never take a board's place;
- one heartbeat write per player and key, however many tabs.
"""

from src.core.config import settings
from src.services import connection_manager as cm
from src.services.connection_manager import ConnectionManager


class _Socket:
    def __init__(self, ip: str = "10.0.0.1"):
        self.client = type("Client", (), {"host": ip})()
        self.closed_with: int | None = None

    async def accept(self) -> None:
        return None

    async def send_text(self, text: str) -> None:
        return None

    async def close(self, code: int = 1000) -> None:
        self.closed_with = code


class _Events:
    """What the game, the lobby and spectating heard."""

    def __init__(self, monkeypatch, manager: ConnectionManager):
        self.log: list[tuple[str, int]] = []
        from src.services.game_state import state_manager
        from src.services.matchmaker import matchmaker

        def record(name: str):
            async def call(uid, *args, **kwargs):
                self.log.append((name, int(uid)))
            return call

        monkeypatch.setattr(state_manager, "handle_player_disconnect", record("left"))
        monkeypatch.setattr(state_manager, "handle_player_reconnect", record("back"))
        monkeypatch.setattr(matchmaker, "leave_queue", record("queue_left"))
        monkeypatch.setattr(manager, "remove_user_from_all_spectating", record("spectating_left"))

    def names(self) -> list[str]:
        return [name for name, _ in self.log]


def _manager(monkeypatch) -> ConnectionManager:
    manager = ConnectionManager()
    monkeypatch.setattr(manager, "_ensure_background_tasks", lambda: None)
    return manager


async def test_leaving_the_last_board_is_a_disconnect_while_another_tab_stays(monkeypatch):
    manager = _manager(monkeypatch)
    events = _Events(monkeypatch, manager)
    board, leaderboard = _Socket(), _Socket()
    await manager.connect(board, 7)
    await manager.connect(leaderboard, 7)
    assert await manager.set_board(board, 7, True)
    events.log.clear()

    await manager.disconnect(7, board)                  # the board tab is closed; the leaderboard tab stays

    assert await manager.is_user_online(7)              # still online for the status dot
    assert events.names() == ["spectating_left", "queue_left", "left"]


async def test_leaving_the_board_page_in_the_same_tab_and_coming_back(monkeypatch):
    manager = _manager(monkeypatch)
    events = _Events(monkeypatch, manager)
    tab = _Socket()
    await manager.connect(tab, 7)
    await manager.set_board(tab, 7, True)
    events.log.clear()

    await manager.set_board(tab, 7, False)              # the player went to another page of the site
    assert events.names() == ["spectating_left", "queue_left", "left"]
    events.log.clear()
    await manager.set_board(tab, 7, True)               # and back to the board
    assert events.names() == ["back"]


async def test_another_board_keeps_the_player_at_the_game(monkeypatch):
    manager = _manager(monkeypatch)
    events = _Events(monkeypatch, manager)
    first, second = _Socket(), _Socket()
    for tab in (first, second):
        await manager.connect(tab, 7)
        await manager.set_board(tab, 7, True)
    events.log.clear()
    await manager.disconnect(7, first)
    assert events.names() == []


async def test_a_client_that_never_says_board_keeps_the_old_rule(monkeypatch):
    manager = _manager(monkeypatch)
    events = _Events(monkeypatch, manager)
    one, two = _Socket(), _Socket()
    await manager.connect(one, 7)
    await manager.connect(two, 7)
    events.log.clear()
    await manager.disconnect(7, one)
    assert events.names() == []                         # a tab is still open
    await manager.disconnect(7, two)
    assert events.names() == ["spectating_left", "queue_left", "left"]


async def test_board_limits_count_boards_not_idle_tabs(monkeypatch):
    monkeypatch.setattr(settings, "WS_MAX_CONNECTIONS_PER_USER", 2)
    monkeypatch.setattr(settings, "WS_MAX_CONNECTIONS_PER_IP", 3)
    manager = _manager(monkeypatch)
    _Events(monkeypatch, manager)
    for _ in range(10):                                 # ten idle tabs of the site
        assert manager.has_room_for(1, "10.0.0.1")
        await manager.connect(_Socket(), 1)
    boards = [_Socket() for _ in range(3)]
    for tab in boards:
        await manager.connect(tab, 1)
    assert await manager.set_board(boards[0], 1, True)
    assert await manager.set_board(boards[1], 1, True)
    assert not await manager.set_board(boards[2], 1, True)          # the player's third board
    other = _Socket()
    await manager.connect(other, 2)
    assert await manager.set_board(other, 2, True)                  # the address's third board
    late = _Socket()
    await manager.connect(late, 3)
    assert not await manager.set_board(late, 3, True)               # the address is full of boards
    await manager.set_board(boards[0], 1, False)
    assert await manager.set_board(late, 3, True)                   # a board freed is a board available


async def test_all_sockets_are_still_capped_against_a_flood(monkeypatch):
    monkeypatch.setattr(settings, "WS_MAX_SOCKETS_PER_USER", 2)
    monkeypatch.setattr(settings, "WS_MAX_SOCKETS_PER_IP", 3)
    manager = _manager(monkeypatch)
    _Events(monkeypatch, manager)
    for _ in range(2):
        assert manager.has_room_for(1, "10.0.0.1")
        await manager.connect(_Socket(), 1)
    assert not manager.has_room_for(1, "10.0.0.1")
    await manager.connect(_Socket(), 2)
    assert not manager.has_room_for(3, "10.0.0.1")
    assert manager.has_room_for(3, "10.0.0.2")


async def test_one_heartbeat_write_per_player_however_many_tabs(monkeypatch):
    manager = _manager(monkeypatch)
    _Events(monkeypatch, manager)
    tabs = [_Socket() for _ in range(5)]
    for tab in tabs:
        await manager.connect(tab, 7)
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
    """The client's real path: the "board" action on the game socket marks this connection as a board."""
    from src.api.deps import get_current_user_ws
    from src.main import app
    from src.models.user import User
    from src.services.connection_manager import manager

    async def player():
        return User(id=901, username="u901", bullet_rating=1500, blitz_rating=1500, rapid_rating=1500,
                    classical_rating=1500)

    monkeypatch.setitem(app.dependency_overrides, get_current_user_ws, player)
    with client.websocket_connect("/api/v1/ws/matchmaking?ticket=unused") as ws:
        assert ws.receive_json()["event"] == "connected"
        ws.send_json({"action": "board", "on": True, "v": 1})
        ws.send_json({"action": "board", "on": "yes", "v": 1})       # a malformed one is refused, not obeyed
        refused = ws.receive_json()
        while refused.get("event") != "error":
            refused = ws.receive_json()
        assert refused["code"] == "invalid_message"
        assert await manager.is_at_board(901)
