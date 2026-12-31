"""
The puzzle books' data (task 48.45): the build rules of scripts/dev/build_book_puzzles.py - the adaptation (colours swapped,
mirrored), the completed mate-in-two line, what is taken as it is - and the shipped file data/puzzles/books.csv.gz
(the lichess columns the importer reads, every line legal after the opponent's setup move, a mate book's lines end
in mate, ids unique, themes from the registry).
"""

import chess
from sqlalchemy import select

from scripts.dev import build_book_puzzles as build
from src.models.puzzle import Puzzle, PuzzleTheme
from src.services.puzzle_import import BOOK_SOURCE, BOOKS, import_rows, read_subset, validate_row
from src.services.themes import THEMES_BY_CODE

ROWS = list(read_subset(BOOKS))


def test_a_real_game_and_an_old_composition_are_taken_as_they_are():
    assert build.is_free("Lasker — Capablanca, 1921")
    assert build.is_free("Saavedra, 1895")
    assert not build.is_free("Kubbel, 1941")
    assert not build.is_free("")                        # the course's own exercise


def test_adapting_swaps_colours_mirrors_and_keeps_the_solution():
    # White mates in one with Qh7#; after adapting Black mates with the mirrored move.
    board = chess.Board("6k1/5ppp/8/8/8/8/5PPP/3Q2K1 w - - 0 1")
    mate = chess.Move.from_uci("d1d8")
    adapted, (move,) = build.adapt(board, [mate])
    assert adapted.turn == chess.BLACK
    # No castling right and no king at home: mirrored left to right too - the queen comes from e8, not d8.
    assert adapted.piece_at(chess.E8) == chess.Piece(chess.QUEEN, chess.BLACK)
    adapted.push(move)
    assert adapted.is_checkmate()


def test_a_castling_right_keeps_the_files():
    board = chess.Board("r3k2r/8/8/8/8/8/8/R3K2R w KQkq - 0 1")
    adapted, _ = build.adapt(board, [])
    assert adapted.castling_rights and adapted.piece_at(chess.E1) == chess.Piece(chess.KING, chess.WHITE)
    assert adapted.turn == chess.BLACK


def test_a_mate_in_two_key_gets_its_full_line():
    # Key Rb7 (zugzwang-free quiet move): every reply is met by a mate in one.
    board = chess.Board("k7/8/1K6/8/8/8/8/1R6 w - - 0 1")
    line = build.complete_mate_in_2(board, chess.Move.from_uci("b1h1"))
    assert line is not None and len(line) == 3
    end = board.copy()
    for move in line:
        end.push(move)
    assert end.is_checkmate()


def test_a_key_that_does_not_force_mate_is_refused():
    board = chess.Board("k7/8/1K6/8/8/8/8/1R6 w - - 0 1")
    assert build.complete_mate_in_2(board, chess.Move.from_uci("b6c6")) is None


def test_the_setup_move_is_quiet_and_leads_to_the_position():
    start = chess.Board("6k1/5ppp/8/8/8/8/5PPP/3Q2K1 b - - 0 1")   # Black to move: White made the setup move
    before, move = build.setup_move(start)
    assert before.turn == chess.WHITE and not before.is_capture(move)
    before.push(move)
    assert before.fen().split()[:4] == start.fen().split()[:4]


def test_a_check_in_the_position_is_given_by_the_setup_move():
    start = chess.Board("4k3/8/8/8/8/8/8/4RK2 b - - 0 1")          # Re1 checks the black king
    before, move = build.setup_move(start)
    assert not before.is_check()                                   # the solver's king was not in check before it
    before.push(move)
    assert before.is_check()


def test_every_book_is_present_and_large_enough():
    counts = {book.code: sum(build.book_of(row) == book.code for row in ROWS) for book in build.BOOKS}
    assert all(count >= 10 for count in counts.values()), counts
    assert len(ROWS) >= 1500
    assert len({row["PuzzleId"] for row in ROWS}) == len(ROWS)
    assert all(len(row["PuzzleId"]) <= 20 for row in ROWS)        # puzzles.source_id


def test_every_puzzle_is_legal_and_reaches_its_goal():
    books = {book.code: book for book in build.BOOKS}
    for row in ROWS:
        assert list(row) == list(build.COLUMNS)
        assert validate_row(row), row["PuzzleId"]                  # what the importer checks
        board = chess.Board(row["FEN"])
        for uci in row["Moves"].split():
            board.push_uci(uci)
        if books[build.book_of(row)].mate:
            assert board.is_checkmate(), row["PuzzleId"]
        tags = row["Themes"].split()
        assert tags[0].startswith(build.BOOK_TAG)
        assert all(tag.removeprefix("regence:") in THEMES_BY_CODE for tag in tags[1:]), row["PuzzleId"]
        assert int(row["RatingDeviation"]) == build.UNRATED_DEVIATION


def test_the_build_is_reproducible(tmp_path):
    """The same rows give the same bytes (no name or time in the gzip header), so a rebuild shows no false change."""
    first, second = tmp_path / "one" / "books.csv.gz", tmp_path / "books.csv.gz"
    first.parent.mkdir()
    build.write(ROWS, first)
    build.write(ROWS, second)
    assert first.read_bytes() == second.read_bytes()


async def test_book_puzzles_are_imported_under_their_own_source_with_their_themes(db_session):
    """The deploy's import path (scripts/import_puzzles.py): a book row becomes a puzzle of BOOK_SOURCE with its book
    tag kept in source_tags and its registry themes attached; a second run adds nothing."""
    row = next(row for row in ROWS if build.book_of(row) == "double_attack" and "regence:fork" in row["Themes"])
    assert await import_rows(db_session, [row], BOOK_SOURCE) == (1, 0)
    assert await import_rows(db_session, [row], BOOK_SOURCE) == (0, 1)
    puzzle = await db_session.scalar(select(Puzzle).where(Puzzle.source == BOOK_SOURCE))
    assert puzzle.source_tags.startswith(f"{build.BOOK_TAG}double_attack")
    themes = set((await db_session.scalars(select(PuzzleTheme.theme).where(PuzzleTheme.puzzle_id == puzzle.id))).all())
    assert "fork" in themes
