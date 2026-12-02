# --- FILE: tests/test_perft.py ---
"""
Task 35.12: the rules library is proved by perft, and the server's move check agrees with it.

The server validates moves with python-chess (src/services/game_engine.py). Perft counts every legal move sequence to a
depth; one wrong rule (castling through check, en passant out of a pin, promotion, Chess960 castling) changes the
count. Reference values: the standard positions - CHESS_PORTAL_SYSTEM_PROMPT.md, appendix A; Chess960 - the
chessprogramming.org table "Chess960 Perft Results" (checked 02.12.2026). The fast set runs in every CI run; the
full set (marker perft_full) runs nightly (.github/workflows/nightly.yml).

The differential test sends every from-to square pair of the reference positions through GameEngine.process_move:
exactly the legal moves are accepted.
"""

import chess
import pytest

from src.services.game_engine import GameEngine

# (name, FEN, {depth: nodes}) - appendix A.
STANDARD = [
    ("start", chess.STARTING_FEN, {1: 20, 2: 400, 3: 8_902, 4: 197_281, 5: 4_865_609}),
    ("kiwipete", "r3k2r/p1ppqpb1/bn2pnp1/3PN3/1p2P3/2N2Q1p/PPPBBPPP/R3K2R w KQkq - 0 1",
     {1: 48, 2: 2_039, 3: 97_862, 4: 4_085_603}),
    ("position3", "8/2p5/3p4/KP5r/1R3p1k/8/4P1P1/8 w - - 0 1", {1: 14, 2: 191, 3: 2_812, 4: 43_238, 5: 674_624}),
    ("position4", "r3k2r/Pppp1ppp/1b3nbN/nP6/BBP1P3/q4N2/Pp1P2PP/R2Q1RK1 w kq - 0 1",
     {1: 6, 2: 264, 3: 9_467, 4: 422_333}),
    ("position5", "rnbq1k1r/pp1Pbppp/2p5/8/2B5/8/PPP1NnPP/RNBQK2R w KQ - 1 8", {1: 44, 2: 1_486, 3: 62_379, 4: 2_103_487}),
]

# Chess960 - chessprogramming.org, "Chess960 Perft Results", the first six positions (Shredder-FEN castling).
CHESS960 = [
    ("960-1", "bqnb1rkr/pp3ppp/3ppn2/2p5/5P2/P2P4/NPP1P1PP/BQ1BNRKR w HFhf - 2 9", {1: 21, 2: 528, 3: 12_189, 4: 326_672}),
    ("960-2", "2nnrbkr/p1qppppp/8/1ppb4/6PP/3PP3/PPP2P2/BQNNRBKR w HEhe - 1 9", {1: 21, 2: 807, 3: 18_002, 4: 667_366}),
    ("960-3", "b1q1rrkb/pppppppp/3nn3/8/P7/1PPP4/4PPPP/BQNNRKRB w GE - 1 9", {1: 20, 2: 479, 3: 10_471, 4: 273_318}),
    ("960-4", "qbbnnrkr/2pp2pp/p7/1p2pp2/8/P3PP2/1PPP1KPP/QBBNNR1R w hf - 0 9", {1: 22, 2: 593, 3: 13_440, 4: 382_958}),
    ("960-5", "1nbbnrkr/p1p1ppp1/3p4/1p3P1p/3Pq2P/8/PPP1P1P1/QNBBNRKR w HFhf - 0 9",
     {1: 28, 2: 1_120, 3: 31_058, 4: 1_171_749}),
    ("960-6", "qnbnr1kr/ppp1b1pp/4p3/3p1p2/8/2NPP3/PPP1BPPP/QNB1R1KR w HEhe - 1 9", {1: 29, 2: 899, 3: 26_578, 4: 824_055}),
]

# The fast set stays within a few seconds: every position up to this depth in each CI run, the rest nightly.
FAST_DEPTH = 3


def perft(board: chess.Board, depth: int) -> int:
    """The number of legal move sequences of the given length (the last ply is counted, not played)."""
    if depth == 1:
        return board.legal_moves.count()
    nodes = 0
    for move in board.legal_moves:
        board.push(move)
        nodes += perft(board, depth - 1)
        board.pop()
    return nodes


def _cases(positions: list, chess960: bool, *, fast: bool) -> list:
    return [
        pytest.param(fen, chess960, depth, nodes, id=f"{name}-d{depth}",
                     marks=() if fast else (pytest.mark.perft_full,))
        for name, fen, counts in positions
        for depth, nodes in counts.items()
        if (depth <= FAST_DEPTH) == fast
    ]


@pytest.mark.parametrize(("fen", "chess960", "depth", "nodes"),
                         _cases(STANDARD, False, fast=True) + _cases(CHESS960, True, fast=True))
def test_perft_fast(fen, chess960, depth, nodes):
    assert perft(chess.Board(fen, chess960=chess960), depth) == nodes


@pytest.mark.parametrize(("fen", "chess960", "depth", "nodes"),
                         _cases(STANDARD, False, fast=False) + _cases(CHESS960, True, fast=False))
def test_perft_full(fen, chess960, depth, nodes):
    assert perft(chess.Board(fen, chess960=chess960), depth) == nodes


@pytest.mark.parametrize(("name", "fen"), [(name, fen) for name, fen, _ in STANDARD])
def test_server_accepts_exactly_the_legal_moves(name, fen):
    """Every from-to pair (with every promotion piece on the last rank) through the server's move check."""
    board = chess.Board(fen)
    legal = {move.uci() for move in board.legal_moves}
    accepted = set()
    for start in chess.SQUARES:
        for end in chess.SQUARES:
            if start == end:
                continue
            base = chess.square_name(start) + chess.square_name(end)
            for uci in (base, *(base + piece for piece in "qrbn")):
                ok, _ = GameEngine.process_move(fen, uci)
                if ok:
                    accepted.add(uci)
    assert accepted == legal, name
