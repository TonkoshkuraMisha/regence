# --- FILE: tests/test_static_analyser.py ---
"""
The static analyser (src/services/bots/base.py: static_board_eval_cp, fallback_scores): what bots and the tournament
simulation play by without an engine. Task 39.149 made both faster - bitboards instead of a visit to every square, one
board pushed and taken back instead of a copy per move - and these tests hold them to the exact evaluations, and the order
of the moves, of the code they replaced, kept here as the reference. The reference reads the same constants, so a retuned
value moves both; a slip of the bitboard arithmetic or of the push and pop does not.
"""

import random

import chess

from src.services.bots.base import (
    MATE_CP,
    PAWN_CENTER_BONUS,
    PIECE_CENTER_BONUS,
    PIECE_VALUES,
    fallback_scores,
    static_board_eval_cp,
)
from src.services.bots.style import CENTER_SQUARES, EXTENDED_CENTER


def reference_eval(board: chess.Board, perspective: chess.Color) -> float:
    """static_board_eval_cp as it was before task 39.149: every square visited."""
    if board.is_checkmate():
        return -MATE_CP if board.turn == perspective else MATE_CP
    if board.is_stalemate() or board.is_insufficient_material():
        return 0.0
    score = 0.0
    for square in chess.SQUARES:
        piece = board.piece_at(square)
        if not piece:
            continue
        value = float(PIECE_VALUES[piece.piece_type])
        bonus = PAWN_CENTER_BONUS if piece.piece_type == chess.PAWN else PIECE_CENTER_BONUS
        if square in CENTER_SQUARES:
            value += bonus[0]
        elif square in EXTENDED_CENTER:
            value += bonus[1]
        score += value if piece.color == perspective else -value
    return score


def reference_scores(board: chess.Board) -> dict[chess.Move, float]:
    """fallback_scores as it was before task 39.149: a fresh copy of the board for every move and every reply."""
    us = board.turn
    scores: dict[chess.Move, float] = {}
    for move in board.legal_moves:
        after = board.copy()
        after.push(move)
        if after.is_checkmate():
            scores[move] = MATE_CP
            continue
        worst = MATE_CP
        for reply in after.legal_moves:
            leaf = after.copy()
            leaf.push(reply)
            worst = min(worst, reference_eval(leaf, us))
        scores[move] = worst if after.legal_moves.count() > 0 else 0.0
    return scores


def playout(seed: int, plies: int, chess960: int | None = None) -> list[chess.Board]:
    """Every position of a random game (seeded): openings, wild middlegames, promotions, bare kings, mates."""
    rng = random.Random(seed)
    board = chess.Board.from_chess960_pos(chess960) if chess960 is not None else chess.Board()
    positions = [board.copy(stack=False)]
    while board.ply() < plies and not board.is_game_over():
        board.push(rng.choice(list(board.legal_moves)))
        positions.append(board.copy(stack=False))
    return positions


# Positions a random game rarely reaches, each with what it holds for the analyser.
CRAFTED = {
    "a mate and a stalemate in one move (Qc8#, Qc7)": "k7/8/1K6/2Q5/8/8/8/8 w - - 0 1",
    "a reply that mates (g4 allows Qh4#)": "rnbqkbnr/pppp1ppp/8/4p3/8/5P2/PPPPP1PP/RNBQKBNR w KQkq - 0 2",
    "a mate to deliver (Qh4#)": "rnbqkbnr/pppp1ppp/8/4p3/6P1/5P2/PPPPP2P/RNBQKBNR b KQkq - 0 2",
    "checkmated": "rnb1kbnr/pppp1ppp/8/4p3/6Pq/5P2/PPPPP2P/RNBQKBNR w KQkq - 1 3",
    "stalemated": "k7/2Q5/1K6/8/8/8/8/8 b - - 0 1",
    "en passant (exd6)": "rnbqkbnr/1pp1pppp/p7/3pP3/8/8/PPPP1PPP/RNBQKBNR w KQkq d6 0 3",
    "castling either way": "r3k2r/pppqbppp/2np1n2/4p3/4P3/2NP1N2/PPPQBPPP/R3K2R w KQkq - 0 9",
    "promotions, a capture among them": "r3k3/1P6/8/8/8/8/6p1/4K2R w K - 0 1",
    "kings and minor pieces in the centre": "8/8/3k4/2n1N3/3BK3/8/8/8 w - - 0 1",
    "taking the last pawn leaves bare kings": "8/8/8/5k2/3p4/2K5/8/8 w - - 0 1",
}


def test_the_evaluation_is_the_reference_one_on_thousands_of_positions():
    positions = [chess.Board(fen) for fen in CRAFTED.values()]
    for seed in range(12):
        positions += playout(seed, plies=400, chess960=seed * 37 % 960 if seed % 3 == 0 else None)
    assert len(positions) > 3000
    for board in positions:
        for perspective in chess.COLORS:
            assert static_board_eval_cp(board, perspective) == reference_eval(board, perspective), board.fen()
    finished = [board for board in positions if board.is_game_over()]
    assert any(board.is_checkmate() for board in finished) and any(board.is_insufficient_material() for board in finished)


def test_the_centre_bonuses_are_the_ones_bots_always_had():
    # Queen on d4 (centre +15) and pawn on c4 (ring +15) against pawn on e5 (centre +25) and knight on f5 (ring +8).
    board = chess.Board("4k3/8/8/4pn2/2PQ4/8/8/4K3 w - - 0 1")
    assert static_board_eval_cp(board, chess.WHITE) == (900 + 15 + 100 + 15) - (100 + 25 + 320 + 8) == 577
    assert static_board_eval_cp(board, chess.BLACK) == -577
    assert static_board_eval_cp(chess.Board(), chess.WHITE) == 0.0
    assert static_board_eval_cp(chess.Board("rnbqkbnr/pppppppp/8/8/4P3/8/PPPP1PPP/RNBQKBNR b KQkq - 0 1"),
                                chess.WHITE) == 25.0


def test_the_move_scores_and_their_order_are_the_reference_ones():
    positions = {name: chess.Board(fen) for name, fen in CRAFTED.items()}
    for seed in (5, 11):
        game = playout(seed, plies=150)
        for ply in (30, 90, 150):
            positions[f"seed {seed}, ply {ply}"] = game[ply]
    for name, board in positions.items():
        assert list(fallback_scores(board).items()) == list(reference_scores(board).items()), name
    mate_or_stalemate = fallback_scores(positions["a mate and a stalemate in one move (Qc8#, Qc7)"])
    assert mate_or_stalemate[chess.Move.from_uci("c5c8")] == MATE_CP
    assert mate_or_stalemate[chess.Move.from_uci("c5c7")] == 0.0
    assert fallback_scores(positions["a reply that mates (g4 allows Qh4#)"])[chess.Move.from_uci("g2g4")] == -MATE_CP
    assert fallback_scores(positions["checkmated"]) == {} == fallback_scores(positions["stalemated"])
    bare_kings = fallback_scores(positions["taking the last pawn leaves bare kings"])
    assert bare_kings[chess.Move.from_uci("c3d4")] == 0.0 and min(bare_kings.values()) < 0


def test_the_analysed_board_is_left_as_it_was():
    board = chess.Board()
    for uci in ("e2e4", "e7e5", "g1f3", "b8c6"):
        board.push_uci(uci)
    before = (board.fen(), list(board.move_stack))
    fallback_scores(board)
    assert (board.fen(), list(board.move_stack)) == before
