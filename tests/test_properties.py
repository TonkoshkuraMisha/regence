# --- FILE: tests/test_properties.py ---
"""
Task 35.12: property-based tests (Hypothesis) - invariants that must hold for every input, not just the chosen ones.

* Random legal games through the server's move path (GameEngine.process_move): every position is valid, FEN and SAN
  round-trip, the game is restored the same way from its PGN and from its UCI history, a finished game always has a
  (result, termination) pair the database accepts.
* The clock's lag refund never exceeds the move quota, the game quota or the lag itself.
* Elo: equal K gives equal and opposite changes, a change never exceeds K, a rating never drops below the floor.
* Fuzzing: arbitrary text as a FEN, a PGN or a move never crashes the rules code - it is refused; an arbitrary
  WebSocket message is either a valid action of the protocol (35.9) or a ProtocolError with a registered code.

The example counts are fixed and derandomized (a seed per test), so a CI run never depends on luck or machine speed.
"""

import chess
from hypothesis import given, settings
from hypothesis import strategies as st

from src.api.ws_protocol import ACTION_SCHEMAS, ProtocolError, parse_action
from src.core.errors import ERROR_MESSAGES
from src.models.game_outcome import validate
from src.services.game_engine import STARTING_FEN, GameEngine, legal_move, normalize_pgn_text, restore_board
from src.services.game_state import LAG_PER_GAME_MS, LAG_PER_MOVE_MS, lag_credit_ms
from src.services.rating import FideEloSystem

PROPERTY = settings(max_examples=60, deadline=None, derandomize=True)
FUZZ = settings(max_examples=300, deadline=None, derandomize=True)
MAX_PLIES = 120
RATING_FLOOR = 100


@PROPERTY
@given(st.lists(st.integers(min_value=0, max_value=10_000), max_size=MAX_PLIES))
def test_random_games_keep_every_invariant(choices):
    board = chess.Board()
    fen, pgn, history = STARTING_FEN, "", ""
    for choice in choices:
        moves = list(board.legal_moves)
        if not moves:
            break
        move = moves[choice % len(moves)]
        san = board.san(move)
        assert board.parse_san(san) == move                        # SAN round-trip
        ok, data = GameEngine.process_move(fen, move.uci(), pgn, moves_uci=history)
        assert ok and data["uci"] == move.uci() and data["san"] == san
        board.push(move)
        assert board.is_valid()
        assert data["new_fen"] == board.fen()
        assert chess.Board(data["new_fen"]).fen() == data["new_fen"]   # FEN round-trip
        fen, pgn, history = data["new_fen"], data["new_pgn"], data["new_moves_uci"]
        if data["is_game_over"]:
            assert validate(data["result"], data["termination"])      # a pair the database CHECK accepts
            break
    # The game is the same whether restored from its PGN or from its UCI history.
    from_pgn = restore_board(fen, pgn)
    from_uci = restore_board(fen, "", moves_uci=history)
    assert from_pgn.fen() == from_uci.fen() == board.fen()
    assert [m.uci() for m in from_pgn.move_stack] == [m.uci() for m in board.move_stack]


@PROPERTY
@given(elapsed=st.integers(0, 600_000), client=st.one_of(st.none(), st.integers(-1_000, 600_000)),
       used=st.integers(0, 5_000))
def test_lag_refund_stays_within_every_quota(elapsed, client, used):
    credit = lag_credit_ms({"white_lag_ms": str(used)}, "white", elapsed, client)
    assert 0 <= credit <= LAG_PER_MOVE_MS
    assert credit <= max(0, LAG_PER_GAME_MS - used)
    assert credit <= (0 if client is None else max(0, elapsed - max(0, client)))


@PROPERTY
@given(white=st.integers(RATING_FLOOR, 2_399), black=st.integers(RATING_FLOOR, 2_399),
       result=st.sampled_from(["1-0", "0-1", "1/2-1/2"]))
def test_elo_is_symmetric_and_bounded(white, black, result):
    new_white, white_delta, new_black, black_delta = FideEloSystem.calculate_new_ratings(white, black, result)
    k = FideEloSystem.get_k_factor(white)
    assert k == FideEloSystem.get_k_factor(black)
    # The delta is the change actually applied (review 2, C-07): the ledger's rating_after always equals the rating.
    assert new_white == white + white_delta and new_black == black + black_delta
    assert abs(white_delta) <= k and abs(black_delta) <= k
    assert new_white >= RATING_FLOOR and new_black >= RATING_FLOOR
    # Symmetric unless the loser stops at the floor - then they lose less than the winner gains.
    if new_white > RATING_FLOOR and new_black > RATING_FLOOR:
        assert white_delta == -black_delta
    else:
        assert white_delta + black_delta >= 0


# --- Fuzzing -------------------------------------------------------------------------------------

FEN_ALPHABET = st.text(alphabet="pnbrqkPNBRQK12345678/ wbKQkqABCDEFGHabcdefgh-0123456789", max_size=90)


@FUZZ
@given(st.one_of(st.text(max_size=120), FEN_ALPHABET), st.text(max_size=12))
def test_any_text_as_fen_or_move_is_refused_not_crashed(fen, move):
    ok, data = GameEngine.process_move(fen, move)
    assert (ok, data) == (False, None) or (ok and isinstance(data, dict))


@FUZZ
@given(st.text(max_size=12))
def test_any_text_as_a_move_is_a_legal_move_or_none(text):
    move = legal_move(chess.Board(), text)
    assert move is None or move in chess.Board().legal_moves


@FUZZ
@given(st.text(max_size=400))
def test_any_text_as_pgn_is_normalized_or_refused(text):
    try:
        assert isinstance(normalize_pgn_text(text), str)
    except ValueError:
        pass
    board = restore_board(STARTING_FEN, text)   # an unreadable history falls back to the position
    assert board.is_valid()


JSON_VALUES = st.recursive(
    st.none() | st.booleans() | st.integers() | st.floats(allow_nan=False) | st.text(max_size=20),
    lambda inner: st.lists(inner, max_size=3) | st.dictionaries(st.text(max_size=8), inner, max_size=3),
    max_leaves=8,
)
FIELD_NAMES = st.sampled_from(["game_id", "move", "command_id", "state_version", "ply", "time_taken_ms", "v", "text",
                               "preset", "code", "target_user_id", "base_time_ms", "rated", "spy"])


@FUZZ
@given(st.one_of(st.sampled_from(sorted(ACTION_SCHEMAS)), st.text(max_size=12), JSON_VALUES),
       st.dictionaries(FIELD_NAMES | st.text(max_size=8), JSON_VALUES, max_size=6))
def test_any_websocket_message_is_parsed_or_refused_with_a_code(action, fields):
    outcome: object
    try:
        outcome = parse_action({**fields, "action": action})
    except ProtocolError as refused:
        outcome = refused
    if isinstance(outcome, ProtocolError):
        assert outcome.code in ERROR_MESSAGES
    else:
        assert outcome.name in ACTION_SCHEMAS and "v" not in outcome.fields
