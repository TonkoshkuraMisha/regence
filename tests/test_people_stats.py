"""The rules of the "what people play" aggregate (task 54.6, src/services/people_stats.py) and its stage-1 reader."""

import chess
import chess.polyglot
import pytest

from scripts.measure_people_stats import count_batch
from src.services import people_stats
from src.services.people_stats import GameCell

HEADERS = {"Result": "1-0", "WhiteElo": "1850", "BlackElo": "1950", "TimeControl": "180+2", "Termination": "Normal"}


def test_a_game_goes_to_the_band_of_the_mean_rating_and_the_site_speed():
    assert people_stats.game_cell(HEADERS) == GameCell(band=1, speed=1, result=0)    # 1900, 3+2 is blitz
    assert people_stats.game_cell({**HEADERS, "WhiteElo": "2500", "BlackElo": "2400", "Result": "0-1",
                                   "TimeControl": "60+0"}) == GameCell(band=3, speed=0, result=2)
    assert people_stats.game_cell({**HEADERS, "WhiteElo": "1599", "BlackElo": "1600"}).band == 0


@pytest.mark.parametrize("change", [
    {"Variant": "Chess960"}, {"Termination": "Abandoned"}, {"Termination": "Rules infraction"},
    {"WhiteTitle": "BOT"}, {"BlackElo": "?"}, {"TimeControl": "-"}, {"Result": "*"},
])
def test_games_that_say_nothing_about_people_s_moves_do_not_count(change):
    assert people_stats.game_cell({**HEADERS, **change}) is None


def test_the_movetext_gives_its_moves_without_numbers_comments_or_the_result():
    text = "1. e4 { [%clk 0:03:00] } 1... e5?! 2. Nf3 $1 Nc6 3. Bb5 a6 1-0"
    assert people_stats.movetext_sans(text) == ["e4", "e5", "Nf3", "Nc6", "Bb5", "a6"]
    assert people_stats.movetext_sans(text, limit=3) == ["e4", "e5", "Nf3"]


def test_a_game_counts_each_position_and_move_once_and_transpositions_merge():
    counts: dict[int, int] = {}
    plies: dict[int, int] = {}
    assert people_stats.count_game(["Nf3", "Nf6", "c4", "e6"], GameCell(1, 1, 0), counts, plies) == 4
    assert people_stats.count_game(["c4", "Nf6", "Nf3", "e6"], GameCell(1, 1, 1), counts, plies) == 4
    board = chess.Board()
    for san in ("Nf3", "Nf6", "c4"):
        board.push_san(san)
    transposed = chess.polyglot.zobrist_hash(board)
    e6 = chess.Move.from_uci("e7e6")
    assert people_stats.unpack_results(counts[people_stats.cell_key(transposed, e6, 1, 1)]) == (1, 1, 0)
    assert len(counts) == 7                                # eight moves, the transposed e6 counted in one cell
    assert plies[chess.polyglot.zobrist_hash(chess.Board())] == 0 and plies[transposed] == 3
    board.push(e6)
    assert chess.polyglot.zobrist_hash(board) not in plies   # the last move's result is no "from" position


def test_a_damaged_movetext_stops_at_its_first_illegal_move():
    counts: dict[int, int] = {}
    assert people_stats.count_game(["e4", "Ke7", "Qxf7"], GameCell(0, 0, 0), counts, {}) == 1   # Ke7: e7 is taken
    assert len(counts) == 1


def test_packed_counts_add_field_by_field_and_the_size_report_drops_rare_moves():
    counts: dict[int, int] = {}
    plies: dict[int, int] = {}
    for result in (0, 0, 1, 2, 0):
        people_stats.count_game(["e4", "e5"], GameCell(band=2, speed=2, result=result), counts, plies)
    people_stats.count_game(["d4"], GameCell(band=0, speed=3, result=1), counts, plies)
    merged: dict[int, int] = {}
    people_stats.merge(merged, counts)
    people_stats.merge(merged, counts)
    start = chess.polyglot.zobrist_hash(chess.Board())
    e4 = chess.Move.from_uci("e2e4")
    assert people_stats.unpack_results(merged[people_stats.cell_key(start, e4, 2, 2)]) == (6, 2, 2)
    report = people_stats.size_report(counts, plies)
    assert (report["cells"], report["edges"], report["positions"]) == (3, 3, 2)
    kept = {(row["ply_cap"], row["min_games"]): row for row in report["kept"]}
    assert kept[(30, 5)]["edges"] == 2 and kept[(30, 5)]["positions"] == 2      # e4 and e5 seen five times, d4 once
    assert kept[(30, 1)]["edges"] == 3
    assert kept[(30, 1)]["bytes"] == 3 * people_stats.EDGE_BYTES + 3 * people_stats.CELL_BYTES


def test_the_reader_counts_a_batch_of_dump_text():
    game = ('[Event "Rated Blitz game"]\n[Result "1-0"]\n[WhiteElo "1500"]\n[BlackElo "1500"]\n'
            '[TimeControl "300+0"]\n[Termination "Normal"]\n\n1. e4 e5 2. Qh5 Nc6 3. Bc4 Nf6 4. Qxf7# 1-0\n')
    bot = game.replace('[Result "1-0"]', '[Result "1-0"]\n[WhiteTitle "BOT"]')
    broken = game.replace("1. e4 e5", "1. e5 e4")
    counts, plies, counted, skipped = count_batch(("\n\n" + game + "\n" + bot + "\n" + broken).encode())
    assert (counted, skipped) == (1, 2)                   # the BOT game and the one whose first move is illegal
    assert len(counts) == 7 and len(plies) == 7


def test_a_sample_keeps_whole_positions_and_scales_the_totals():
    games = [["e4", "e5", "Nf3"], ["d4", "d5", "c4"], ["e4", "c5", "Nf3"], ["c4", "e5", "Nc3"]]
    full: dict[int, int] = {}
    full_plies: dict[int, int] = {}
    kept: dict[int, int] = {}
    kept_plies: dict[int, int] = {}
    for sans in games:
        people_stats.count_game(sans, GameCell(1, 1, 0), full, full_plies)
        people_stats.count_game(sans, GameCell(1, 1, 0), kept, kept_plies, sample=2)
    assert all(people_stats.unpack_key(key)[0] % 2 == 0 for key in kept)
    assert kept == {key: value for key, value in full.items() if people_stats.unpack_key(key)[0] % 2 == 0}
    report = people_stats.size_report(kept, kept_plies, sample=2)
    assert report["positions"] == 2 * len(kept_plies) and report["cells"] == 2 * len(kept)


CHESS960 = {**HEADERS, "Variant": "Chess960", "FEN": "qnrbbknr/pppppppp/8/8/8/8/PPPPPPPP/QNRBBKNR w KQkq - 0 1"}


def test_a_chess960_game_counts_only_for_the_chess960_aggregate_and_starts_from_its_fen():
    assert people_stats.game_cell(CHESS960) is None
    assert people_stats.game_cell(CHESS960, "Chess960") == GameCell(band=1, speed=1, result=0)
    assert people_stats.game_cell(HEADERS, "Chess960") is None
    board = people_stats.start_board(CHESS960, "Chess960")
    assert board is not None and board.chess960 and board.fen() == CHESS960["FEN"]
    assert people_stats.start_board(HEADERS, "Standard") == chess.Board()


@pytest.mark.parametrize("fen", [None, "not a fen", "8/8/8/8/8/8/8/8 w - - 0 1",
                                 "qnrbbknr/pppppppp/8/8/4P3/8/PPPP1PPP/QNRBBKNR b KQkq - 0 1"])
def test_a_chess960_game_without_a_legal_start_does_not_count(fen):
    headers = {key: value for key, value in CHESS960.items() if key != "FEN"}
    if fen is not None:
        headers["FEN"] = fen
    assert people_stats.start_board(headers, "Chess960") is None


def test_chess960_castling_rights_away_from_the_corners_keep_positions_apart():
    with_rights = chess.Board("1r2k1r1/8/8/8/8/8/8/1R2K1R1 w GBgb - 0 1", chess960=True)
    without = chess.Board("1r2k1r1/8/8/8/8/8/8/1R2K1R1 w - - 0 1", chess960=True)
    assert chess.polyglot.zobrist_hash(with_rights) != chess.polyglot.zobrist_hash(without)


def test_a_chess960_game_is_played_from_its_start_with_its_own_castling():
    board = chess.Board("rk2r3/pppppppp/8/8/8/8/PPPPPPPP/RK2R3 w EAea - 0 1", chess960=True)   # a middlegame, not a start
    assert board is not None
    counts: dict[int, int] = {}
    plies: dict[int, int] = {}
    assert people_stats.count_game(["O-O", "O-O-O"], GameCell(0, 0, 1), counts, plies, board=board) == 2
    assert len(counts) == 2 and min(plies.values()) == 0


def test_the_reader_counts_a_chess960_batch_from_each_game_s_start():
    game = ('[Event "Rated Chess960 game"]\n[Result "0-1"]\n[WhiteElo "1500"]\n[BlackElo "1500"]\n'
            '[TimeControl "180+0"]\n[Termination "Normal"]\n'
            '[FEN "qnrbbknr/pppppppp/8/8/8/8/PPPPPPPP/QNRBBKNR w KQkq - 0 1"]\n[SetUp "1"]\n[Variant "Chess960"]\n\n'
            '1. c4 { [%clk 0:03:00] } 1... h5 2. b4 Nf6 0-1\n')
    standard = game.replace('[Variant "Chess960"]', '[Variant "Standard"]')
    counts, plies, counted, skipped = count_batch(("\n" + game + "\n" + standard).encode(), 1, "Chess960")
    assert (counted, skipped) == (1, 1)
    assert len(counts) == 4 and sorted(plies.values()) == [0, 1, 2, 3]
