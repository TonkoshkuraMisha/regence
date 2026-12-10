# --- FILE: tests/test_bot_repetition.py ---
"""
Task 41.45: a winning bot does not bring a seen position back (a tester's games ended in a draw by threefold repetition
with the bot a queen and a rook up). The pure rule (src/services/bots/repetition.py) and the real path of a move request
(POST /bots/move with seen_positions).
"""

import chess

from src.services.bots import BOT_INSTANCES
from src.services.bots.base import Candidates
from src.services.bots.repetition import REPETITION_AVOID_CP, avoid_repetition, position_key, substitute_reference

# White is a queen up; Qd8+ and Qd7 both win.
FEN = "7k/8/8/8/8/8/8/3Q2K1 w - - 0 60"
CHECK, QUIET = chess.Move.from_uci("d1d8"), chess.Move.from_uci("d1d7")


def _after(move: chess.Move) -> str:
    board = chess.Board(FEN)
    board.push(move)
    return board.fen()


def test_a_winning_bot_drops_the_move_that_repeats_a_position():
    scores = {CHECK: 900.0, QUIET: 850.0}
    assert avoid_repetition(chess.Board(FEN), scores, [_after(CHECK)]) == {QUIET: 850.0}


def test_the_only_winning_move_is_kept_even_if_it_repeats():
    scores = {CHECK: 900.0, QUIET: REPETITION_AVOID_CP - 1}
    assert avoid_repetition(chess.Board(FEN), scores, [_after(CHECK)]) == scores


def test_level_or_worse_a_repetition_stays_allowed():
    scores = {CHECK: 40.0, QUIET: 20.0}
    assert avoid_repetition(chess.Board(FEN), scores, [_after(CHECK)]) == scores
    assert avoid_repetition(chess.Board(FEN), {CHECK: 900.0}, []) == {CHECK: 900.0}


def test_the_key_ignores_clocks_and_the_en_passant_square():
    assert position_key("8/8/8/8/4P3/8/8/4K2k b - e3 0 1") == position_key("8/8/8/8/4P3/8/8/4K2k b - - 7 40")
    assert position_key("8/8/8/8/8/8/8/4K2k w - - 0 1") != position_key("8/8/8/8/8/8/8/4K2k b - - 0 1")


def test_a_move_request_with_the_game_positions_avoids_the_repetition(client, monkeypatch):
    bot = BOT_INSTANCES["morphy"]
    monkeypatch.setattr(bot, "_book_move", lambda board: None)
    monkeypatch.setattr(bot, "_candidate_scores", lambda board: Candidates({CHECK: 900.0, QUIET: 600.0}, CHECK, True, None))

    plain = client.post("/api/v1/bots/move", json={"bot_id": "morphy", "fen": FEN})
    assert plain.status_code == 200 and plain.json()["uci"] == "d1d8"          # the strength reference, as before
    seen = client.post("/api/v1/bots/move", json={"bot_id": "morphy", "fen": FEN, "seen_positions": [_after(CHECK)]})
    assert seen.status_code == 200 and seen.json()["uci"] == "d1d7"


def test_the_positions_are_bounded(client):
    too_many = client.post("/api/v1/bots/move", json={"bot_id": "morphy", "fen": FEN, "seen_positions": [FEN] * 121})
    assert too_many.status_code == 422


def test_a_dropped_reference_is_replaced_by_the_closest_kept_move():
    """
    D-12 (cold review 08.12, task 45.18): when the reference move itself repeated a position and was dropped, the bot
    chose with no reference - at full strength. The kept move closest to the reference's evaluation takes its place.
    """
    strong, middle, weak = (chess.Move.from_uci(uci) for uci in ("d1h5", "d1d7", "d1d6"))
    scores = {CHECK: 900.0, strong: 1200.0, middle: 880.0, weak: 600.0}
    kept = {strong: 1200.0, middle: 880.0, weak: 600.0}            # CHECK, the reference, was dropped
    assert substitute_reference(CHECK, scores, kept) == middle
    assert substitute_reference(middle, scores, kept) == middle     # a kept reference stays
    assert substitute_reference(None, scores, kept) is None         # no engine: no reference
    assert substitute_reference(CHECK, scores, {}) is None
