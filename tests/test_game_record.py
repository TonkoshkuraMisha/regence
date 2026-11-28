"""
One reading of a game of any origin (task 29.2, src/services/game_record.py): a game of the games table, an imported
game and a library game give the same record - start board (a set-up position and chess960 too), main line, result,
names - and a readable review.
"""

import chess

from src.models.game import Game
from src.models.imported_game import ImportedGame
from src.models.library import LibraryGame
from src.services import game_record

PGN = '[Event "Paris"]\n[Date "1858.??.??"]\n[White "Morphy"]\n[Black "Duke"]\n[Result "1-0"]\n[ECO "C41"]\n\n' \
      '1. e4 e5 2. Nf3 d6 1-0\n'


def test_a_game_row_reads_names_moves_and_the_review():
    record = game_record.from_game(Game(id=5, pgn=PGN, result="1-0", eco=None, analysis_json='{"moves": []}'))
    assert record is not None
    assert (record.source, record.id, record.white, record.black, record.result) == ("game", 5, "Morphy", "Duke", "1-0")
    assert (record.eco, record.event, record.date) == ("C41", "Paris", "1858.??.??")
    assert record.moves_uci == ("e2e4", "e7e5", "g1f3", "d7d6")
    assert record.standard_start() and record.analysis() == {"moves": []}
    boards = [board.fen() for board, _ in record.positions()]
    assert boards[0] == chess.STARTING_FEN and len(boards) == 4


def test_a_set_up_position_and_chess960_keep_their_start():
    fen = "4k3/8/8/8/8/8/4P3/4K3 w - - 0 1"
    from_header = game_record.from_game(Game(id=1, pgn=f'[SetUp "1"]\n[FEN "{fen}"]\n\n1. e4 *\n'))
    assert from_header is not None and from_header.initial_fen == fen and not from_header.standard_start()
    assert [move.uci() for _, move in from_header.positions()] == ["e2e4"]

    start960 = "bbqnnrkr/pppppppp/8/8/8/8/PPPPPPPP/BBQNNRKR w HFhf - 0 1"
    record = game_record.from_game(Game(id=2, pgn=f'[Variant "Chess960"]\n[SetUp "1"]\n[FEN "{start960}"]\n\n1. e4 *\n'))
    assert record is not None and record.chess960 and record.start_board().chess960
    assert not record.standard_start()


def test_imported_and_library_games_give_the_same_shape():
    imported = game_record.from_imported(ImportedGame(id=9, pgn=PGN, result="1-0", white_name="me", black_name="",
                                                      analysis_json="not json"))
    assert imported is not None and (imported.source, imported.white, imported.black) == ("imported", "me", "Duke")
    assert imported.analysis() is None  # a broken review reads as none, not as an error

    library = game_record.from_library(LibraryGame(id=3, white="Anderssen", black="Kieseritzky", result="1-0", eco="C33",
                                                   event="London", date="1851", moves="e2e4 e7e5 f2f4", start_fen=None))
    assert (library.source, library.pgn, library.analysis_json, library.initial_fen) == ("library", None, None, None)
    assert library.moves_uci == ("e2e4", "e7e5", "f2f4") and library.eco == "C33"
    assert [board.turn for board, _ in library.positions()] == [chess.WHITE, chess.BLACK, chess.WHITE]


def test_a_game_without_a_readable_pgn_has_no_record():
    assert game_record.from_game(Game(id=1, pgn=None)) is None
    assert game_record.from_game(Game(id=1, pgn="")) is None
