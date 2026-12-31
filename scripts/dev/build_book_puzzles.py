"""
The puzzle books (task 48.45, owner request of 30.12.2026) -> data/puzzles/books.csv.gz.

Input: a PGN of positions to solve that the owner extracted from a printed chess course (one game per position: the
position in FEN/SetUp, the solution as the main line, the diagram number in the White tag as "No 0323" with "(w)/(b)"
style suffixes for tasks given to both sides, an optional Source tag naming the players of a real game or a problem's
composer and year). The PGN is the owner's own file and is not in the repository; this script and its output are.

Which positions become puzzles: only those whose task is to find moves - mates, tactics, opening traps, endgames and
"find the master's move" tests. The course's other exercises (name the squares, list the captures, the joke and retro
positions, chess on draughts squares, selfmates) are not puzzles a board can check and are left out. Each kept position
goes into one book (BOOKS: a code and a starting difficulty) chosen by its diagram number; the book's order is by
difficulty, then by number. A mate book keeps a position only if its main line ends in mate; every line is replayed
with python-chess and must be legal.

Licensing (owner decision of 30.12.2026, docs/owner-decisions/): a position from a real game is a historical fact, and a
problem composed before PUBLIC_DOMAIN_YEAR is in the public domain - both are taken as they are. Every other position
(the course author's own exercises, later compositions) is adapted: colours swapped and the board mirrored top to bottom
(chess.Board.mirror(), White stays at the bottom), and also mirrored left to right when no castling right is left and
neither king stands on its starting square (a flipped e-file king or a castling right would make the position strange
or wrong). The solution moves are mapped the same way and replayed again. The book's texts, numbering and order are not
used: the site shows its own goal and theme names.

The opponent's move before the position (the lichess convention every puzzle of the site follows: FEN is the position
before the opponent's move, the first move in Moves is his): the course gives the position itself, so a legal quiet
move of the opponent leading to it is put in front (``setup_move``: no capture, so no piece is invented; the same
position, side to move, castling and en passant square after it). The endgame generator does the same with a king
retreat.

Output: the columns of the lichess export (PuzzleId, FEN, Moves, Rating, RatingDeviation, Popularity, NbPlays, Themes),
loaded by scripts/import_puzzles.py with source BOOK_SOURCE.
- PuzzleId: b<number><w|b> (the side to move in the course), then a, b... for further tasks on the same diagram.
- Rating: a difficulty estimate - the book's base plus EXTRA_MOVE_RATING per solver move after the first;
  RatingDeviation UNRATED_DEVIATION says it was never measured on players; Popularity and NbPlays 0.
- Themes: "book:<code>" first (the book; puzzles of a book are ordered by rating, then id), then registry codes as
  "regence:<code>" - the lesson's technique, the mate length, "equality" for a task to hold the draw.
Deterministic; no network, no engine.

    python -m scripts.dev.build_book_puzzles <course.pgn> [--output data/puzzles/books.csv.gz]
"""

import argparse
import csv
import gzip
import io
import pathlib
import re
from dataclasses import dataclass

import chess
import chess.pgn

OUTPUT = pathlib.Path("data/puzzles/books.csv.gz")
# A composition published before this year is in the public domain and is taken as it is (see the module).
PUBLIC_DOMAIN_YEAR = 1926
# Difficulty added for every solver move after the first.
EXTRA_MOVE_RATING = 50
COLUMNS = ("PuzzleId", "FEN", "Moves", "Rating", "RatingDeviation", "Popularity", "NbPlays", "Themes")
BOOK_TAG = "book:"  # the Themes tag naming a puzzle's book, read by src/services/puzzle_books.py
# The rating deviation of a book puzzle: its rating is an estimate, never measured on players.
UNRATED_DEVIATION = 350
# The mate-length themes of the registry by the number of solver moves (longer mates count as mate_in_5).
MATE_THEMES = {1: "mate_in_1", 2: "mate_in_2", 3: "mate_in_3", 4: "mate_in_4"}
# Diagram numbers whose task is to hold the draw (the course says so in the task's text).
DRAW_TASKS = frozenset((
    882, 886, 887, 1666, 1667, 1668, 1673, 1682, 1686, 1689, 1690, 1699, 1700, 1701, 1704, 1705, 1709, 1710, 1717, 1718,
    1720, 1722, 1724, 1725, 1726, 1727, 1728, 1744, 1745, 1756, 1763, 1766, 1767, 1768, 1771, 1772, 1773, 1778, 1779,
    1783, 1788, 1789, 1790, 1815, 1818, 1825, 1827, 1828, 1829, 1841, 1842, 1935,
))


@dataclass(frozen=True)
class Book:
    """One puzzle book: its code (i18n key puzzles.books.<code>), base difficulty and diagram-number ranges."""

    code: str
    rating: int
    ranges: tuple[tuple[int, int], ...]
    # A mate book: the number of solver moves of its mates (0 - not a mate book).
    mate: int = 0


BOOKS: tuple[Book, ...] = (
    Book("mate_in_1", 800, ((277, 294), (307, 366), (709, 732)), mate=1),
    Book("attack_and_defence", 900, ((439, 600),)),
    Book("pawn_promotion", 1100, ((175, 180), (859, 870), (1507, 1518))),
    Book("double_attack", 1100, ((613, 708),)),
    Book("mate_threat", 1200, ((745, 792),)),
    Book("opening_traps", 1300, ((1027, 1056), (1850, 1872))),
    Book("mate_in_2", 1500, ((793, 852), (877, 1020), (1885, 1890)), mate=2),
    Book("tactical_methods", 1500, ((1183, 1506),)),
    Book("stalemate_rescue", 1600, ((1519, 1530),)),
    Book("masters_moves", 1600, ((373, 432), (1063, 1182), (1941, 2000))),
    Book("endgame", 1700, ((1663, 1842),)),
    Book("masters_combinations", 1800, ((1531, 1650),)),
    Book("masterpieces", 2000, ((1930, 1940),)),
)

# Registry themes (src/services/themes.py) by diagram-number range: the course lesson's technique.
RANGE_THEMES: tuple[tuple[int, int, str], ...] = (
    (175, 180, "promotion"), (613, 636, "fork"), (643, 654, "skewer"), (661, 672, "discovered_attack"),
    (679, 690, "double_attack"), (697, 708, "defensive_move"), (823, 834, "zugzwang"), (859, 870, "pawn_breakthrough"),
    (1027, 1032, "early_queen"), (1033, 1044, "opening_trap"), (1045, 1050, "f7_f2_attack"), (1051, 1056, "opening_trap"),
    (1183, 1206, "sacrifice"), (1207, 1266, "double_attack"), (1267, 1290, "clearance"), (1291, 1326, "decoy"),
    (1327, 1374, "deflection"), (1375, 1386, "pin"), (1387, 1410, "remove_defender"), (1411, 1422, "interference"),
    (1423, 1434, "decoy"), (1435, 1446, "intermezzo"), (1483, 1494, "seventh_rank"), (1495, 1506, "kingside_attack"),
    (1507, 1518, "promotion"), (1519, 1530, "save_by_stalemate"), (1531, 1650, "combination"),
    (1930, 1940, "long_calculation"),
)


def book_for(number: int) -> Book | None:
    """The book a diagram number belongs to, or None for an exercise that is not a puzzle."""
    for book in BOOKS:
        if any(low <= number <= high for low, high in book.ranges):
            return book
    return None


def is_free(source: str) -> bool:
    """A real game ("A - B, year") or a composition published before PUBLIC_DOMAIN_YEAR: taken as it is."""
    if re.search(r"\s[-—–]\s", source):
        return True
    year = re.search(r"\b(1[5-9]\d\d|20\d\d)\b", source)
    return year is not None and int(year.group()) < PUBLIC_DOMAIN_YEAR


def _square_map(square: chess.Square, horizontal: bool) -> chess.Square:
    """Where a square goes when the board is mirrored top to bottom (and left to right)."""
    mapped = chess.square_mirror(square)
    return chess.square(7 - chess.square_file(mapped), chess.square_rank(mapped)) if horizontal else mapped


def adapt(board: chess.Board, moves: list[chess.Move]) -> tuple[chess.Board, list[chess.Move]]:
    """The position with colours swapped and mirrored (see the module), with its solution mapped the same way."""
    mirrored = board.mirror()
    horizontal = not mirrored.castling_rights and not any(
        mirrored.king(color) == home for color, home in ((chess.WHITE, chess.E1), (chess.BLACK, chess.E8)))
    if horizontal:
        mirrored = mirrored.transform(chess.flip_horizontal)
    mapped = [chess.Move(_square_map(move.from_square, horizontal), _square_map(move.to_square, horizontal),
                         promotion=move.promotion) for move in moves]
    return mirrored, mapped


def setup_move(start: chess.Board) -> tuple[chess.Board, chess.Move] | None:
    """
    A position before ``start`` and the opponent's quiet move that leads to it (see the module), or None when there is
    none. Candidates in a fixed order - pieces before the king, the king before pawns, squares in index order - so the
    choice is deterministic; the first whose result matches ``start`` in everything but the move counters is taken.
    """
    mover = not start.turn
    target = start.fen().split()[:4]
    order = {chess.KNIGHT: 0, chess.BISHOP: 0, chess.ROOK: 0, chess.QUEEN: 0, chess.KING: 1, chess.PAWN: 2}
    pieces = sorted(((square, start.piece_at(square)) for square in chess.SquareSet(start.occupied_co[mover])),
                    key=lambda item: (order[item[1].piece_type], item[0]))  # type: ignore[union-attr]
    for square, piece in pieces:
        assert piece is not None
        for origin in chess.SQUARES:
            if start.piece_at(origin) is not None:
                continue
            before = start.copy(stack=False)
            before.remove_piece_at(square)
            before.set_piece_at(origin, piece)
            before.turn = mover
            before.ep_square = None
            move = chess.Move(origin, square)
            if not before.is_valid() or move not in before.legal_moves or before.is_capture(move):
                continue
            after = before.copy(stack=False)
            after.push(move)
            if after.fen().split()[:4] == target:
                return before, move
    return None


def replay(board: chess.Board, moves: list[chess.Move]) -> chess.Board | None:
    """The position after the line, or None when a move is illegal."""
    board = board.copy()
    for move in moves:
        if move not in board.legal_moves:
            return None
        board.push(move)
    return board


def mating_moves(board: chess.Board) -> list[chess.Move]:
    """The moves that mate at once, in UCI order."""
    found = []
    for move in sorted(board.legal_moves, key=chess.Move.uci):
        board.push(move)
        if board.is_checkmate():
            found.append(move)
        board.pop()
    return found


def complete_mate_in_2(board: chess.Board, key: chess.Move) -> list[chess.Move] | None:
    """
    The full line of a mate in two given only its key (the course prints the key alone): the key must leave every reply
    a mate in one, else None (a misread key or a second solution). The line takes the most exact defence - the one
    leaving the fewest mating moves, then UCI order - and its first mate; the trainer accepts any mate as the last move.
    """
    if key not in board.legal_moves:
        return None
    board = board.copy()
    board.push(key)
    if board.is_game_over():
        return None
    best: tuple[int, str, chess.Move, chess.Move] | None = None
    for reply in board.legal_moves:
        board.push(reply)
        mates = mating_moves(board)
        board.pop()
        if not mates:
            return None
        candidate = (len(mates), reply.uci(), reply, mates[0])
        if best is None or candidate[:2] < best[:2]:
            best = candidate
    assert best is not None   # not game over, so there is a reply
    return [key, best[2], best[3]]


def themes_for(number: int, moves: list[chess.Move], end: chess.Board) -> list[str]:
    """Registry theme codes of a puzzle: its lesson's technique, the mate's length, "equality" for a drawing task."""
    codes = [code for low, high, code in RANGE_THEMES if low <= number <= high]
    if end.is_checkmate():
        codes.append(MATE_THEMES.get((len(moves) + 1) // 2, "mate_in_5"))
    if number in DRAW_TASKS and "save_by_stalemate" not in codes:
        codes.append("equality")
    return codes


def rows_from(pgn_path: pathlib.Path) -> tuple[list[dict[str, str]], dict[str, int]]:
    """The puzzle rows of the course PGN and counts of what was kept and left out."""
    counts = {"kept": 0, "adapted": 0, "not_a_puzzle": 0, "no_solution": 0, "illegal": 0, "no_mate": 0,
              "no_setup": 0}
    rows: list[dict[str, str]] = []
    seen: dict[str, int] = {}
    with pgn_path.open(encoding="utf-8") as handle:
        while (game := chess.pgn.read_game(handle)) is not None:
            label = game.headers.get("White", "")
            match = re.search(r"(\d+)", label)
            book = book_for(int(match.group(1))) if match else None
            if match is None or book is None or "FEN" not in game.headers:
                counts["not_a_puzzle"] += 1
                continue
            number = int(match.group(1))
            board, moves = game.board(), list(game.mainline_moves())
            if not moves:
                counts["no_solution"] += 1
                continue
            # The id names the side to move in the course (a task given to both sides is two puzzles): adapting swaps it.
            side = "w" if board.turn == chess.WHITE else "b"
            adapted = not is_free(game.headers.get("Source", ""))
            if adapted:
                board, moves = adapt(board, moves)
            start = board.copy(stack=False)
            start.fullmove_number = 1
            end = replay(start, moves)
            if end is None:
                counts["illegal"] += 1
                continue
            if book.mate == 2 and not end.is_checkmate() and len(moves) == 1:
                completed = complete_mate_in_2(start, moves[0])
                if completed is not None:
                    moves = completed
                    end = replay(start, moves) or end
            if book.mate and not end.is_checkmate():
                counts["no_mate"] += 1
                continue
            setup = setup_move(start)
            if setup is None:
                counts["no_setup"] += 1
                continue
            before, opponent = setup
            solver_moves = (len(moves) + 1) // 2
            # Several tasks on one diagram (the course's "and if 7...Qxb5?") get a, b, ... in the file's order.
            base = f"b{number:04d}{side}"
            puzzle_id = base if base not in seen else f"{base}{chr(ord('a') + seen[base] - 1)}"
            seen[base] = seen.get(base, 0) + 1
            themes = " ".join(f"regence:{code}" for code in themes_for(number, moves, end))
            rows.append({
                "PuzzleId": puzzle_id, "FEN": before.fen(), "Moves": " ".join(m.uci() for m in [opponent, *moves]),
                "Rating": str(book.rating + EXTRA_MOVE_RATING * (solver_moves - 1)),
                "RatingDeviation": str(UNRATED_DEVIATION), "Popularity": "0", "NbPlays": "0",
                "Themes": f"{BOOK_TAG}{book.code} {themes}".strip(),
            })
            counts["kept"] += 1
            counts["adapted"] += adapted
    order = {book.code: index for index, book in enumerate(BOOKS)}
    rows.sort(key=lambda row: (order[book_of(row)], int(row["Rating"]), row["PuzzleId"]))
    return rows, counts


def book_of(row: dict[str, str]) -> str:
    """The book code of a row (its first Themes tag)."""
    return row["Themes"].split()[0].removeprefix(BOOK_TAG)


def write(rows: list[dict[str, str]], output: pathlib.Path) -> None:
    """The rows as a gzip CSV; no file name and mtime 0 in the gzip header, so the same input gives the same bytes."""
    with output.open("wb") as target, gzip.GzipFile(filename="", mode="wb", fileobj=target, mtime=0) as raw, \
            io.TextIOWrapper(raw, encoding="utf-8", newline="") as text:
        writer = csv.DictWriter(text, fieldnames=COLUMNS, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def main() -> None:
    """Builds the file and prints what was kept."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[1])
    parser.add_argument("pgn", type=pathlib.Path)
    parser.add_argument("--output", type=pathlib.Path, default=OUTPUT)
    args = parser.parse_args()
    rows, counts = rows_from(args.pgn)
    write(rows, args.output)
    per_book = {book.code: sum(book_of(row) == book.code for row in rows) for book in BOOKS}
    print(counts, per_book)


if __name__ == "__main__":
    main()
