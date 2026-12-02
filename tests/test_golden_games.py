# --- FILE: tests/test_golden_games.py ---
"""
Task 35.12: golden games - short games and positions with a known ending, played move by move through the server's
own move path (GameEngine.process_move, as game_state calls it: the FEN, PGN and UCI history carried from move to
move). Each ends with exactly the expected (result, termination), or refuses exactly the move the rules forbid.

Endings the server cannot reach in play are checked on the board directly: a fivefold repetition is always preceded by
a threefold one, which already ends the game (owner decision 7.1), so terminal_outcome's priority is tested instead.
"""

import chess
import pytest

from src.models.game_outcome import Termination, validate
from src.services.game_engine import STARTING_FEN, GameEngine, terminal_outcome


def play(fen: str, moves: list[str]) -> dict:
    """Plays the moves from fen through process_move; every move must be accepted and only the last may end the game."""
    pgn, history, data = "", "", {}
    for index, uci in enumerate(moves):
        ok, data = GameEngine.process_move(fen, uci, pgn, moves_uci=history)
        assert ok, f"move {index + 1} ({uci}) refused"
        assert data["is_game_over"] == (index == len(moves) - 1) or not data["is_game_over"], f"ended early at {uci}"
        fen, pgn, history = data["new_fen"], data["new_pgn"], data["new_moves_uci"] or ""
    return data


GOLDEN = [
    ("fools_mate", STARTING_FEN, ["f2f3", "e7e5", "g2g4", "d8h4"], "0-1", Termination.CHECKMATE),
    ("stalemate", "7k/8/6K1/8/8/8/8/5Q2 w - - 0 1", ["f1f7"], "1/2-1/2", Termination.STALEMATE),
    ("bare_kings", "8/8/8/4k3/8/8/3nK3/8 w - - 0 1", ["e2d2"], "1/2-1/2", Termination.INSUFFICIENT_MATERIAL),
    ("threefold", STARTING_FEN, ["g1f3", "g8f6", "f3g1", "f6g8"] * 2, "1/2-1/2", Termination.THREEFOLD_REPETITION),
    ("fifty_moves", "8/8/8/4k3/8/8/R7/4K3 w - - 99 60", ["a2a3"], "1/2-1/2", Termination.FIFTY_MOVE_RULE),
    # The 75-move rule outranks the 50-move rule when both hold.
    ("seventy_five_moves", "8/8/8/4k3/8/8/R7/4K3 w - - 149 90", ["a2a3"], "1/2-1/2",
     Termination.SEVENTY_FIVE_MOVE_RULE),
    ("mate_beats_fifty", "6k1/5ppp/8/8/8/8/8/R5K1 w - - 99 60", ["a1a8"], "1-0", Termination.CHECKMATE),
]


@pytest.mark.parametrize(("name", "fen", "moves", "result", "termination"), GOLDEN, ids=[g[0] for g in GOLDEN])
def test_golden_game_ends_exactly_so(name, fen, moves, result, termination):
    data = play(fen, moves)
    assert data["is_game_over"], name
    assert (data["result"], data["termination"]) == (result, termination)
    assert validate(result, termination) == termination  # the pair the database CHECK accepts (35.3)


def test_en_passant_that_exposes_the_king_is_refused():
    fen = "8/2p5/8/KP5r/8/8/8/7k b - - 0 1"
    after = play(fen, ["c7c5"])
    ok, _ = GameEngine.process_move(after["new_fen"], "b5c6", after["new_pgn"], moves_uci=after["new_moves_uci"])
    assert not ok                                  # the pawns leave the fifth rank: the rook would check the king


def test_en_passant_without_a_pin_is_played():
    after = play("8/2p5/8/KP6/8/8/8/7k b - - 0 1", ["c7c5"])
    ok, data = GameEngine.process_move(after["new_fen"], "b5c6", after["new_pgn"], moves_uci=after["new_moves_uci"])
    assert ok and data["san"] == "bxc6"
    assert chess.Board(data["new_fen"]).piece_at(chess.C5) is None


@pytest.mark.parametrize(("uci", "king", "rook"), [("b1e1", chess.G1, chess.F1), ("b1a1", chess.C1, chess.D1)])
def test_chess960_castling_both_sides(uci, king, rook):
    fen = "1k6/8/8/8/8/8/8/RK2R3 w EA - 0 1"
    ok, data = GameEngine.process_move(fen, uci)
    assert ok and data["san"] in ("O-O", "O-O-O")
    board = chess.Board(data["new_fen"], chess960=True)
    assert board.piece_at(king) == chess.Piece(chess.KING, chess.WHITE)
    assert board.piece_at(rook) == chess.Piece(chess.ROOK, chess.WHITE)


@pytest.mark.parametrize("typed", ["e1h1", "e1a1", "0000"])
def test_non_canonical_and_null_moves_are_refused(typed):
    """Found by the differential test of test_perft.py: king-takes-rook castling in ordinary chess was accepted and
    stored as typed; python-chess's own parser also takes the null move. Only the canonical legal moves pass."""
    fen = "r3k2r/p1ppqpb1/bn2pnp1/3PN3/1p2P3/2N2Q1p/PPPBBPPP/R3K2R w KQkq - 0 1"
    assert GameEngine.process_move(fen, typed, moves_uci="") == (False, None)


def test_san_is_not_accepted():
    assert GameEngine.process_move(STARTING_FEN, "e4") == (False, None)


def test_fivefold_outranks_threefold_on_the_board():
    board = chess.Board()
    for _ in range(4):
        for uci in ("g1f3", "g8f6", "f3g1", "f6g8"):
            board.push_uci(uci)
    assert terminal_outcome(board) == ("1/2-1/2", Termination.FIVEFOLD_REPETITION)
