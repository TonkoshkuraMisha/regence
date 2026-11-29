# --- FILE: tests/test_lesson_miner_rules.py ---
"""
Pure motif rules of the lesson position miner (scripts/dev/mine_lesson_positions.py) added for the Great Course modules
of levels 3-5: knight_outpost (S3.8), minor_exchange (S4.10), restriction (S4.8), worst_piece and prophylaxis (S4.9),
critical (S5.1), quiet_over_forcing (C5.1), greedy_refuted (C4.1), development_lead (S5.2), greek_gift and
bishop_takes_g7 (S5.3), exchange_sac (S5.4), sicilian_d5 (O3.2), endgame_technique (E5.2),
closed_break (O3.1), last_piece (O4.1). Fixtures are
positions of the lessons built from them. The engine part of the miner is not run here.
"""

import chess

from scripts.dev.mine_lesson_positions import (
    rule_bishop_takes_g7,
    rule_closed_break,
    rule_critical,
    rule_development_lead,
    rule_endgame_technique,
    rule_exchange_sac,
    rule_greedy_refuted,
    rule_greek_gift,
    rule_knight_outpost,
    rule_last_piece,
    rule_minor_exchange,
    rule_prophylaxis,
    rule_quiet_over_forcing,
    rule_restriction,
    rule_sicilian_d5,
    rule_worst_piece,
)

# Korchnoi - Ekstroem 2010: ...e3 takes many squares from White's rooks and pawns.
EKSTROEM = "4r3/p5k1/1p4pp/2pPr3/P1P1p3/6RP/6P1/4R1K1 b - - 0 38"
# Keres - Bondarevsky 1941 (lesson strategy-worst-piece): the idle rook f1 goes to the open c-file.
BONDAREVSKY = "8/2R1bkpp/pr2pp2/1p1r4/1P6/PN4P1/4PP1P/5RK1 w - - 2 30"
# Rubinstein - Lowcki 1927 (lesson strategy-worst-piece): Ng2 closes the diagonal h3-f1 before ...Bxf1.
LOWCKI = "r2r2k1/p1q1bppp/1p1p1nn1/2pPp3/2P1P3/PP1B2Pb/1B1NQP1P/2R1NRK1 w - - 3 17"

# Rubinstein - Salwe 1905 (lesson strategy-centralisation): ...Nd4 is protected by e5, and White has no pawn for c3/e3.
SALWE = "1r6/5kpp/2n2p2/4p3/4P1P1/1p1K1P2/1R4P1/N7 b - - 1 44"
# Steinitz - Bird 1866: Bxe7 trades the bishop for the bishop e7, which the queen d8 defends.
BIRD = "r2q1rk1/pp1nbppp/4b3/3p2B1/8/2N2P2/PPPQN1PP/2KR3R w - - 0 14"


def test_knight_outpost_takes_a_pawn_guarded_central_square():
    board = chess.Board(SALWE)
    assert rule_knight_outpost(board, chess.Move.from_uci("c6d4"))
    assert not rule_knight_outpost(board, chess.Move.from_uci("c6a5"))  # the rim is not the centre
    assert not rule_knight_outpost(board, chess.Move.from_uci("c6b4"))  # no own pawn guards b4


def test_knight_outpost_refuses_a_square_an_enemy_pawn_can_reach():
    # The same knight jump, but White has a pawn on c2 that can go to c3 and attack d4.
    board = chess.Board("1r6/5kpp/2n2p2/4p3/4P1P1/1p1K1P2/1RP3P1/N7 b - - 1 44")
    assert not rule_knight_outpost(board, chess.Move.from_uci("c6d4"))


def test_minor_exchange_is_a_trade_of_minor_pieces():
    board = chess.Board(BIRD)
    assert rule_minor_exchange(board, chess.Move.from_uci("g5e7"))
    assert not rule_minor_exchange(board, chess.Move.from_uci("g5f4"))  # not a capture
    assert not rule_minor_exchange(board, chess.Move.from_uci("c3d5"))  # takes a pawn, not a piece


def test_minor_exchange_skips_a_recapture():
    # The white knight on c6 is defended by the pawn b5; ...Bxc6 trades the bishop for it.
    standing = chess.Board("4k3/1b6/2N5/1P6/8/8/8/4K3 b - - 0 20")
    assert rule_minor_exchange(standing, chess.Move.from_uci("b7c6"))
    # The same picture right after Nd4xc6: taking back on c6 is a recapture, not a choice of exchange.
    recapture = chess.Board("4k3/1b6/2n5/1P6/3N4/8/8/4K3 w - - 0 20")
    recapture.push(chess.Move.from_uci("d4c6"))
    assert not rule_minor_exchange(recapture, chess.Move.from_uci("b7c6"))


def test_restriction_takes_squares_away():
    board = chess.Board(EKSTROEM)
    assert rule_restriction(board, chess.Move.from_uci("e4e3"))
    assert not rule_restriction(board, chess.Move.from_uci("h6h5"))  # a pawn move that squeezes nothing


def test_worst_piece_is_the_least_mobile_one_going_active():
    board = chess.Board(BONDAREVSKY)
    assert rule_worst_piece(board, chess.Move.from_uci("f1c1"))
    assert not rule_worst_piece(board, chess.Move.from_uci("b3c5"))  # the knight is not the worst piece


def test_prophylaxis_removes_the_threat_without_running_away():
    board = chess.Board(LOWCKI)
    assert rule_prophylaxis(board, chess.Move.from_uci("e1g2"))  # the line h3-f1 is closed
    assert not rule_prophylaxis(board, chess.Move.from_uci("f1e1"))  # the threatened rook simply leaves


# Steinitz - Blackburne 1862 (lesson strategy-critical-position): pieces in contact, captures for both sides.
BLACKBURNE = "4rrk1/pbpqnp1p/1p1p1npb/5PQ1/3P4/2NB2N1/PPP3PP/R4RK1 w - - 0 15"
# Steinitz - Robey 1862 (lesson calc-creative): the quiet retreat Bd1 while captures were available.
ROBEY = "6k1/b1p3pp/p1np1p2/4pP2/qB2P1B1/2PP3P/6P1/1Q5K w - - 2 27"
# Steinitz - Lenhof 1859 (lesson calc-technique): Bxc6 is possible, the master played d5.
LENHOF = "r1b1k1nr/bppq1ppp/p1np4/8/B2PP3/1Q3N2/P4PPP/RNB2RK1 w kq - 2 12"


def test_critical_needs_tension():
    assert rule_critical(chess.Board(BLACKBURNE), chess.Move.from_uci("g5h6"))
    calm = chess.Board("6k1/5ppp/8/8/8/8/5PPP/6K1 w - - 0 20")
    assert not rule_critical(calm, chess.Move.from_uci("g1f1"))


def test_quiet_over_forcing_skips_the_captures_themselves():
    board = chess.Board(ROBEY)
    assert rule_quiet_over_forcing(board, chess.Move.from_uci("g4d1"))
    assert not rule_quiet_over_forcing(board, chess.Move.from_uci("b4d6"))  # a capture is not the quiet choice


def test_greedy_refuted_is_a_non_capture_next_to_a_tempting_capture():
    board = chess.Board(LENHOF)
    assert rule_greedy_refuted(board, chess.Move.from_uci("d4d5"))
    assert not rule_greedy_refuted(board, chess.Move.from_uci("a4c6"))  # the capture itself


# Rubinstein - Levitsky 1912 (lesson strategy-development-lead): Black's king on e8, both bishops at home.
LEVITSKY = "rqb1kb1r/1p1n1ppp/p4n2/8/Q3P3/2N1BN2/PP2B1PP/R3K2R w KQkq - 2 14"
# Keres - Sucha 1943 and Keres - Foltys 1943 (lesson strategy-king-sacrifices): Bxh7+ and Bxg7.
SUCHA = "r1bq1rk1/1p1n1ppp/p4b2/4p3/3P3P/3B1N2/PP1BQPP1/R3K2R w KQ - 0 13"
FOLTYS = "r4rk1/pb1qbppp/1p2p3/2pP4/2n2N2/6P1/PBP2PBP/1R1Q1RK1 w - - 0 15"


def test_development_lead_needs_the_king_in_the_centre_and_pieces_at_home():
    assert rule_development_lead(chess.Board(LEVITSKY), chess.Move.from_uci("e4e5"))
    assert not rule_development_lead(chess.Board(SUCHA), chess.Move.from_uci("d3h7"))  # Black has castled


def test_greek_gift_and_bishop_takes_g7():
    assert rule_greek_gift(chess.Board(SUCHA), chess.Move.from_uci("d3h7"))
    assert not rule_greek_gift(chess.Board(SUCHA), chess.Move.from_uci("d3e4"))
    assert rule_bishop_takes_g7(chess.Board(FOLTYS), chess.Move.from_uci("b2g7"))
    assert not rule_bishop_takes_g7(chess.Board(FOLTYS), chess.Move.from_uci("b2a1"))


# Rubinstein - Saemisch 1929 (lesson strategy-positional-sacrifice): ...Rxe5 gives the exchange with level material.
SAEMISCH = "5r2/1b2r1kp/1p4p1/nP1pN3/2pP4/2P1P3/R1B3KP/1R6 b - - 0 28"
# Bouaziz - Geller 1967 (lesson opening-sicilian-ideas): ...Rxc3 in a Dragon; and Geller - Razuvaev 1986: ...d5.
BOUAZIZ = "3r2k1/pp2ppbp/6p1/N3p3/2r3b1/2N1B3/PPP5/1K4RR b - - 1 22"
RAZUVAEV = "2q2rk1/4bppp/p2ppn2/1p6/bn2P3/N3BB2/2P1QPPP/R4RK1 b - - 1 19"


def test_exchange_sac_is_a_rook_for_a_defended_minor_piece_from_level_material():
    assert rule_exchange_sac(chess.Board(SAEMISCH), chess.Move.from_uci("e7e5"))
    assert rule_exchange_sac(chess.Board(BOUAZIZ), chess.Move.from_uci("c4c3"))
    assert not rule_exchange_sac(chess.Board(SAEMISCH), chess.Move.from_uci("a5c6"))  # not a rook
    # A recapture in the middle of a trade: the mover is already a piece down.
    behind = chess.Board(SAEMISCH)
    behind.remove_piece_at(chess.A5)
    assert not rule_exchange_sac(behind, chess.Move.from_uci("e7e5"))


def test_sicilian_d5_needs_the_open_sicilian_pawns():
    assert rule_sicilian_d5(chess.Board(RAZUVAEV), chess.Move.from_uci("d6d5"))
    assert not rule_sicilian_d5(chess.Board(RAZUVAEV), chess.Move.from_uci("e6e5"))
    closed = chess.Board(RAZUVAEV)
    closed.set_piece_at(chess.D3, chess.Piece(chess.PAWN, chess.WHITE))  # White still has a d-pawn
    assert not rule_sicilian_d5(closed, chess.Move.from_uci("d6d5"))


# Anderssen - Steinitz 1866 (lesson endgame-masters-technique): ...Ke4 in a knight endgame.
STEINITZ_KNIGHTS = "8/8/6pp/5k2/3n1p2/7P/5PK1/4N3 b - - 3 53"


def test_endgame_technique_is_a_quiet_move_without_queens():
    assert rule_endgame_technique(chess.Board(STEINITZ_KNIGHTS), chess.Move.from_uci("f5e4"))
    crowded = chess.Board(STEINITZ_KNIGHTS)  # five pieces besides kings and pawns: not yet an endgame of technique
    for square in (chess.A1, chess.B1, chess.A8):
        crowded.set_piece_at(square, chess.Piece(chess.ROOK, square != chess.A8))
    assert not rule_endgame_technique(crowded, chess.Move.from_uci("f5e4"))
    with_queens = chess.Board(STEINITZ_KNIGHTS)
    with_queens.set_piece_at(chess.A1, chess.Piece(chess.QUEEN, chess.WHITE))
    with_queens.set_piece_at(chess.A8, chess.Piece(chess.QUEEN, chess.BLACK))
    assert not rule_endgame_technique(with_queens, chess.Move.from_uci("f5e4"))


# Korchnoi - Spassky 1977 and Petrosian - Corral 1954 (lesson opening-closed-breaks): ...c5 and e4 against d4/d5.
SPASSKY = "r2q1rk1/1b1n1pp1/1pp2b1p/pP1p4/3P4/2N1PN2/P3BPPP/2RQ1RK1 b - - 0 14"
CORRAL = "r1b1r1k1/pp3ppp/2pq1n2/3p4/3P4/2PBPP1P/P1Q1N1P1/R3K2R w KQ - 0 15"


def test_closed_break_needs_locked_d_pawns():
    assert rule_closed_break(chess.Board(SPASSKY), chess.Move.from_uci("c6c5"))
    assert rule_closed_break(chess.Board(CORRAL), chess.Move.from_uci("e3e4"))
    assert not rule_closed_break(chess.Board(CORRAL), chess.Move.from_uci("f3f4"))  # not a c- or e-pawn break
    opened = chess.Board(CORRAL)
    opened.remove_piece_at(chess.D5)  # the centre is no longer locked
    assert not rule_closed_break(opened, chess.Move.from_uci("e3e4"))


# Blackburne - Steinitz 1863 (lesson opening-to-middlegame): White has castled, the bishop c1 and the rook a1 are at home.
BLACKBURNE = "r2qr3/ppp2kpp/1b1p1n2/n3P3/3P4/2N2Q2/P4PPP/R1B1R1K1 w - - 1 18"


def test_last_piece_leaves_its_home_square_after_castling():
    assert rule_last_piece(chess.Board(BLACKBURNE), chess.Move.from_uci("c1g5"))
    assert not rule_last_piece(chess.Board(BLACKBURNE), chess.Move.from_uci("f3e4"))  # the queen is already out
    uncastled = chess.Board(BLACKBURNE)
    uncastled.remove_piece_at(chess.G1)
    uncastled.set_piece_at(chess.E1, chess.Piece(chess.KING, chess.WHITE))
    assert not rule_last_piece(uncastled, chess.Move.from_uci("c1g5"))
