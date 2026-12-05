"""
Network delay measured by the server (task 35.9a): the smoothing rule, the lag refund capped by the measured round trip,
and the whole loop - a ping's nonce waits in Redis, the pong handler measures it once and folds it into the player's live
game. Time is substituted, not waited for.
"""

from types import SimpleNamespace

import pytest

from src.api import websockets
from src.services import lag_probe
from src.services.game_state import LAG_PER_MOVE_MS, UNMEASURED_LAG_MS, lag_credit_ms, state_manager


def test_smoothing_starts_with_the_sample_and_mixes_later_ones():
    assert lag_probe.smoothed(None, 120) == 120
    assert lag_probe.smoothed(100, 200) == round(0.7 * 100 + 0.3 * 200)
    assert lag_probe.smoothed(None, 60_000) == lag_probe.MAX_RTT_MS


def test_the_refund_is_capped_by_the_measured_round_trip():
    state = {"white_lag_ms": 0}
    # The client claims 290 ms of network delay (900 - 610): without a measurement only UNMEASURED_LAG_MS (task 39.19:
    # a client that never answers "pong" got the full quota on its own word).
    assert lag_credit_ms(state, "white", 900, 610) == UNMEASURED_LAG_MS
    assert lag_credit_ms(state, "white", 900, 850) == 50          # a smaller claim stays as it is
    # The server measured 80 ms: no more than that is refunded.
    assert lag_credit_ms({**state, "white_rtt_ms": 80}, "white", 900, 610) == 80
    # A measured round trip above the claim does not add time, and the per-move quota still holds.
    assert lag_credit_ms({**state, "white_rtt_ms": 250}, "white", 900, 800) == 100
    assert lag_credit_ms({**state, "white_rtt_ms": 2000}, "white", 5000, 0) == LAG_PER_MOVE_MS
    assert lag_credit_ms({**state, "white_rtt_ms": 80}, "white", 900, None) == 0


class _Clock:
    """The game state's clock, moved by hand: the round trip must follow it (task 39.32)."""

    def __init__(self, now_ms: int):
        self.now = now_ms

    def now_ms(self) -> int:
        return self.now


async def test_a_ping_is_measured_once_and_lands_in_the_live_game(monkeypatch):
    fake = _Clock(1_000_000)
    monkeypatch.setattr(state_manager, "clock", fake)

    await state_manager.initialize_game(4242, 11, 12, 180_000, 2_000)
    monkeypatch.setattr(state_manager, "get_active_game_id", _active(4242))

    ping = await lag_probe.new_ping(11)
    assert ping["event"] == "ping" and ping["n"]
    fake.now += 140
    ctx = SimpleNamespace(user=SimpleNamespace(id=11))
    await websockets.ACTION_HANDLERS["pong"](ctx, {"n": ping["n"]})
    assert (await state_manager.get_game_state(4242))["white_rtt_ms"] == 140

    # The same nonce again, or one never sent, changes nothing.
    await websockets.ACTION_HANDLERS["pong"](ctx, {"n": ping["n"]})
    await websockets.ACTION_HANDLERS["pong"](ctx, {"n": "never-sent"})
    assert (await state_manager.get_game_state(4242))["white_rtt_ms"] == 140

    second = await lag_probe.new_ping(11)
    fake.now += 40
    await websockets.ACTION_HANDLERS["pong"](ctx, {"n": second["n"]})
    assert (await state_manager.get_game_state(4242))["white_rtt_ms"] == round(0.7 * 140 + 0.3 * 40)


async def test_a_cleared_game_is_not_recreated_as_a_stub_by_a_late_round_trip():
    """Task 39.10: the round trip of a game whose state was just cleared writes nothing - no one-field hash without TTL."""
    await state_manager.initialize_game(4343, 11, 12, 180_000, 0)
    await state_manager.redis.delete(state_manager._get_key(4343))
    assert await state_manager.record_rtt(4343, 11, 90) is None
    assert await state_manager.redis.hgetall(state_manager._get_key(4343)) == {}
    # A stranger's round trip on a live game is ignored as well.
    await state_manager.initialize_game(4344, 11, 12, 180_000, 0)
    assert await state_manager.record_rtt(4344, 99, 90) is None


def _active(game_id: int):
    async def active(user_id: int) -> int | None:
        return game_id
    return active


@pytest.mark.parametrize("payload", [{}, {"n": ""}, {"n": "x" * 100}, {"n": 5}])
def test_a_malformed_pong_is_refused_by_the_protocol(payload):
    from src.api.ws_protocol import ProtocolError, parse_action
    with pytest.raises(ProtocolError):
        parse_action({"action": "pong", "v": 2, **payload})


async def test_both_players_are_pinged_as_the_game_starts():
    """
    Task 39.19: a new game usually starts after the socket connected, so the connection's own pinger could be up to
    PING_EVERY_S away - and an unmeasured side gets only UNMEASURED_LAG_MS. match_found is followed by a ping to each.
    """
    from src.services.matchmaker import matchmaker

    sent: list[tuple[str, int]] = []

    class Manager:
        async def send_personal_message(self, message, user_id):
            sent.append((message["event"], user_id))

    created = {"game_id": 5151, "white_id": 31, "black_id": 32, "white_username": "w", "white_rating": 1500,
               "black_username": "b", "black_rating": 1500, "start_fen": None}
    await matchmaker._notify_match_found(Manager(), created, 180_000, 0)
    assert sent == [("match_found", 31), ("match_found", 32), ("ping", 31), ("ping", 32)]
