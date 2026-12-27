"""
The opponent left mid-game (task 41.4, owner decision P6): after 30 s in bullet and blitz, 60 s in rapid and classical,
the remaining player may claim a win or a draw at once (WebSocket action claim_abandoned); earlier - refusal
claim_too_early; an opponent who is back keeps the game going; a win without mating material is a draw. The automatic
win after ABANDON_TIMEOUT_MS is unchanged (test_disconnect_clock.py). Time is an injected clock.
"""

import pytest

from src.models.game_outcome import Termination
from src.services import game_state
from src.services.game_state import (
    CLAIM_AFTER_FAST_MS,
    CLAIM_AFTER_SLOW_MS,
    abandon_claim,
    claim_after_ms,
    state_manager,
)
from tests.state_setup import set_state_fields
from tests.test_ws_actions import GID, _run, duo  # noqa: F401 - the shared WebSocket harness and its fixture

START = 1_000_000_000_000
LONE_KINGS_PLUS_KNIGHT = "8/8/8/4k3/8/8/3NK3/8 w - - 0 60"


class FixedClock:
    def __init__(self, now: int):
        self.now = now

    def now_ms(self) -> int:
        return self.now


def _state(base_ms: int = 180_000, increment_ms: int = 0, gone_for_ms: int | None = None, **extra) -> dict:
    state = {"white_id": 1, "black_id": 2, "base_time_ms": base_ms, "increment_ms": increment_ms,
             "board_fen": "rnbqkbnr/pppppppp/8/8/4P3/8/PPPP1PPP/RNBQKBNR b KQkq - 0 1",
             "black_disconnected": "false", "black_disconnect_started_at": 0,
             "turn": "black", "white_time_ms": 60_000, "black_time_ms": 60_000, "last_move_at": START - 1_000,
             "white_disconnected": "false", "white_disconnect_started_at": 0}
    if gone_for_ms is not None:
        state.update(black_disconnected="true", black_disconnect_started_at=START - gone_for_ms)
    state.update(extra)
    return state


# --- Pure rules ---------------------------------------------------------------------------------------------------------

def test_the_wait_follows_the_time_control():
    assert claim_after_ms(_state(60_000)) == CLAIM_AFTER_FAST_MS  # bullet
    assert claim_after_ms(_state(180_000, 2_000)) == CLAIM_AFTER_FAST_MS  # blitz
    assert claim_after_ms(_state(600_000)) == CLAIM_AFTER_SLOW_MS  # rapid
    assert claim_after_ms(_state(1_800_000, 10_000)) == CLAIM_AFTER_SLOW_MS  # classical


def test_a_claim_is_allowed_from_the_threshold_not_before():
    assert abandon_claim(_state(gone_for_ms=CLAIM_AFTER_FAST_MS - 1), "white", "win", START) is None
    assert abandon_claim(_state(gone_for_ms=CLAIM_AFTER_FAST_MS), "white", "win", START) == ("1-0", Termination.ABANDONED)
    assert abandon_claim(_state(gone_for_ms=CLAIM_AFTER_FAST_MS), "white", "draw", START) == (
        "1/2-1/2", Termination.ABANDONED_DRAW)
    assert abandon_claim(_state(600_000, gone_for_ms=45_000), "white", "win", START) is None  # rapid waits 60 s


def test_no_claim_against_a_connected_opponent_or_by_the_one_who_left():
    assert abandon_claim(_state(), "white", "win", START) is None
    assert abandon_claim(_state(gone_for_ms=CLAIM_AFTER_FAST_MS), "black", "win", START) is None


def test_a_fallen_flag_comes_before_a_claim():
    """The claimant's own flag fell (the timeout loop has not processed it yet): the clock decides, not the claim."""
    flagged = _state(gone_for_ms=CLAIM_AFTER_FAST_MS, turn="white", white_time_ms=0, black_time_ms=60_000,
                     last_move_at=START - 1_000)
    assert abandon_claim(flagged, "white", "win", START) is None
    assert abandon_claim(flagged, "white", "draw", START) is None


def test_the_gone_player_s_fallen_flag_is_a_win_not_a_claimed_draw():
    """The player who left is the mover and their flag fell: the timeout loop gives the win - no claim replaces it."""
    flagged = _state(gone_for_ms=CLAIM_AFTER_FAST_MS, turn="black", black_time_ms=0, last_move_at=START - 1_000)
    assert abandon_claim(flagged, "white", "draw", START) is None


def test_a_win_without_mating_material_is_a_draw():
    state = _state(gone_for_ms=CLAIM_AFTER_FAST_MS, board_fen=LONE_KINGS_PLUS_KNIGHT)
    assert abandon_claim(state, "white", "win", START) == ("1/2-1/2", Termination.ABANDONED_VS_INSUFFICIENT_MATERIAL)


# --- The WebSocket path -------------------------------------------------------------------------------------------------

@pytest.fixture
def clock(monkeypatch):
    fixed = FixedClock(START)
    monkeypatch.setattr(state_manager, "clock", fixed)
    return fixed


@pytest.fixture
def finished(monkeypatch):
    calls: list[tuple[str, str]] = []

    async def record(db, game_id, result, termination, **kwargs):
        calls.append((result, termination))

        async def nothing_to_follow() -> None:
            return None
        return {}, nothing_to_follow

    monkeypatch.setattr(state_manager, "finish_game_deferred", record)
    return calls


async def _black_left(seconds_ago: float) -> None:
    await set_state_fields(GID, {
        "black_disconnected": "true", "black_disconnect_started_at": START - int(seconds_ago * 1000)})


@pytest.mark.parametrize("claim, result, reason", [
    ("win", "1-0", Termination.ABANDONED), ("draw", "1/2-1/2", Termination.ABANDONED_DRAW)])
async def test_a_claim_after_the_wait_ends_the_game(duo, clock, finished, claim, result, reason):  # noqa: F811
    white, _, _ = duo
    await _black_left(30)
    socket = await _run(white, [{"action": "claim_abandoned", "game_id": GID, "claim": claim}])
    over = socket.events("game_over")
    assert over and over[0]["reason"] == reason and over[0]["result"] == result
    assert over[0]["winner_id"] == (white.id if claim == "win" else None)
    assert finished == [(result, reason)]


async def test_a_claim_before_the_wait_is_refused_and_the_game_goes_on(duo, clock, finished):  # noqa: F811
    white, _, _ = duo
    await _black_left(29.9)
    socket = await _run(white, [{"action": "claim_abandoned", "game_id": GID, "claim": "win"}])
    assert socket.codes() == ["claim_too_early"] and not socket.events("game_over") and finished == []
    assert (await state_manager.get_game_state(GID))["status"] == "in_progress"


async def test_an_opponent_back_at_the_same_moment_keeps_the_game(duo, clock, finished, monkeypatch):  # noqa: F811
    """The rule is rechecked on the fresh state inside claim_game_end: a reconnect between the read and the claim wins."""
    white, _, _ = duo
    await _black_left(31)
    real_claim = state_manager.claim_game_end

    async def reconnect_first(game_id, result, termination, **kwargs):
        await set_state_fields(GID, {"black_disconnected": "false"})
        return await real_claim(game_id, result, termination, **kwargs)

    monkeypatch.setattr(state_manager, "claim_game_end", reconnect_first)
    socket = await _run(white, [{"action": "claim_abandoned", "game_id": GID, "claim": "win"}])
    assert socket.codes() == ["claim_too_early"] and finished == []
    assert (await state_manager.get_game_state(GID))["status"] == "in_progress"


async def test_the_disconnect_event_tells_when_a_claim_opens(duo, clock):  # noqa: F811
    white, black, _ = duo

    class Notifier:
        sent: list[tuple[dict, int]] = []

        async def send_personal_message(self, message: dict, user_id: int):
            self.sent.append((message, user_id))

    notifier = Notifier()
    await state_manager.redis.set(f"user:{black.id}:current_game", str(GID))
    await state_manager.handle_player_disconnect(black.id, notifier)
    message, to = notifier.sent[0]
    assert to == white.id and message["event"] == "opponent_disconnected"
    assert message["claim_after_ms"] == CLAIM_AFTER_FAST_MS
    assert message["claim_after_ms"] < game_state.ABANDON_TIMEOUT_MS


def test_the_claim_is_a_known_action_with_a_closed_choice():
    from src.api.ws_protocol import ACTION_SCHEMAS

    schema = ACTION_SCHEMAS["claim_abandoned"]
    assert schema.model_validate({"game_id": 1, "claim": "win"}).claim == "win"
    with pytest.raises(ValueError):
        schema.model_validate({"game_id": 1, "claim": "everything"})


def test_the_reconnect_snapshot_carries_the_opponent_gone_state():
    """A page reload of the remaining player keeps the claim panel (review of #533)."""
    from src.services.game_state import ABANDON_TIMEOUT_MS, opponent_gone_fields

    state = _state(gone_for_ms=40_000, turn="white")  # white (the claimant) to move: black's clock is not running
    assert opponent_gone_fields(state, "white", START) == {
        "opponent_gone_ms": 40_000, "claim_after_ms": CLAIM_AFTER_FAST_MS, "max_wait_ms": ABANDON_TIMEOUT_MS - 40_000}
    assert opponent_gone_fields(state, "black", START) == {}  # the one who left sees nothing
    assert opponent_gone_fields(_state(), "white", START) == {}
    own_clock = _state(gone_for_ms=40_000, turn="black", black_time_ms=20_000, last_move_at=START - 5_000)
    assert opponent_gone_fields(own_clock, "white", START)["max_wait_ms"] == 15_000  # black's clock ends it first


async def test_a_reconnect_snapshot_has_the_opponent_gone_fields(duo, clock):  # noqa: F811
    white, _, _ = duo
    await _black_left(45)
    await state_manager.redis.set(f"user:{white.id}:current_game", str(GID))
    socket = await _run(white, [])
    snapshot = socket.events("match_found")[0]
    assert snapshot["opponent_gone_ms"] == 45_000 and snapshot["claim_after_ms"] == CLAIM_AFTER_FAST_MS


async def test_game_over_of_a_claim_goes_out_before_the_follow_up_work(duo, clock, monkeypatch):  # noqa: F811
    """
    Task 39.23 (the defect of 39.11 on the claim path): the anti-cheat and the next Swiss round ran before game_over
    was broadcast, so in a Swiss between humans the next round's match_found could arrive before this game's end.
    """
    from src.services.connection_manager import manager

    white, black, _ = duo
    await _black_left(30)
    order: list[str] = []
    send = manager.send_personal_message

    async def recording_send(message, user_id):
        if message.get("event") == "game_over":
            order.append(f"game_over:{user_id}")
        return await send(message, user_id)

    async def recorded(db, game_id, result, termination, final_pgn=None):
        return {"_rated": True, "_recorded": True}

    async def follow_up(game_id, rated):
        order.append("follow-up")

    monkeypatch.setattr(manager, "send_personal_message", recording_send)
    monkeypatch.setattr(state_manager, "_record_finish", recorded)
    monkeypatch.setattr(state_manager, "_after_finish", follow_up)
    await _run(white, [{"action": "claim_abandoned", "game_id": GID, "claim": "win"}])
    assert order[-1] == "follow-up"
    assert f"game_over:{black.id}" in order and order.index(f"game_over:{black.id}") < order.index("follow-up")
