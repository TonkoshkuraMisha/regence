"""
The puzzle books (task 48.45, owner request of 30.12.2026): the positions of a printed chess course, solved book by book
in the course's order of difficulty. A book is a code of BOOK_CODES (its name and description are the client's
puzzleBooks.books.<code> keys); its puzzles are those of source BOOK_SOURCE whose source_tags start with the tag
"book:<code>", in order of rating, then id - the order scripts/dev/build_book_puzzles.py gives them.

A book puzzle is solved by the ordinary /puzzles/{id}/move but, like the mate course, does not change the solver's rating
(its rating is an estimate, and a book is meant to be gone through and repeated); the attempt is recorded in
puzzle_attempts, and a book's progress is the number of its puzzles the player has solved at least once. The same
puzzles also join the themed pool through their registry themes.

Data: the puzzles and puzzle_attempts tables (loaded by scripts/import_puzzles.py from data/puzzles/books.csv.gz); no
tables or cache of its own - a book is at most a few hundred rows found through the (source, source_id) index. Routes
are in src/api/puzzles.py.
"""

from collections import defaultdict

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from src.core.types import JsonObject
from src.models.puzzle import Puzzle, PuzzleAttempt
from src.models.user import User
from src.services import puzzles as puzzles_service
from src.services.puzzle_import import BOOK_SOURCE

# The books in display order (from the first steps to the masters); scripts/dev/build_book_puzzles.py builds the same
# codes (tests/test_puzzle_books.py checks it).
BOOK_CODES: tuple[str, ...] = (
    "mate_in_1", "attack_and_defence", "pawn_promotion", "double_attack", "mate_threat", "opening_traps", "mate_in_2",
    "tactical_methods", "stalemate_rescue", "masters_moves", "endgame", "masters_combinations", "masterpieces",
)
BOOK_TAG = "book:"  # the first source_tags tag of a book puzzle: "book:<code>"
COURSE_PREFIX = "book:"  # PuzzleSession.course of a book puzzle: "book:<code>" (any course is unrated)


def book_of(source_tags: str) -> str | None:
    """The book code a puzzle's source tags name, or None."""
    first = source_tags.split(maxsplit=1)[0] if source_tags else ""
    return first.removeprefix(BOOK_TAG) if first.startswith(BOOK_TAG) else None


async def book_ids(db: AsyncSession) -> dict[str, list[int]]:
    """The puzzle ids of every book in book order (one read of the book puzzles, a few thousand short rows)."""
    rows = (await db.execute(
        select(Puzzle.id, Puzzle.source_tags).where(Puzzle.source == BOOK_SOURCE).order_by(Puzzle.rating, Puzzle.id)
    )).all()
    books: dict[str, list[int]] = defaultdict(list)
    for puzzle_id, tags in rows:
        code = book_of(tags)
        if code in BOOK_CODES:
            books[code].append(puzzle_id)
    return books


async def solved_ids(db: AsyncSession, user: User) -> set[int]:
    """The book puzzles the player has solved at least once."""
    rows = await db.execute(
        select(PuzzleAttempt.puzzle_id).join(Puzzle, Puzzle.id == PuzzleAttempt.puzzle_id)
        .where(PuzzleAttempt.user_id == user.id, PuzzleAttempt.solved.is_(True), Puzzle.source == BOOK_SOURCE)
        .distinct()
    )
    return set(rows.scalars())


def first_unsolved(ids: list[int], solved: set[int]) -> int | None:
    """The index of the book's first puzzle the player has not solved, or None when all are solved."""
    return next((index for index, puzzle_id in enumerate(ids) if puzzle_id not in solved), None)


async def overview(db: AsyncSession, user: User) -> JsonObject:
    """
    The books in order, each with its size, how many of its puzzles the player solved and where to go on (the first
    unsolved puzzle; None when the book is done). A book without puzzles (not loaded yet) has total 0.
    """
    books = await book_ids(db)
    solved = await solved_ids(db, user)
    return {"books": [
        {"code": code, "total": len(ids := books.get(code, [])), "solved": sum(pid in solved for pid in ids),
         "next": first_unsolved(ids, solved)}
        for code in BOOK_CODES
    ]}


async def start_task(db: AsyncSession, user: User, code: str, index: int) -> tuple[Puzzle, int, bool]:
    """
    Opens the index-th puzzle of a book: the puzzle, the book's size and whether the player solved it before. It is solved
    by the ordinary puzzle move and does not change the rating.
    """
    if code not in BOOK_CODES:
        raise puzzles_service.PuzzleError("unknown_book", 404, book=code)
    ids = (await book_ids(db)).get(code, [])
    if not 0 <= index < len(ids):
        raise puzzles_service.PuzzleError("no_puzzles_available", 404)
    puzzle = await db.get(Puzzle, ids[index])
    if puzzle is None:  # deleted between the two reads
        raise puzzles_service.PuzzleError("no_puzzles_available", 404)
    solved_before = puzzle.id in await solved_ids(db, user)
    await puzzles_service.start(user, puzzle, course=f"{COURSE_PREFIX}{code}")
    return puzzle, len(ids), solved_before
