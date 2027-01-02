# --- FILE: tests/test_ws_rate_limit.py ---
"""
WebSocket message rate limiting: chat and offers cannot be used for spam,
a stream of garbage closes the connection, and a move rejected by the limit returns the position to the client.
"""

import asyncio
import json

import pytest
from fastapi import WebSocketDisconnect

from src.api import websockets as ws_module
from src.api.websockets import matchmaking_endpoint
from src.models.user import User
from src.services.game_state import state_manager
from tests.state_setup import set_state_fields

_CLOSE = object()


class _NoDbSession:
    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False

    def in_transaction(self):
        return False

    async def get(self, *args, **kwargs):
        return None

    async def scalar(self, *args, **kwargs):
        return None  # no row: no block between the players (task 39.9)


class QueueSocket:
    def __init__(self):
        self.incoming: asyncio.Queue = asyncio.Queue()
        self.sent: list[dict] = []
        self.closed_with: int | None = None

    async def accept(self):
        pass

    async def send_text(self, text: str):
        self.sent.append(json.loads(text))

    async def receive_text(self):
        item = await self.incoming.get()
        if item is _CLOSE:
            raise WebSocketDisconnect(code=1000)
        return item if isinstance(item, str) else json.dumps(item)

    async def close(self, code: int = 1000):
        self.closed_with = code

    def events(self, event: str) -> list[dict]:
        return [m for m in self.sent if m.get("event") == event]


async def _run(user: User, messages: list, *, close: bool = True) -> QueueSocket:
    """Runs messages through the endpoint and waits until it has processed them."""
    socket = QueueSocket()
    for message in messages:
        socket.incoming.put_nowait(message)
    if close:
        socket.incoming.put_nowait(_CLOSE)
    await asyncio.wait_for(matchmaking_endpoint(socket, user, _NoDbSession), timeout=5)
    return socket


def _user(user_id: int) -> User:
    return User(
        id=user_id, username=f"u{user_id}", bullet_rating=1500, blitz_rating=1500, rapid_rating=1500, classical_rating=1500
    )


@pytest.fixture
async def game():
    await state_manager.initialize_game(game_id=81, white_id=901, black_id=902, base_time_ms=60000, increment_ms=0)
    return 81


async def test_chat_flood_is_cut_off(game):
    chat = {"action": "chat_message", "game_id": game, "text": "spam"}
    socket = await _run(_user(901), [chat] * 7)

    assert len(socket.events("chat_message")) == ws_module.WS_RATE_LIMITS["chat"][0]
    errors = socket.events("error")
    assert [e["code"] for e in errors] == ["rate_limited", "rate_limited"]
    assert errors[0]["action"] == "chat_message"


async def test_limit_is_shared_between_tabs_of_one_user(game):
    # Tabs whose sockets are in the same API process share the count (rate_limit.consume_in_process, task 40.7); tabs in
    # different processes each have the limit (owner decision of 02.01.2027).
    chat = {"action": "chat_message", "game_id": game, "text": "hello"}
    first_tab = await _run(_user(901), [chat] * 5)
    second_tab = await _run(_user(901), [chat])

    assert len(first_tab.events("chat_message")) == 5
    assert second_tab.events("error")[0]["code"] == "rate_limited"


async def test_message_limits_leave_no_counter_in_redis(game):
    # Task 40.7: the limit is counted in the process; the moves and chat of a socket write no ratelimit key to Redis.
    from src.db import redis as redis_module

    chat = {"action": "chat_message", "game_id": game, "text": "hi"}
    socket = await _run(_user(901), [chat] * 7 + [{"action": "make_move", "game_id": game, "move": "e2e4",
                                                    "state_version": 0}])
    assert [e["code"] for e in socket.events("error")].count("rate_limited") == 2
    client = redis_module.redis_client
    assert not [key for key in (*client.kv, *client.store) if str(key).startswith("ratelimit:ws")]


async def test_rate_limited_move_returns_current_position(game, monkeypatch):
    monkeypatch.setitem(ws_module.WS_RATE_LIMITS, "moves", (1, 10))
    move = {"action": "make_move", "game_id": game, "move": "e2e4", "state_version": 0}
    socket = await _run(_user(901), [move, {**move, "move": "d2d4", "command_id": "second"}])

    assert len(socket.events("move_made")) == 1
    error = socket.events("error")[0]
    assert error["code"] == "rate_limited"
    # The client already drew d2d4 - the server returns the position after e2e4 so the board syncs.
    assert "e4" in error["pgn"] and "d4" not in error["pgn"]
    assert error["state_version"] == 1


async def test_oversized_message_is_rejected():
    huge = json.dumps({"action": "chat_message", "game_id": 1, "text": "x" * ws_module.WS_MAX_MESSAGE_CHARS})
    socket = await _run(_user(903), [huge])
    assert socket.events("error")[0]["code"] == "message_too_large"


async def test_garbage_does_not_break_the_connection():
    socket = await _run(_user(904), ["not json", "[1, 2]", {"action": "leave_queue"}])
    assert socket.events("queue_left")  # the connection is alive, the next action was executed
    assert socket.closed_with is None


async def test_flooding_connection_is_closed(monkeypatch):
    monkeypatch.setattr(ws_module, "WS_MAX_STRIKES", 5)
    socket = await _run(_user(905), ["garbage"] * 5, close=False)  # the endpoint finishes on its own
    assert socket.closed_with == ws_module.WS_CLOSE_FLOOD


async def test_draw_can_be_offered_once_per_move(game):
    await set_state_fields(game, {"state_version": "2"})   # both have moved: an offer is taken (46.6)
    offer = {"action": "offer_draw", "game_id": game}
    socket = await _run(_user(901), [offer, offer])
    assert socket.events("error")[0]["code"] == "draw_offer_too_soon"

    # The opponent declined, the position did not change - cannot repeat.
    await set_state_fields(game, {"draw_offer": ""})
    socket = await _run(_user(901), [offer])
    assert socket.events("error")[0]["code"] == "draw_offer_too_soon"

    # After a move - possible again.
    await set_state_fields(game, {"state_version": "3"})
    socket = await _run(_user(901), [offer])
    assert not socket.events("error")
    state = await state_manager.get_game_state(game)
    assert state["draw_offer"] == "901"


async def test_chat_preset_is_relayed_as_a_code(game):
    """A quick phrase goes as a code: everyone sees it in their own language."""
    socket = await _run(_user(901), [{"action": "chat_message", "game_id": game, "preset": "good_luck"}])
    (message,) = socket.events("chat_message")
    assert message["preset"] == "good_luck" and message["text"] == ""


@pytest.mark.parametrize("preset", ["unknown", "", 5, None])
async def test_unknown_chat_preset_is_ignored(game, preset):
    """Unknown code - not a message; None without text - also an empty message."""
    socket = await _run(_user(901), [{"action": "chat_message", "game_id": game, "preset": preset}])
    assert socket.events("chat_message") == []



async def test_ws_error_is_a_code_with_params_and_english_message(game):
    """An action refusal is a code from the registry: the client builds the text in the player's language."""
    socket = await _run(_user(950), [{"action": "chat_message", "game_id": game, "text": "hello"}])
    (error,) = socket.events("error")
    assert error == {
        "event": "error", "code": "chat_forbidden", "params": {},
        "message": "Only the players of the game can write in its chat", "game_id": game,
    }


async def test_rejected_move_has_no_code_but_returns_the_position(game):
    """A move refusal has no code (the client shows no text), but carries the position to sync the board."""
    socket = await _run(_user(902), [{"action": "make_move", "game_id": game, "move": "e7e5", "state_version": 0}])
    (error,) = socket.events("error")
    assert "code" not in error
    assert error["reason"] == "not_your_turn"
    assert error["state_version"] == 0 and error["fen"]


async def test_every_refusal_of_a_move_echoes_its_command_id(game, monkeypatch):
    """
    Task 39.67: the client keeps a move until it is answered and resends it on a new socket; a refusal tells which move
    it answers by the command id - from reject_move, a refusal before the handler (_reject) and a handler failure
    (ctx.error). A raw id that is not a short string is not echoed.
    """
    refused = await _run(_user(902), [{"action": "make_move", "game_id": game, "move": "e7e5", "state_version": 0,
                                       "command_id": "c-refused"}])
    assert refused.events("error")[0]["command_id"] == "c-refused"
    malformed = await _run(_user(901), [{"action": "make_move", "game_id": game, "move": "zz", "state_version": 0,
                                         "command_id": "c-malformed"}])
    assert malformed.events("error")[0]["command_id"] == "c-malformed"
    long_id = await _run(_user(901), [{"action": "make_move", "game_id": game, "move": "zz", "state_version": 0,
                                       "command_id": "x" * 500}])
    assert "command_id" not in long_id.events("error")[0]

    async def broken(*args, **kwargs):
        raise RuntimeError("redis is gone")

    monkeypatch.setattr(state_manager, "process_atomic_move", broken)
    failed = await _run(_user(901), [{"action": "make_move", "game_id": game, "move": "e2e4", "state_version": 0,
                                      "command_id": "c-failed"}])
    (error,) = failed.events("error")
    assert error["code"] == "internal_error" and error["command_id"] == "c-failed" and error["game_id"] == game
    chat = await _run(_user(950), [{"action": "chat_message", "game_id": game, "text": "hi", "command_id": "c"}])
    assert "command_id" not in chat.events("error")[0]


async def test_probe_answers_never_use_up_the_resignation_bucket(game):
    """Task 39.19: many tabs answering the lag probe used to share "other" with resign and accept_draw."""
    probe_limit = ws_module.WS_RATE_LIMITS["probe"][0]
    assert probe_limit >= 2 * ws_module.settings.WS_MAX_SOCKETS_PER_USER  # two pings per window on every socket
    pongs = [{"action": "pong", "n": f"nonce{i}"} for i in range(ws_module.WS_RATE_LIMITS["other"][0] + 1)]
    assert len(pongs) <= probe_limit
    flooded = await _run(_user(901), pongs)
    assert "rate_limited" not in [e.get("code") for e in flooded.events("error")]
    resign = await _run(_user(901), [{"action": "resign", "game_id": game}])
    assert "rate_limited" not in [e.get("code") for e in resign.events("error")]


def test_telemetry_keys_unknown_to_the_model_are_dropped():
    """Task 39.19: a key a newer release writes into the Redis telemetry must not break the moves INSERT after a rollback."""
    from src.services.game_state import GameStateManager

    rows = GameStateManager.move_rows(5, [{"move_number": 1, "notation": "e2e4", "future_key": 1}])
    assert rows[0]["game_id"] == 5 and rows[0]["notation"] == "e2e4" and "future_key" not in rows[0]


async def test_a_malformed_move_echoes_the_position_only_to_a_player(game):
    """Task 43.13 (P2-04): a malformed move naming another game's id gets the refusal, never that game's moves."""
    outsider = await _run(_user(950), [{"action": "make_move", "game_id": game, "move": "zz", "state_version": 0}])
    (refused,) = outsider.events("error")
    assert refused["code"] == "invalid_message" and "pgn" not in refused and "fen" not in refused
    player = await _run(_user(901), [{"action": "make_move", "game_id": game, "move": "zz", "state_version": 0}])
    (back,) = player.events("error")
    assert back["code"] == "invalid_message" and back["fen"]


# --- Task 51.3: every refusal about a game names it --------------------------------------------------------------
# An error goes to every tab of the player (send_personal_message): a tab playing another game, a bot or watching
# someone else's game tells "mine" from "not mine" only by game_id. The guard drives each refusal path of the endpoint -
# a handler's ctx.error, a refused move (reject_move) and a refusal before the handler (_reject) - and requires the id.

FINISHED_GAME_ID = 82


@pytest.fixture
async def finished_game():
    await state_manager.initialize_game(game_id=FINISHED_GAME_ID, white_id=901, black_id=902, base_time_ms=60000,
                                        increment_ms=0)
    await set_state_fields(FINISHED_GAME_ID, {"status": "completed"})
    return FINISHED_GAME_ID


@pytest.mark.parametrize(("user_id", "message", "expected"), [
    # A handler's refusal (ActionContext.error).
    (950, {"action": "chat_message", "text": "hi"}, "chat_forbidden"),
    (950, {"action": "chat_history"}, "chat_forbidden"),
    (901, {"action": "offer_draw"}, "draw_offer_before_moves"),
    (901, {"action": "accept_draw"}, "no_draw_offer"),
    (901, {"action": "claim_abandoned", "claim": "win"}, "claim_too_early"),
    # A refused move (ActionContext.reject_move): no code, the reason and the position.
    (902, {"action": "make_move", "move": "e7e5", "state_version": 0}, None),
    (901, {"action": "make_move", "move": "e2e4", "state_version": 5}, None),
    # A refusal before the handler (_reject): a malformed message.
    (901, {"action": "make_move", "move": "zz", "state_version": 0}, "invalid_message"),
    (901, {"action": "offer_draw", "unexpected": 1}, "invalid_message"),
])
async def test_every_refusal_about_a_live_game_names_it(game, user_id, message, expected):
    socket = await _run(_user(user_id), [{**message, "game_id": game}])
    (error,) = socket.events("error")
    assert error.get("code") == expected
    assert error["game_id"] == game


@pytest.mark.parametrize(("user_id", "message", "expected"), [
    (950, {"action": "spectate_game"}, "spectate_unavailable"),
    (901, {"action": "accept_rematch"}, "no_rematch_offer"),
    (901, {"action": "make_move", "move": "e2e4", "state_version": 0}, None),     # game_inactive
])
async def test_every_refusal_about_a_finished_game_names_it(finished_game, user_id, message, expected):
    socket = await _run(_user(user_id), [{**message, "game_id": finished_game}])
    (error,) = socket.events("error")
    assert error.get("code") == expected
    assert error["game_id"] == finished_game


async def test_a_rate_limited_action_names_its_game(game, monkeypatch):
    monkeypatch.setitem(ws_module.WS_RATE_LIMITS, "offers", (1, 10))
    offer = {"action": "offer_draw", "game_id": game}
    socket = await _run(_user(901), [offer, offer])
    refused = [e for e in socket.events("error") if e.get("code") == "rate_limited"]
    assert refused and all(e["game_id"] == game for e in refused)


async def test_a_refused_move_of_a_finished_game_carries_no_empty_version(finished_game):
    """game_inactive has no position: the refusal must not carry state_version null (the client read it as 0)."""
    socket = await _run(_user(901), [{"action": "make_move", "game_id": finished_game, "move": "e2e4"}])
    (error,) = socket.events("error")
    assert error["reason"] == "game_inactive"
    assert "state_version" not in error and "fen" not in error


async def test_an_action_without_a_game_has_no_game_id():
    """A lobby refusal concerns no game: no id is made up."""
    socket = await _run(_user(906), [{"action": "accept_invite", "code": "nope"}])
    for error in socket.events("error"):
        assert "game_id" not in error


def test_decline_rematch_shares_the_offers_limit():
    """Task 51.3: a decline sounds on the opponent's side, so it is limited like the offers it answers."""
    assert ws_module._ACTION_GROUPS["decline_rematch"] == "offers"

