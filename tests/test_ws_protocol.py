"""
The game WebSocket protocol v2 (task 35.9): schemas per action, the protocol version, the half-move number, UCI only,
the acknowledgement of a resent move. Pure rules (src/api/ws_protocol.py, game_engine.fen_ply) and the real path
through the endpoint (src/api/websockets.py).
"""

import chess
import pytest

from src.api.websockets import ACTION_HANDLERS
from src.api.ws_protocol import ACTION_SCHEMAS, PROTOCOL_VERSION, ProtocolError, parse_action
from src.services.game_engine import fen_ply
from src.services.game_state import state_manager
from tests.test_ws_rate_limit import _run, _user

WHITE, BLACK = 941, 942


def _move(**fields) -> dict:
    return {"action": "make_move", "v": PROTOCOL_VERSION, "game_id": 95, "move": "e2e4", "command_id": "c1",
            "state_version": 0, "ply": 0, **fields}


# --- Pure rules ----------------------------------------------------------------------------------


def test_every_handled_action_has_a_schema_and_back():
    assert set(ACTION_SCHEMAS) == set(ACTION_HANDLERS)


def test_unknown_action_is_refused_with_its_name():
    with pytest.raises(ProtocolError) as refused:
        parse_action({"action": "teleport_king"})
    assert (refused.value.code, refused.value.params) == ("unknown_action", {"action": "teleport_king"})


@pytest.mark.parametrize(("fields", "bad_field"), [
    ({"move": "Nf3"}, "move"),                 # SAN is not accepted any more
    ({"move": "e2e4e5"}, "move"),
    ({"game_id": "95"}, "game_id"),            # strict types: no strings for numbers
    ({"game_id": True}, "game_id"),
    ({"time_taken_ms": "abc"}, "time_taken_ms"),
    ({"time_taken_ms": -5}, "time_taken_ms"),
    ({"state_version": -1}, "state_version"),
    ({"command_id": "x" * 65}, "command_id"),
    ({"spy": 1}, "spy"),                       # unknown fields are refused
    ({"ply": None}, "ply"),                    # version 2 requires the half-move number
    ({"command_id": None}, "command_id"),      # ... and the command id
])
def test_malformed_move_is_refused_with_the_field(fields, bad_field):
    with pytest.raises(ProtocolError) as refused:
        parse_action(_move(**fields))
    assert refused.value.code == "invalid_message"
    assert refused.value.params == {"action": "make_move", "field": bad_field}


def test_protocol_one_client_is_still_served_without_ply():
    legacy = {key: value for key, value in _move().items() if key not in ("v", "ply", "command_id")}
    parsed = parse_action(legacy)
    assert parsed.version == 1
    assert "ply" not in parsed.fields and parsed.fields["move"] == "e2e4"


def test_defaults_come_from_the_schema():
    parsed = parse_action({"action": "create_invite", "v": 2})
    assert parsed.fields["base_time_ms"] == 180_000 and parsed.fields["increment_ms"] == 2_000
    assert parsed.fields["rated"] is True and parsed.fields["variant"] == "standard"


@pytest.mark.parametrize("move", ["e2e4", "e7e8q", "e1h1"])
def test_uci_moves_and_fischer_castling_pass(move):
    assert parse_action(_move(move=move)).fields["move"] == move


@pytest.mark.parametrize(("fen", "ply"), [
    (chess.STARTING_FEN, 0),
    ("rnbqkbnr/pppppppp/8/8/4P3/8/PPPP1PPP/RNBQKBNR b KQkq - 0 1", 1),
    ("rnbqkbnr/pppp1ppp/8/4p3/4P3/8/PPPP1PPP/RNBQKBNR w KQkq - 0 2", 2),
    ("8/8/8/8/8/8/8/K6k b - - 0 40", 79),      # a game from a set position counts from its own move number
    ("garbage", 0),
])
def test_fen_ply(fen, ply):
    assert fen_ply(fen) == ply


# --- The real path through the endpoint ------------------------------------------------------------


@pytest.fixture
async def game():
    await state_manager.initialize_game(game_id=95, white_id=WHITE, black_id=BLACK, base_time_ms=60_000, increment_ms=0)
    return 95


async def test_connected_event_tells_the_protocol_version():
    socket = await _run(_user(WHITE), [])
    assert socket.events("connected")[0]["protocol_version"] == PROTOCOL_VERSION


async def test_v2_move_is_played(game):
    socket = await _run(_user(WHITE), [_move()])
    assert socket.events("move_made")[0]["move"] == "e2e4"


async def test_move_from_a_stale_half_move_is_refused_with_the_position(game):
    socket = await _run(_user(WHITE), [_move(ply=4)])
    assert not socket.events("move_made")
    refusal = socket.events("error")[0]
    assert refusal["reason"] == "ply_mismatch" and refusal["fen"] == chess.STARTING_FEN


async def test_san_move_gets_invalid_message_with_the_position(game):
    socket = await _run(_user(WHITE), [_move(move="e4")])
    refusal = socket.events("error")[0]
    assert refusal["code"] == "invalid_message" and refusal["params"] == {"action": "make_move", "field": "move"}
    assert refusal["fen"] == chess.STARTING_FEN       # the client puts the board back
    assert not socket.events("move_made")


async def test_unknown_action_gets_an_error_not_silence():
    socket = await _run(_user(WHITE), [{"action": "teleport_king", "v": 2}])
    assert socket.events("error")[0]["code"] == "unknown_action"


async def test_resent_move_is_applied_once_and_acknowledged(game):
    socket = await _run(_user(WHITE), [_move(), _move()])
    assert len(socket.events("move_made")) == 1
    ack = socket.events("move_ack")[0]
    assert (ack["command_id"], ack["state_version"]) == ("c1", 1)
    assert ack["fen"] == chess.Board("rnbqkbnr/pppppppp/8/8/4P3/8/PPPP1PPP/RNBQKBNR b KQkq - 0 1").fen()


async def test_protocol_one_move_still_plays(game):
    socket = await _run(_user(WHITE), [{"action": "make_move", "game_id": 95, "move": "e2e4", "state_version": 0}])
    assert socket.events("move_made")
