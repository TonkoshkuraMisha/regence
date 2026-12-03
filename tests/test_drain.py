# --- FILE: tests/test_drain.py ---
"""
Task 35.10: deploy without losing games. The drain refuses new live games but keeps the running ones, warns every
player (also one who connects during it) and ends by itself; liveness and readiness probes; the feature flags; the
shutdown closes sockets with "service restart".
"""

import pytest

from src.core import feature_flags
from src.core.config import settings
from src.db import redis as redis_module
from src.models.user import User
from src.services import drain
from src.services.connection_manager import WS_CLOSE_SERVICE_RESTART, manager
from src.services.matchmaker import MatchmakingError, matchmaker
from tests.test_ws_rate_limit import _run, _user

TC = (180000, 0)


async def _users(db_session, n: int) -> list[User]:
    users = [User(username=f"drain_{i}", hashed_password="pw", bullet_rating=1500, blitz_rating=1500,
                  rapid_rating=1500, classical_rating=1500) for i in range(n)]
    db_session.add_all(users)
    await db_session.commit()
    return users


@pytest.fixture
async def draining():
    await drain.start(manager, 60)
    yield
    await drain.stop(manager)


async def test_no_new_game_starts_during_a_drain_and_the_running_one_stays(db_session):
    a, b, c, d = await _users(db_session, 4)
    running = await matchmaker.start_pvp_game(a.id, b.id, *TC, db=db_session)
    await drain.start(manager, 60)
    try:
        with pytest.raises(MatchmakingError) as refused:
            await matchmaker.start_pvp_game(c.id, d.id, *TC, db=db_session)
        assert refused.value.payload["code"] == "server_draining"
        assert await drain.active_games(db_session) == 1
        assert running["game_id"]
    finally:
        await drain.stop(manager)
    started = await matchmaker.start_pvp_game(c.id, d.id, *TC, db=db_session)
    assert await drain.active_games(db_session) == 2 and started["game_id"]


async def test_lobby_challenge_over_the_socket_is_refused_with_a_code(draining):
    socket = await _run(_user(951), [{"action": "join_queue", "base_time_ms": 180000, "increment_ms": 0}])
    assert socket.events("error")[0]["code"] == "server_draining"


async def test_player_connecting_during_a_drain_is_warned(draining):
    socket = await _run(_user(952), [])
    warning = socket.events("server_draining")[0]
    assert warning["deadline_ms"] == (await drain.status())["deadline_ms"]


@pytest.mark.parametrize(("requested", "length"), [(None, 900), (60, 60), (0, 900), (-5, 1), (10**6, 900)])
def test_drain_length_never_outlives_the_setting(monkeypatch, requested, length):
    monkeypatch.setattr(settings, "DRAIN_MAX_S", 900)
    assert drain.drain_length_s(requested) == length


async def test_drain_mark_expires_by_itself(monkeypatch):
    stored: dict = {}
    real_set = redis_module.redis_client.set

    async def spy(name, value, ex=None, **kwargs):
        stored[name] = ex
        return await real_set(name, value, ex=ex, **kwargs)

    monkeypatch.setattr(redis_module.redis_client, "set", spy)
    await drain.start(manager, 60)
    await drain.stop(manager)
    assert stored == {drain.DRAIN_KEY: 60}
    assert await drain.status() is None


async def test_broadcast_reaches_every_local_socket():
    sent: list[str] = []

    class Socket:
        async def send_text(self, text: str) -> None:
            sent.append(text)

    manager._user_sockets.setdefault(953, set()).add(Socket())
    manager._user_sockets.setdefault(954, set()).add(Socket())
    try:
        await manager.broadcast_all({"event": "server_drain_ended"})
    finally:
        manager._user_sockets.pop(953, None)
        manager._user_sockets.pop(954, None)
    assert len(sent) == 2


async def test_shutdown_closes_sockets_as_a_service_restart():
    codes: list[int] = []

    class Socket:
        async def close(self, code: int) -> None:
            codes.append(code)

    socket = Socket()
    manager._connections[socket] = (955, "c")
    try:
        await manager.close_all_local()
    finally:
        manager._connections.pop(socket, None)
    assert codes == [WS_CLOSE_SERVICE_RESTART]


# --- Probes --------------------------------------------------------------------------------------


def test_liveness_needs_no_dependencies(client, monkeypatch):
    from src.db import redis as redis_module

    async def broken_ping():
        raise ConnectionError("redis is down")

    async def not_asked() -> bool:
        raise AssertionError("with Redis down the drain flag is not asked again")

    monkeypatch.setattr(redis_module.redis_client, "ping", broken_ping)
    monkeypatch.setattr(drain, "is_draining", not_asked)
    assert client.get("/health/live").status_code == 200
    ready = client.get("/health/ready")
    assert ready.status_code == 503
    assert ready.json()["checks"] == {"database": "ok", "redis": "unavailable"}
    assert ready.json()["info"]["drain"] == "unknown"


def test_readiness_reports_the_drain_without_failing(client, monkeypatch):
    async def on() -> bool:
        return True

    monkeypatch.setattr(drain, "is_draining", on)
    res = client.get("/health/ready")
    assert res.status_code == 200
    assert res.json()["info"]["drain"] == "draining"


# --- Feature flags -------------------------------------------------------------------------------


def test_feature_flag_default_and_overrides(monkeypatch):
    assert feature_flags.enabled("ws_protocol_v1_clients") is True
    monkeypatch.setattr(settings, "FEATURES_OFF", "ws_protocol_v1_clients, no_such_flag")
    assert feature_flags.enabled("ws_protocol_v1_clients") is False
    monkeypatch.setattr(settings, "FEATURES_OFF", "")
    monkeypatch.setattr(settings, "FEATURES_ON", "ws_protocol_v1_clients")
    assert feature_flags.enabled("ws_protocol_v1_clients") is True


async def test_switching_off_old_clients_refuses_messages_without_a_version(monkeypatch):
    """The flag in use (task 35.9 + 35.10): FEATURES_OFF=ws_protocol_v1_clients refuses a tab from before protocol v2."""
    monkeypatch.setattr(settings, "FEATURES_OFF", "ws_protocol_v1_clients")
    socket = await _run(_user(956), [{"action": "leave_queue"}, {"action": "leave_queue", "v": 2}])
    assert [e["params"]["field"] for e in socket.events("error")] == ["v"]
    assert len(socket.events("queue_left")) == 1
