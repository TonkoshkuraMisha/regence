# --- FILE: tests/test_connection_manager.py ---
"""
WebSocket connection manager (src/services/connection_manager.py): presence in Redis, delivery between workers,
session revocation, spectators and Redis failure branches. Sockets and Redis are stubs, clock and sleep are patched.
"""

import asyncio
import json

import pytest

from src.services import connection_manager as cm
from src.services.connection_manager import (
    SESSION_REVOKED_EVENT,
    WS_CLOSE_SESSION_REVOKED,
    ConnectionManager,
    _is_session_revoked,
)


class FakeSocket:
    """WebSocket stub: remembers what was sent and the close codes, can "break"."""

    def __init__(self, fail_send=False, fail_close=False):
        self.sent: list[str] = []
        self.closed_with: int | None = None
        self.accepted = False
        self.fail_send = fail_send
        self.fail_close = fail_close

    async def accept(self):
        self.accepted = True

    async def send_text(self, text):
        if self.fail_send:
            raise RuntimeError("closed")
        self.sent.append(text)

    async def close(self, code=1000):
        if self.fail_close:
            raise RuntimeError("already closed")
        self.closed_with = code


class FakePubSub:
    """Redis subscription: a queue of ready messages and failure flags."""

    def __init__(self):
        self.subscribed = True
        self.messages: list[dict] = []
        self.fail_unsubscribe = False
        self.fail_subscribe = False
        self.subscribe_calls = 0

    async def subscribe(self, *args):
        self.subscribe_calls += 1
        if self.fail_subscribe:
            raise RuntimeError("redis down")

    async def unsubscribe(self, *args):
        if self.fail_unsubscribe:
            raise RuntimeError("redis down")

    async def get_message(self, **kwargs):
        if self.messages:
            return self.messages.pop(0)
        raise asyncio.CancelledError


@pytest.fixture
def mgr(override_redis):
    """A fresh manager on mock Redis, without background tasks."""
    from src.db.redis import redis_client  # already patched by an autouse fixture
    m = ConnectionManager()
    m.redis = redis_client
    m.pubsub = FakePubSub()
    m._ensure_background_tasks = lambda: None  # type: ignore[method-assign]
    return m


@pytest.fixture(autouse=True)
def no_game_side_effects(monkeypatch):
    """Disconnect/connect touches games and the queue; only the manager is checked here."""
    from src.services.game_state import state_manager
    from src.services.matchmaker import matchmaker

    calls: dict[str, list] = {"reconnect": [], "disconnect": [], "leave": []}

    async def reconnect(uid, _mgr):
        calls["reconnect"].append(uid)

    async def disconnect(uid, _mgr):
        calls["disconnect"].append(uid)

    async def leave(uid):
        calls["leave"].append(uid)

    monkeypatch.setattr(state_manager, "handle_player_reconnect", reconnect)
    monkeypatch.setattr(state_manager, "handle_player_disconnect", disconnect)
    monkeypatch.setattr(matchmaker, "leave_queue", leave)
    return calls


def test_is_session_revoked_filters_garbage():
    assert _is_session_revoked(json.dumps({"event": SESSION_REVOKED_EVENT}))
    assert not _is_session_revoked("plain")
    assert not _is_session_revoked(f"{SESSION_REVOKED_EVENT} not json")
    assert not _is_session_revoked(f'["{SESSION_REVOKED_EVENT}"]')  # a list: AttributeError


@pytest.mark.asyncio
async def test_ensure_background_tasks_creates_and_survives_no_loop(override_redis):
    m = ConnectionManager()
    m.pubsub = FakePubSub()
    m._ensure_background_tasks()
    assert m._listener_task is not None and m._heartbeat_task is not None
    for task in (m._listener_task, m._heartbeat_task):
        task.cancel()

    def boom(coro):
        coro.close()
        raise RuntimeError("no loop")

    m2 = ConnectionManager()
    m2.pubsub = FakePubSub()
    import unittest.mock as mock
    with mock.patch.object(asyncio, "create_task", boom):
        m2._ensure_background_tasks()  # RuntimeError is swallowed
    assert m2._listener_task is None


@pytest.mark.asyncio
async def test_heartbeat_refreshes_presence_and_survives_errors(mgr, monkeypatch):
    ws = FakeSocket()
    mgr._connections[ws] = (7, "c1")
    sleeps = {"n": 0}

    async def fake_sleep(_):
        sleeps["n"] += 1
        if sleeps["n"] > 2:
            raise asyncio.CancelledError

    monkeypatch.setattr(cm.asyncio, "sleep", fake_sleep)
    monkeypatch.setattr(cm, "_now_ms", lambda: 1000)
    await_failures = {"n": 0}
    real_zadd = mgr.redis.zadd

    async def flaky_zadd(*args, **kwargs):
        await_failures["n"] += 1
        if await_failures["n"] == 1:
            raise RuntimeError("redis down")  # the first heartbeat fails, the loop lives
        return await real_zadd(*args, **kwargs)

    mgr.redis.zadd = flaky_zadd
    with pytest.raises(asyncio.CancelledError):
        await mgr._heartbeat_loop()
    assert mgr.redis.zsets["presence:user:7"] == {"c1": 1000}


@pytest.mark.asyncio
async def test_listener_delivers_remote_messages_and_skips_own(mgr, monkeypatch):
    ws = FakeSocket()
    mgr._user_sockets[5] = {ws}
    other = json.dumps({"origin": "other-worker", "data": json.dumps({"x": 1})})
    own = json.dumps({"origin": mgr.worker_id, "data": json.dumps({"x": 2})})
    mgr.pubsub.messages = [
        {"type": "subscribe", "channel": "user:5", "data": 1},
        {"type": "message", "channel": "weird:5", "data": other},
        {"type": "message", "channel": "user:5", "data": own},
        {"type": "message", "channel": "user:5", "data": other},
        {"type": "message", "channel": "user:bad", "data": other},  # int() fails -> log and sleep
    ]
    sleeps = {"n": 0}

    async def fake_sleep(_):
        sleeps["n"] += 1

    monkeypatch.setattr(cm.asyncio, "sleep", fake_sleep)
    with pytest.raises(asyncio.CancelledError):
        await mgr._listen_pubsub()
    await mgr.settle_remote_deliveries()   # remote messages go through each player's delivery chain (audit 39.81)
    assert ws.sent == [json.dumps({"x": 1})]
    assert sleeps["n"] == 1


@pytest.mark.asyncio
async def test_listener_waits_while_unsubscribed(mgr, monkeypatch):
    mgr.pubsub.subscribed = False

    async def fake_sleep(_):
        raise asyncio.CancelledError

    monkeypatch.setattr(cm.asyncio, "sleep", fake_sleep)
    with pytest.raises(asyncio.CancelledError):
        await mgr._listen_pubsub()


@pytest.mark.asyncio
async def test_remote_session_revoked_closes_local_sockets(mgr):
    ws, dead = FakeSocket(), FakeSocket(fail_close=True)
    mgr._user_sockets[3] = {ws, dead}
    await mgr._on_remote_message(3, json.dumps({"event": SESSION_REVOKED_EVENT}))
    assert ws.closed_with == WS_CLOSE_SESSION_REVOKED
    assert ws.sent  # message delivered before closing


def test_unwrap_envelope_variants(mgr):
    assert mgr._unwrap_envelope("not json {") == "not json {"
    assert mgr._unwrap_envelope('{"a": 1}') == '{"a": 1}'  # not an envelope
    assert mgr._unwrap_envelope(json.dumps({"origin": mgr.worker_id, "data": "x"})) is None
    assert mgr._unwrap_envelope(json.dumps({"origin": "zz", "data": "x"})) == "x"


@pytest.mark.asyncio
async def test_presence_errors_are_logged_not_raised(mgr):
    async def boom(*a, **k):
        raise RuntimeError("redis down")

    mgr.redis.zadd = boom
    mgr.redis.zrem = boom
    mgr.redis.zremrangebyscore = boom
    await mgr._presence_add(1, "c")
    await mgr._presence_remove(1, "c")
    assert await mgr.is_user_online(1) is False


@pytest.mark.asyncio
async def test_is_user_online_uses_redis_presence_and_prunes_stale(mgr, monkeypatch):
    monkeypatch.setattr(cm, "_now_ms", lambda: 1_000_000)
    await mgr.redis.zadd("presence:user:9", {"fresh": 999_000, "stale": 1})
    assert await mgr.is_user_online(9) is True
    assert "stale" not in mgr.redis.zsets["presence:user:9"]
    await mgr.redis.zrem("presence:user:9", "fresh")
    assert await mgr.is_user_online(9) is False


@pytest.mark.asyncio
async def test_connect_registers_and_handles_subscribe_failure(mgr, no_game_side_effects):
    mgr.pubsub.fail_subscribe = True
    ws = FakeSocket()
    await mgr.connect(ws, 11)
    assert ws.accepted and mgr.active_connections[11] is ws
    assert no_game_side_effects["reconnect"] == [11]
    assert "presence:user:11" in mgr.redis.zsets


@pytest.mark.asyncio
async def test_disconnect_one_of_two_tabs_keeps_user_online(mgr, no_game_side_effects):
    a, b = FakeSocket(), FakeSocket()
    await mgr.connect(a, 4)
    await mgr.connect(b, 4)
    await mgr.disconnect(4, a)
    assert mgr.active_connections[4] is b
    assert no_game_side_effects["disconnect"] == []


@pytest.mark.asyncio
async def test_disconnect_last_tab_runs_full_cleanup(mgr, no_game_side_effects):
    ws = FakeSocket()
    await mgr.connect(ws, 4)
    await mgr.add_spectator(10, 4)
    await mgr.disconnect(4)  # websocket=None: close all local ones
    assert 4 not in mgr.active_connections
    assert no_game_side_effects["leave"] == [4]
    assert no_game_side_effects["disconnect"] == [4]
    assert await mgr.get_spectator_ids(10) == set()


@pytest.mark.asyncio
async def test_disconnect_unsubscribe_failure_is_logged_not_raised(mgr, no_game_side_effects, caplog):
    ws = FakeSocket()
    await mgr.connect(ws, 6)
    mgr.pubsub.fail_unsubscribe = True
    await mgr.disconnect(6, ws)
    assert no_game_side_effects["disconnect"] == [6]
    assert "Unsubscribe of user:6 failed" in caplog.text


@pytest.mark.asyncio
async def test_disconnect_resubscribes_when_user_reconnected_during_unsubscribe(mgr, no_game_side_effects):
    ws, new = FakeSocket(), FakeSocket()
    await mgr.connect(ws, 8)
    calls_before = mgr.pubsub.subscribe_calls

    async def unsubscribe_and_reconnect(*a):
        mgr._user_sockets.setdefault(8, set()).add(new)

    mgr.pubsub.unsubscribe = unsubscribe_and_reconnect
    await mgr.disconnect(8, ws)
    assert mgr.pubsub.subscribe_calls == calls_before + 1
    assert no_game_side_effects["disconnect"] == []

    # same, but re-subscribing fails: only a log
    mgr._user_sockets[8] = {ws}
    mgr._connections[ws] = (8, "x")
    mgr.pubsub.fail_subscribe = True
    await mgr.disconnect(8, ws)
    assert no_game_side_effects["disconnect"] == []


@pytest.mark.asyncio
async def test_disconnect_returns_early_if_online_on_other_worker(mgr, no_game_side_effects):
    ws = FakeSocket()
    await mgr.connect(ws, 12)
    await mgr.redis.zadd("presence:user:12", {"other-worker-conn": cm._now_ms()})
    await mgr.disconnect(12, ws)
    assert no_game_side_effects["leave"] == []
    assert no_game_side_effects["disconnect"] == []


@pytest.mark.asyncio
async def test_disconnect_online_after_queue_leave_and_after_game_disconnect(mgr, monkeypatch, no_game_side_effects):
    from src.services.game_state import state_manager
    from src.services.matchmaker import matchmaker

    # 1) the user appeared on another worker while leaving the queue
    ws = FakeSocket()
    await mgr.connect(ws, 13)

    async def leave_then_appear(uid):
        await mgr.redis.zadd(f"presence:user:{uid}", {"remote": cm._now_ms()})

    monkeypatch.setattr(matchmaker, "leave_queue", leave_then_appear)
    await mgr.disconnect(13, ws)
    assert no_game_side_effects["disconnect"] == []

    # 2) appeared while the game disconnect was being handled: the disconnect is rolled back
    ws2 = FakeSocket()
    await mgr.connect(ws2, 14)
    no_game_side_effects["reconnect"].clear()

    async def leave_noop(uid):
        pass

    async def disconnect_then_appear(uid, _m):
        await mgr.redis.zadd(f"presence:user:{uid}", {"remote": cm._now_ms()})

    monkeypatch.setattr(matchmaker, "leave_queue", leave_noop)
    monkeypatch.setattr(state_manager, "handle_player_disconnect", disconnect_then_appear)
    await mgr.disconnect(14, ws2)
    assert no_game_side_effects["reconnect"] == [14]


@pytest.mark.asyncio
async def test_deliver_local_drops_dead_sockets(mgr):
    good, dead = FakeSocket(), FakeSocket(fail_send=True)
    mgr._user_sockets[2] = {good, dead}
    mgr.active_connections[2] = dead
    assert await mgr._deliver_local(2, "hi") is True
    assert good.sent == ["hi"]
    assert dead not in mgr._user_sockets[2]
    assert 2 not in mgr.active_connections or mgr.active_connections[2] is not dead
    assert await mgr._deliver_local(99, "hi") is False


@pytest.mark.asyncio
async def test_a_socket_dropped_on_a_send_timeout_leaves_every_map(mgr, monkeypatch, no_game_side_effects):
    """
    Task 51.6: a socket dropped on a send timeout left only the player's sockets; it stayed a board, a connection and an
    address entry until the handler noticed the close, so is_at_board() said True and the heartbeat renewed the dead
    socket's presence. It leaves every map at once now, and its disconnect still counts the board as left.
    """
    from types import SimpleNamespace

    class Stuck(FakeSocket):
        async def send_text(self, text):
            await asyncio.sleep(60)

    monkeypatch.setattr(cm.settings, "WS_SEND_TIMEOUT_S", 0.05)
    monkeypatch.setattr(cm, "BOARD_GRACE_S", 0)
    board, plain = Stuck(), FakeSocket()
    for ws in (board, plain):
        ws.client = SimpleNamespace(host="10.0.0.5")
        await mgr.connect(ws, 5, announces_boards=True)
    await mgr.set_board(board, 5, True)
    dead_conn = mgr._connections[board][1]
    assert await mgr.is_at_board(5) is True

    assert await mgr._deliver_local(5, "hi") is True          # the plain tab got it; the board tab did not

    assert board not in mgr._connections and board not in mgr._socket_ip
    assert mgr._ip_sockets["10.0.0.5"] == {plain} and mgr._user_sockets[5] == {plain}
    assert mgr.active_connections[5] is plain
    assert await mgr.is_at_board(5) is False
    await mgr._heartbeat_once()
    assert await mgr.redis.zscore("presence:user:5", dead_conn) is None    # the heartbeat no longer renews it
    assert await mgr.redis.zcard("presence:board:5") == 0

    await mgr.disconnect(5, board)                                  # the connection handler notices the close later
    assert no_game_side_effects["disconnect"] == [5]                # the last board went: the game hears it once
    assert mgr._lost_boards == {}


@pytest.mark.asyncio
async def test_a_disconnect_inside_the_dead_sockets_redis_cleanup_still_sees_the_lost_board(mgr, monkeypatch,
                                                                                           no_game_side_effects):
    """
    Review of #865: the dead-socket path took the socket off the boards, then awaited Redis before remembering the lost
    board. The handler's disconnect running in that window saw no board - the "left the board" judgment (task 45.13) was
    lost with other tabs open - and the mark stayed for ever. The local part now runs before any await.
    """
    from types import SimpleNamespace

    class Stuck(FakeSocket):
        async def send_text(self, text):
            await asyncio.sleep(60)

    monkeypatch.setattr(cm.settings, "WS_SEND_TIMEOUT_S", 0.05)
    monkeypatch.setattr(cm, "BOARD_GRACE_S", 0)
    board, plain = Stuck(), FakeSocket()
    for ws in (board, plain):
        ws.client = SimpleNamespace(host="10.0.0.6")
        await mgr.connect(ws, 8, announces_boards=True)
    await mgr.set_board(board, 8, True)

    in_redis, release = asyncio.Event(), asyncio.Event()
    real_zrem = mgr.redis.zrem
    held: list[str] = []

    async def zrem(key, *members):
        if key == "presence:board:8" and not held:   # the dead-socket path's first Redis call waits here
            held.append(key)
            in_redis.set()
            await release.wait()
        return await real_zrem(key, *members)

    monkeypatch.setattr(mgr.redis, "zrem", zrem)
    delivery = asyncio.create_task(mgr._deliver_local(8, "hi"))
    await asyncio.wait_for(in_redis.wait(), timeout=2)

    await mgr.disconnect(8, board)                                  # the handler gets there inside that window
    assert no_game_side_effects["disconnect"] == [8]                # the last board went: judged, once
    assert mgr._lost_boards == {}

    release.set()
    assert await delivery is True
    assert mgr._lost_boards == {}                                    # the late path does not bring the entry back
    assert no_game_side_effects["disconnect"] == [8]
    assert await mgr.is_at_board(8) is False and mgr._user_sockets[8] == {plain}


@pytest.mark.asyncio
async def test_closing_every_socket_takes_the_lost_boards_too(mgr, monkeypatch):
    class Stuck(FakeSocket):
        async def send_text(self, text):
            await asyncio.sleep(60)

    monkeypatch.setattr(cm.settings, "WS_SEND_TIMEOUT_S", 0.05)
    monkeypatch.setattr(cm, "BOARD_GRACE_S", 0)
    board, plain = Stuck(), FakeSocket()
    for ws in (board, plain):
        await mgr.connect(ws, 9, announces_boards=True)
    await mgr.set_board(board, 9, True)
    await mgr._deliver_local(9, "hi")
    assert board in mgr._lost_boards
    await mgr.disconnect(9)                                          # websocket=None: all of the player's sockets
    assert mgr._lost_boards == {}


@pytest.mark.asyncio
async def test_a_last_socket_dropped_on_a_send_failure_leaves_no_empty_entries(mgr):
    dead = FakeSocket(fail_send=True)
    await mgr.connect(dead, 6)
    assert await mgr._deliver_local(6, "hi") is False
    assert 6 not in mgr._user_sockets and 6 not in mgr.active_connections and dead not in mgr._connections
    assert await mgr.is_user_online(6) is False


@pytest.mark.asyncio
async def test_revoke_sessions_notifies_and_closes(mgr):
    ws = FakeSocket()
    mgr._user_sockets[15] = {ws}
    await mgr.revoke_sessions(15)
    assert json.loads(ws.sent[0]) == {"event": SESSION_REVOKED_EVENT}
    assert ws.closed_with == WS_CLOSE_SESSION_REVOKED


@pytest.mark.asyncio
async def test_send_personal_message_survives_publish_failure(mgr):
    ws = FakeSocket()
    mgr._user_sockets[16] = {ws}

    async def boom(*a):
        raise RuntimeError("redis down")

    mgr.redis.publish = boom
    await mgr.send_personal_message({"k": 1}, 16)
    assert ws.sent == [json.dumps({"k": 1})]


@pytest.mark.asyncio
async def test_spectators_lifecycle(mgr):
    a, b = FakeSocket(), FakeSocket()
    mgr._user_sockets[1] = {a}
    mgr._user_sockets[2] = {b}
    await mgr.add_spectator(50, 1)
    await mgr.add_spectator(50, 2)
    assert await mgr.get_spectator_ids(50) == {1, 2}
    await mgr.broadcast_to_spectators(50, {"m": 1})
    await mgr.settle_spectators()                   # the fan-out runs in the background (task 39.40)
    assert a.sent and b.sent

    # one game can be watched at a time
    await mgr.add_spectator(51, 1)
    assert await mgr.get_spectator_ids(50) == {2}

    # detaching from someone else's game does not erase the back reference
    await mgr.remove_spectator(50, 1)
    assert await mgr.redis.get("user:1:spectating") == "51"
    await mgr.remove_spectator(51, 1)
    assert await mgr.redis.get("user:1:spectating") is None


# --- Task 39.40: spectators never hold a move; their fan-out is bounded and ordered ------------------------------------

class SlowSocket(FakeSocket):
    """A spectator's socket that takes its time over every send, counting how many sends run at once."""

    running = 0
    peak = 0

    def __init__(self, delay: float):
        super().__init__()
        self.delay = delay

    async def send_text(self, text):
        SlowSocket.running += 1
        SlowSocket.peak = max(SlowSocket.peak, SlowSocket.running)
        try:
            await asyncio.sleep(self.delay)
            self.sent.append(text)
        finally:
            SlowSocket.running -= 1


@pytest.mark.asyncio
async def test_a_slow_spectator_does_not_hold_the_caller(mgr):
    # The mover's message loop and the timeout leader await this call: one by one, each spectator could hold it for
    # WS_SEND_TIMEOUT_S (2 s) - a popular game delayed the next move and every other game's flag.
    loop = asyncio.get_running_loop()
    for uid in range(100, 110):
        mgr._user_sockets[uid] = {SlowSocket(0.3)}
        await mgr.add_spectator(60, uid)
    started = loop.time()
    await mgr.broadcast_to_spectators(60, {"event": "move_made"})
    assert loop.time() - started < 0.05                    # returned at once
    await mgr.settle_spectators()
    assert all(next(iter(mgr._user_sockets[uid])).sent for uid in range(100, 110))


@pytest.mark.asyncio
async def test_a_games_events_reach_its_spectators_in_order(mgr):
    # The first event is slow to send and the later ones fast: without the per-game chain they would overtake it.
    class Varying(FakeSocket):
        async def send_text(self, text):
            await asyncio.sleep(0.2 if json.loads(text)["n"] == 0 else 0)
            self.sent.append(text)

    spectator = Varying()
    mgr._user_sockets[120] = {spectator}
    await mgr.add_spectator(61, 120)
    for n in range(5):
        await mgr.broadcast_to_spectators(61, {"n": n})
    await mgr.settle_spectators()
    assert [json.loads(text)["n"] for text in spectator.sent] == [0, 1, 2, 3, 4]


@pytest.mark.asyncio
async def test_a_refused_spectator_keeps_watching_the_game_before(mgr, monkeypatch):
    # Review of 39.40: the old game was left before the cap was checked - a refusal cost the player both games.
    monkeypatch.setattr(cm, "MAX_SPECTATORS_PER_GAME", 1)
    assert await mgr.add_spectator(64, 1)
    assert await mgr.add_spectator(65, 2)
    assert await mgr.add_spectator(65, 1) is False
    assert await mgr.get_spectator_ids(64) == {1} and await mgr.redis.get("user:1:spectating") == "64"


@pytest.mark.asyncio
async def test_spectators_are_sent_to_a_bounded_number_at_a_time(mgr):
    SlowSocket.running = SlowSocket.peak = 0
    for uid in range(200, 300):
        mgr._user_sockets[uid] = {SlowSocket(0.01)}
        await mgr.add_spectator(62, uid)
    await mgr.broadcast_to_spectators(62, {"event": "move_made"})
    await mgr.settle_spectators()
    assert 1 < SlowSocket.peak <= cm.SPECTATOR_SEND_CONCURRENCY


@pytest.mark.asyncio
async def test_a_game_takes_no_more_spectators_than_the_cap(mgr, monkeypatch):
    monkeypatch.setattr(cm, "MAX_SPECTATORS_PER_GAME", 2)
    assert await mgr.add_spectator(63, 1) and await mgr.add_spectator(63, 2)
    assert await mgr.add_spectator(63, 3) is False
    assert await mgr.get_spectator_ids(63) == {1, 2}
    assert await mgr.redis.get("user:3:spectating") is None
    await mgr.remove_spectator(63, 1)
    assert await mgr.add_spectator(63, 3)                  # a place freed - the next one is let in


@pytest.mark.asyncio
async def test_a_failing_subscription_is_logged_but_not_flooded(mgr, monkeypatch, caplog):
    calls = {"n": 0}

    async def failing(**kwargs):
        calls["n"] += 1
        if calls["n"] > 2 * cm.PUBSUB_WARN_EVERY + 1:
            raise asyncio.CancelledError
        raise ConnectionError("redis down")

    async def no_sleep(_):
        return None

    mgr.pubsub.get_message = failing
    monkeypatch.setattr(cm.asyncio, "sleep", no_sleep)
    with caplog.at_level("WARNING"), pytest.raises(asyncio.CancelledError):
        await mgr._listen_pubsub()
    warnings = [r for r in caplog.records if "PubSub listener failing" in r.getMessage()]
    assert len(warnings) == 3                               # the 1st, 21st and 41st of 41 failures


@pytest.mark.asyncio
async def test_closing_a_socket_that_never_answers_is_bounded(mgr, monkeypatch):
    class Hanging(FakeSocket):
        async def close(self, code=1000):
            await asyncio.sleep(60)

    monkeypatch.setattr(cm.settings, "WS_SEND_TIMEOUT_S", 0.05)
    mgr._user_sockets[7] = {Hanging()}
    await asyncio.wait_for(mgr._close_local_sockets(7), timeout=1)


@pytest.mark.asyncio
async def test_a_heartbeat_does_not_bring_back_the_mark_of_a_socket_that_closed_under_it(mgr, monkeypatch,
                                                                                        no_game_side_effects):
    """
    Audit 39.80: the heartbeat wrote from a snapshot of the connections, with an await between players. A socket closed
    in that window had its marks removed by disconnect, then written back by the heartbeat - the player looked online and
    at the board, so a later "left the board" check never ran handle_player_disconnect. The heartbeat now takes back
    whatever it wrote for a connection that is no longer local.
    """
    monkeypatch.setattr(cm, "BOARD_GRACE_S", 0)
    ws = FakeSocket()
    await mgr.connect(ws, 5, announces_boards=True)
    await mgr.set_board(ws, 5, True)
    conn = mgr._connections[ws][1]
    real_zadd = mgr.redis.zadd
    closed = False

    async def zadd_after_a_close(key, mapping):
        nonlocal closed
        if not closed:
            closed = True
            await mgr.disconnect(5, ws)            # the close lands between the snapshot and the write
        return await real_zadd(key, mapping)

    monkeypatch.setattr(mgr.redis, "zadd", zadd_after_a_close)
    await mgr._heartbeat_once()

    assert await mgr.redis.zscore("presence:user:5", conn) is None
    assert await mgr.redis.zscore("presence:board:5", conn) is None
    assert await mgr.is_user_online(5) is False and await mgr.is_at_board(5) is False


@pytest.mark.asyncio
async def test_a_heartbeat_keeps_live_marks_and_takes_back_only_a_board_that_went_off(mgr, monkeypatch):
    """The review of #1000: the take-back touches only what changed - a live tab keeps both marks; a tab whose board
    went off during the pass keeps its presence and loses only the board mark."""
    live, turning_off = FakeSocket(), FakeSocket()
    for ws in (live, turning_off):
        await mgr.connect(ws, 6, announces_boards=True)
        await mgr.set_board(ws, 6, True)
    live_conn, off_conn = mgr._connections[live][1], mgr._connections[turning_off][1]
    real_zadd = mgr.redis.zadd
    done = False

    async def zadd_after_a_board_off(key, mapping):
        nonlocal done
        if not done:
            done = True
            await mgr.set_board(turning_off, 6, False)
        return await real_zadd(key, mapping)

    monkeypatch.setattr(mgr.redis, "zadd", zadd_after_a_board_off)
    await mgr._heartbeat_once()

    assert await mgr.redis.zscore("presence:user:6", live_conn) is not None
    assert await mgr.redis.zscore("presence:board:6", live_conn) is not None
    assert await mgr.redis.zscore("presence:user:6", off_conn) is not None
    assert await mgr.redis.zscore("presence:board:6", off_conn) is None



class _StuckSocket(FakeSocket):
    """A tab that stopped reading: a send never completes."""

    async def send_text(self, text):
        await asyncio.Event().wait()


async def test_a_players_stuck_tabs_cost_one_timeout_not_one_each(mgr, monkeypatch):
    """Audit 39.81: the player's tabs were sent to one after another, each stuck tab adding WS_SEND_TIMEOUT_S."""
    monkeypatch.setattr(cm.settings, "WS_SEND_TIMEOUT_S", 0.2)
    healthy = FakeSocket()
    mgr._user_sockets[1] = {_StuckSocket(), _StuckSocket(), _StuckSocket(), healthy}
    loop = asyncio.get_running_loop()
    started = loop.time()
    assert await mgr._deliver_local(1, "m")
    assert loop.time() - started < 0.5          # one timeout of 0.2 s, not three
    assert healthy.sent == ["m"]


async def test_one_players_stuck_tab_does_not_hold_another_players_remote_messages(mgr, monkeypatch):
    """
    Audit 39.81: the pub/sub listener awaited each delivery, so a stuck tab of one player held every message from other
    workers on this process - another player's move_made among them. Each player now has an ordered chain of their own.
    """
    monkeypatch.setattr(cm.settings, "WS_SEND_TIMEOUT_S", 5)
    other = FakeSocket()
    mgr._user_sockets[1] = {_StuckSocket()}
    mgr._user_sockets[2] = {other}
    mgr._queue_remote(1, "for-the-stuck-one")
    for n in range(3):
        mgr._queue_remote(2, f"move-{n}")
    await asyncio.sleep(0.05)
    assert other.sent == ["move-0", "move-1", "move-2"]       # at once and in order
    assert mgr._remote_backlog == {1: 1}
    mgr._remote_tails[1].cancel()
    await mgr.settle_remote_deliveries()


async def test_a_player_too_far_behind_is_closed_to_resync(mgr, monkeypatch):
    """Past REMOTE_BACKLOG_MAX undelivered messages the player's tabs are closed with 1013 (reconnect, snapshot)."""
    monkeypatch.setattr(cm, "REMOTE_BACKLOG_MAX", 2)
    monkeypatch.setattr(cm.settings, "WS_SEND_TIMEOUT_S", 5)
    stuck = _StuckSocket()
    mgr._user_sockets[1] = {stuck}
    for n in range(3):
        mgr._queue_remote(1, f"m{n}")
    await asyncio.sleep(0.05)
    assert stuck.closed_with == 1013
    for task in list(mgr._remote_tails.values()):
        task.cancel()
    await mgr.settle_remote_deliveries()


async def test_a_personal_message_is_published_before_the_local_tabs_are_served(mgr, monkeypatch):
    """Audit 39.81: the copy for the user's tabs on other workers waited for a stuck local tab."""
    order: list[str] = []

    class Recording(FakeSocket):
        async def send_text(self, text):
            order.append("local")

    async def publish(channel, data):
        order.append("publish")

    monkeypatch.setattr(mgr.redis, "publish", publish)
    mgr._user_sockets[1] = {Recording()}
    await mgr.send_personal_message({"event": "x"}, 1)
    assert order == ["publish", "local"]


async def test_a_board_dropped_by_two_overlapping_sends_is_still_left_once(mgr, monkeypatch):
    """
    Review of #1016: a board socket failing two overlapping sends of one player (now likelier: deliveries overlap) was
    forgotten twice; the second call took its _lost_boards entry without putting it back, so the handler's disconnect
    never judged the board as left - the opponent was never told. The entry now survives a repeated drop.
    """
    ws = FakeSocket()
    mgr._user_sockets[1] = {ws}
    mgr._board_sockets[1] = {ws}
    mgr._connections[ws] = (1, "c1")
    gate = asyncio.Event()

    async def slow_remove(uid, conn_id):
        await gate.wait()

    monkeypatch.setattr(mgr, "_board_mark_remove", slow_remove)
    first = asyncio.create_task(mgr._drop_dead_socket(1, ws))
    await asyncio.sleep(0)                      # the first drop waits on Redis with the board recorded as lost
    second = asyncio.create_task(mgr._drop_dead_socket(1, ws))
    await asyncio.sleep(0)
    gate.set()
    await asyncio.gather(first, second)
    assert mgr._lost_boards.get(ws) == (1, "c1")  # still there for the handler's disconnect


async def test_a_player_behind_is_closed_once_not_on_every_later_message(mgr, monkeypatch):
    """Review of #1016: every message past the cap spawned another close of the same tabs."""
    monkeypatch.setattr(cm, "REMOTE_BACKLOG_MAX", 2)
    monkeypatch.setattr(cm.settings, "WS_SEND_TIMEOUT_S", 5)
    closes: list[int] = []

    class CountingStuck(_StuckSocket):
        async def close(self, code=1000):
            closes.append(code)

    mgr._user_sockets[1] = {CountingStuck()}
    for n in range(6):
        mgr._queue_remote(1, f"m{n}")
    await asyncio.sleep(0.05)
    assert closes == [1013]
    for task in list(mgr._remote_tails.values()):
        task.cancel()
    await mgr.settle_remote_deliveries()


async def test_a_broadcast_reaches_everyone_else_while_one_player_is_stuck(mgr, monkeypatch):
    """Review of #1016: the message for everybody went player by player, each stuck one adding a timeout."""
    monkeypatch.setattr(cm.settings, "WS_SEND_TIMEOUT_S", 5)
    others = [FakeSocket() for _ in range(3)]
    mgr._user_sockets[1] = {_StuckSocket()}
    for uid, ws in enumerate(others, start=2):
        mgr._user_sockets[uid] = {ws}
    task = asyncio.create_task(mgr._deliver_to_everyone_local("drain"))
    await asyncio.sleep(0.05)
    assert [ws.sent for ws in others] == [["drain"]] * 3
    task.cancel()


async def test_after_a_resync_a_new_tab_gets_fresh_messages_not_the_stale_backlog(mgr, monkeypatch):
    """
    External review 27.12 (task 39.205): past REMOTE_BACKLOG_MAX the player's tabs were closed, but the old chain kept
    running and every new message was dropped until it drained - a tab that reconnected at once (and loaded a fresh
    snapshot) then received the stale messages and lost the fresh ones. A resync now drops the stale chain: the new tab
    gets what comes after it, in order, and none of what came before.
    """
    monkeypatch.setattr(cm, "REMOTE_BACKLOG_MAX", 2)
    monkeypatch.setattr(cm.settings, "WS_SEND_TIMEOUT_S", 5)
    stuck = _StuckSocket()
    mgr._user_sockets[1] = {stuck}
    for n in range(3):
        mgr._queue_remote(1, f"stale-{n}")                 # the third overflows: the tabs are closed
    await asyncio.sleep(0.05)
    assert stuck.closed_with == 1013

    fresh = FakeSocket()
    mgr._user_sockets[1] = {fresh}                         # the tab reconnected and took a snapshot
    for n in range(2):
        mgr._queue_remote(1, f"fresh-{n}")
    await asyncio.sleep(0.05)
    assert fresh.sent == ["fresh-0", "fresh-1"]
    for task in list(mgr._remote_tails.values()):
        task.cancel()
    await mgr.settle_remote_deliveries()


async def test_a_spectator_set_never_exists_without_its_lifetime(monkeypatch):
    """Redis key audit 27.12 (39.216): add_spectator wrote the set with a plain SADD and its EXPIRE came later, so a
    Redis drop in between left the set forever. The member and the lifetime now go in one MULTI."""
    import fakeredis

    from src.services import connection_manager as cm

    fake = fakeredis.aioredis.FakeRedis(decode_responses=True)
    manager_ = cm.ConnectionManager()
    monkeypatch.setattr(manager_, "redis", fake)

    async def redis_gone(*args, **kwargs):
        raise ConnectionError("redis gone")

    monkeypatch.setattr(fake, "scard", redis_gone)               # the drop right after the member is written
    with pytest.raises(ConnectionError):
        await manager_.add_spectator(77, 5)
    assert 0 < await fake.ttl(cm._spectators_key(77)) <= cm.SPECTATING_TTL_S
    await fake.aclose()
