# --- FILE: tests/test_ws_hardening.py ---
"""
Task 35.8: the game WebSocket refuses a foreign browser Origin before the ticket is spent, caps the open connections
of one player and of one address on a process, and drops a socket that cannot take a message in time instead of
holding up everybody else's moves.
"""

import asyncio

import pytest

from src.api.deps import ws_origin_allowed
from src.core.config import settings
from src.services.connection_manager import ConnectionManager

ALLOWED = {"https://regence.club", "http://localhost:5173"}


@pytest.mark.parametrize(("origin", "allowed"), [
    ("https://regence.club", True),
    ("https://regence.club/", True),
    ("http://localhost:5173", True),
    (None, True),  # not a browser: no cross-site risk
    ("https://evil.example", False),
    ("https://regence.club.evil.example", False),
])
def test_origin_rule(origin, allowed):
    assert ws_origin_allowed(origin, ALLOWED) is allowed


@pytest.mark.parametrize(("origin", "host", "allowed"), [
    ("http://localhost:8080", "localhost:8080", True),  # behind nginx: X-Forwarded-Host carries the port
    ("https://regence.club", "regence.club", True),
    ("https://evil.example", "regence.club", False),
    ("http://localhost:9999", "localhost:8080", False),  # another port of the same host is another site
])
def test_the_same_site_is_allowed_whatever_its_address(origin, host, allowed):
    assert ws_origin_allowed(origin, set(), host) is allowed


def test_the_site_itself_is_an_allowed_origin():
    assert settings.PUBLIC_BASE_URL.rstrip("/") in settings.ws_allowed_origins


def test_a_foreign_origin_is_refused_by_the_endpoint(client):
    from starlette.websockets import WebSocketDisconnect

    with pytest.raises(WebSocketDisconnect) as closed, client.websocket_connect(
            "/api/v1/ws/matchmaking?ticket=whatever", headers={"origin": "https://evil.example"}):
        pass
    assert closed.value.code == 1008


class _Socket:
    """A socket with a client address; send_text takes `delay` seconds."""

    def __init__(self, host: str, delay: float = 0.0):
        self.client = type("Client", (), {"host": host})()
        self.delay = delay
        self.sent: list[str] = []
        self.closed_with: int | None = None

    async def accept(self):
        return None

    async def send_text(self, text: str):
        await asyncio.sleep(self.delay)
        self.sent.append(text)

    async def close(self, code: int = 1000):
        self.closed_with = code


def _manager(monkeypatch) -> ConnectionManager:
    manager = ConnectionManager()

    async def nothing(*args, **kwargs):
        return None

    for name in ("_presence_add", "_presence_remove"):
        monkeypatch.setattr(manager, name, nothing)
    monkeypatch.setattr(manager, "_ensure_background_tasks", lambda: None)
    monkeypatch.setattr(manager.pubsub, "subscribe", nothing, raising=False)
    from src.services import game_state
    monkeypatch.setattr(game_state.state_manager, "handle_player_reconnect", nothing)
    return manager


async def test_connections_are_capped_per_player_and_per_address(monkeypatch):
    # Task 45.13: every tab holds a socket, so this cap is on all sockets (WS_MAX_SOCKETS_*); the boards have their own
    # limits (tests/test_board_sockets.py).
    monkeypatch.setattr(settings, "WS_MAX_SOCKETS_PER_USER", 2)
    monkeypatch.setattr(settings, "WS_MAX_SOCKETS_PER_IP", 3)
    manager = _manager(monkeypatch)

    for _ in range(2):
        assert manager.has_room_for(1, "10.0.0.1")
        await manager.connect(_Socket("10.0.0.1"), 1)
    assert not manager.has_room_for(1, "10.0.0.1")  # the player's third tab
    assert manager.has_room_for(2, "10.0.0.1")  # another player from the same address
    await manager.connect(_Socket("10.0.0.1"), 2)
    assert not manager.has_room_for(3, "10.0.0.1")  # the address is full
    assert manager.has_room_for(3, "10.0.0.2")


async def test_a_slow_socket_is_dropped_and_does_not_hold_up_the_others(monkeypatch):
    monkeypatch.setattr(settings, "WS_SEND_TIMEOUT_S", 0.05)
    manager = _manager(monkeypatch)
    slow, fast = _Socket("10.0.0.1", delay=1.0), _Socket("10.0.0.2")
    await manager.connect(slow, 7)
    await manager.connect(fast, 7)

    delivered = await asyncio.wait_for(manager._deliver_local(7, '{"event": "move_made"}'), timeout=0.5)

    assert delivered and fast.sent == ['{"event": "move_made"}']
    assert slow.closed_with == 1013
    assert slow not in manager._user_sockets.get(7, set())


def test_production_drops_loopback_cors_origins(monkeypatch):
    from src.core.config import settings

    monkeypatch.setattr(settings, "CORS_ORIGINS", ["http://localhost:5173", "http://127.0.0.1:3000", "https://app.example"])
    monkeypatch.setattr(settings, "ENVIRONMENT", "production")
    assert settings.allowed_origins == ["https://app.example"]
    monkeypatch.setattr(settings, "ENVIRONMENT", "development")
    assert "http://localhost:5173" in settings.allowed_origins


# Task 42.18: the same-site rule also weighs the scheme, and production never trusts a loopback site address.
@pytest.mark.parametrize(("origin", "host", "scheme", "allowed"), [
    ("http://regence.club", "regence.club", "https", False),   # a plain-text page reaching the TLS socket
    ("https://regence.club", "regence.club", "https", True),
    ("https://regence.club", "regence.club", "http", True),    # TLS ends before nginx (a CDN): the browser is on https
    ("http://localhost:8080", "localhost:8080", "http", True),  # development without TLS
    ("http://localhost:8080", "localhost:8080", None, True),    # no scheme known: the host rule alone, as before
])
def test_the_same_site_rule_refuses_a_plain_text_page_on_a_tls_socket(origin, host, scheme, allowed):
    assert ws_origin_allowed(origin, set(), host, scheme) is allowed


def test_the_endpoint_refuses_a_plain_text_page_behind_tls(client, monkeypatch):
    from starlette.websockets import WebSocketDisconnect

    monkeypatch.setattr(settings, "PUBLIC_BASE_URL", "https://regence.club")
    headers = {"origin": "http://testserver", "x-forwarded-proto": "https"}
    with pytest.raises(WebSocketDisconnect) as closed, client.websocket_connect(
            "/api/v1/ws/matchmaking?ticket=whatever", headers=headers):
        pass
    assert closed.value.code == 1008
    assert closed.value.reason == "Origin not allowed"


def test_production_never_allows_a_loopback_site_address(monkeypatch):
    monkeypatch.setattr(settings, "CORS_ORIGINS", [])
    monkeypatch.setattr(settings, "PUBLIC_BASE_URL", "http://localhost:5173")
    monkeypatch.setattr(settings, "ENVIRONMENT", "production")
    assert settings.ws_allowed_origins == set()
    monkeypatch.setattr(settings, "ENVIRONMENT", "development")
    assert settings.ws_allowed_origins == {"http://localhost:5173"}


@pytest.mark.parametrize(("environment", "url", "problem"), [
    ("production", "https://regence.club", None),
    ("production", "http://localhost:5173", "loopback"),
    ("production", "http://127.0.0.1", "loopback"),
    ("production", "http://regence.club", "not_https"),
    ("development", "http://localhost:5173", None),
])
def test_a_wrong_site_address_in_production_is_named(monkeypatch, environment, url, problem):
    monkeypatch.setattr(settings, "PUBLIC_BASE_URL", url)
    monkeypatch.setattr(settings, "ENVIRONMENT", environment)
    assert settings.public_base_url_problem == problem


async def test_a_failed_reconnect_does_not_leave_a_dead_socket_registered(monkeypatch):
    """
    Audit 39.84: manager.connect ran before the endpoint's try, so an exception inside it (handle_player_reconnect reads
    Redis unguarded) skipped `finally: manager.disconnect`. The socket stayed in the local maps: the heartbeat kept
    writing its presence and has_room_for counted it against the player's and the address's caps.
    """
    from src.api import websockets as ws_module
    from src.services import game_state

    manager = _manager(monkeypatch)

    async def redis_down(*args, **kwargs):
        raise ConnectionError("redis is down")

    monkeypatch.setattr(game_state.state_manager, "handle_player_reconnect", redis_down)
    monkeypatch.setattr(ws_module, "manager", manager)
    user = type("User", (), {"id": 7})()

    await ws_module.matchmaking_endpoint(_Socket("10.0.0.7"), current_user=user, session_factory=None)

    assert not manager._user_sockets.get(7) and not manager._connections and not manager._ip_sockets


async def test_the_opponent_gets_a_move_while_the_movers_tab_is_stuck(monkeypatch):
    """Audit 39.81: white's tabs were served first, so a stuck tab of the mover held black's move_made (black's clock ran)."""
    from src.api import websockets as ws_module

    sent: list[int] = []
    release = asyncio.Event()

    async def send_personal(message, user_id):
        if user_id == 1:
            await release.wait()
        sent.append(user_id)

    async def to_spectators(game_id, payload):
        return None

    monkeypatch.setattr(ws_module.manager, "send_personal_message", send_personal)
    monkeypatch.setattr(ws_module.manager, "broadcast_to_spectators", to_spectators)
    task = asyncio.create_task(ws_module.broadcast_to_game_participants_and_spectators(9, 1, 2, {"event": "move_made"}))
    await asyncio.sleep(0.01)
    assert sent == [2]
    release.set()
    await task
    assert sent == [2, 1]


async def test_parallel_handshakes_cannot_pass_the_caps_together(monkeypatch):
    """
    Task 39.43: the endpoint checked the caps, and connect registered the socket only after `await accept()`, so N
    parallel handshakes of one player all passed the check in that gap. Through the real endpoint: all handshakes wait in
    accept at once; only the cap's number get there, the rest are refused at once (1013), and every place held is freed.
    """
    from src.api import websockets as ws_module

    monkeypatch.setattr(settings, "WS_MAX_SOCKETS_PER_USER", 2)
    monkeypatch.setattr(settings, "WS_MAX_SOCKETS_PER_IP", 40)
    manager = _manager(monkeypatch)
    monkeypatch.setattr(ws_module, "manager", manager)
    opened = asyncio.Event()
    accepting: list[_Socket] = []

    class _SlowHandshake(_Socket):
        async def accept(self):
            accepting.append(self)
            await opened.wait()   # never set: every accepted handshake stays here

    user = type("User", (), {"id": 9})()
    sockets = [_SlowHandshake("10.0.0.9") for _ in range(6)]
    tasks = [asyncio.create_task(ws_module.matchmaking_endpoint(s, current_user=user, session_factory=None))
             for s in sockets]
    for _ in range(5):
        await asyncio.sleep(0)
    refused = [s for s in sockets if s.closed_with == ws_module.WS_CLOSE_FLOOD]
    assert len(accepting) == 2 and len(refused) == 4
    for task in tasks:
        task.cancel()
    await asyncio.gather(*tasks, return_exceptions=True)
    assert not manager._reserved and not manager._user_sockets.get(9) and not manager._ip_sockets


async def test_a_registered_socket_is_counted_once_and_the_address_cap_holds_in_parallel(monkeypatch):
    """
    Task 39.43, the hand-over: connect turns the reservation into the registration, so a connected socket is counted
    once (a reservation kept as well would halve the caps). And the per-address cap holds against parallel handshakes
    of different players.
    """
    from src.api import websockets as ws_module

    monkeypatch.setattr(settings, "WS_MAX_SOCKETS_PER_USER", 3)
    monkeypatch.setattr(settings, "WS_MAX_SOCKETS_PER_IP", 2)
    manager = _manager(monkeypatch)
    one = _Socket("10.0.0.5")
    assert manager.reserve(one, 5, "10.0.0.5")
    await manager.connect(one, 5)
    assert not manager._reserved
    assert manager.has_room_for(5, "10.0.0.6")          # 1 of the player's 3, counted once
    assert manager.has_room_for(6, "10.0.0.5")          # 1 of the address's 2

    monkeypatch.setattr(ws_module, "manager", manager)
    opened = asyncio.Event()

    class _SlowHandshake(_Socket):
        async def accept(self):
            await opened.wait()

    sockets = [_SlowHandshake("10.0.0.5") for _ in range(3)]
    tasks = [asyncio.create_task(ws_module.matchmaking_endpoint(s, current_user=type("User", (), {"id": 10 + n})(),
                                                                session_factory=None))
             for n, s in enumerate(sockets)]
    for _ in range(5):
        await asyncio.sleep(0)
    assert sum(s.closed_with == ws_module.WS_CLOSE_FLOOD for s in sockets) == 2   # only one more fits the address
    for task in tasks:
        task.cancel()
    await asyncio.gather(*tasks, return_exceptions=True)
    assert not manager._reserved
