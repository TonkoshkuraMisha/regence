"""
The puzzle books (task 48.45): the registry matches the build script, a book's puzzles come in book order, the overview
counts each book and the player's progress, a book puzzle is solved through the ordinary move route without a rating
change, and the refusals (unknown book, index outside the book, a guest).
"""

from scripts.dev import build_book_puzzles as build
from src.models.puzzle import Puzzle
from src.services import puzzle_books
from src.services.puzzle_import import BOOK_SOURCE, import_rows

API = "/api/v1/puzzles/books"
# Black's setup move ...Kg8-f8, then White mates on the back rank with Rd1-d8.
FEN = "6k1/5ppp/8/8/8/8/5PPP/3R2K1 b - - 0 1"


def _row(puzzle_id: str, book: str, rating: int) -> dict:
    return {"PuzzleId": puzzle_id, "FEN": FEN, "Moves": "g8f8 d1d8", "Rating": str(rating), "RatingDeviation": "350",
            "Popularity": "0", "NbPlays": "0", "Themes": f"book:{book} regence:mate_in_1"}


def _auth(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


async def _load(db_session) -> None:
    rows = [_row("b0003w", "mate_in_1", 900), _row("b0001w", "mate_in_1", 800), _row("b0002w", "mate_in_1", 800),
            _row("b0500w", "double_attack", 1100)]
    assert await import_rows(db_session, rows, BOOK_SOURCE) == (4, 0)


def test_the_registry_is_the_build_scripts_books_in_order():
    assert tuple(book.code for book in build.BOOKS) == puzzle_books.BOOK_CODES
    assert puzzle_books.BOOK_TAG == build.BOOK_TAG


def test_book_of_reads_only_the_first_tag():
    assert puzzle_books.book_of("book:mate_in_2 regence:mate_in_2") == "mate_in_2"
    assert puzzle_books.book_of("regence:fork book:mate_in_2") is None
    assert puzzle_books.book_of("") is None


def test_first_unsolved():
    assert puzzle_books.first_unsolved([5, 6, 7], {5}) == 1
    assert puzzle_books.first_unsolved([5, 6], {5, 6}) is None


async def test_a_book_is_in_rating_then_id_order(db_session):
    await _load(db_session)
    books = await puzzle_books.book_ids(db_session)
    sources = {pid: (await db_session.get(Puzzle, pid)).source_id for pid in books["mate_in_1"]}
    assert [sources[pid] for pid in books["mate_in_1"]] == ["b0001w", "b0002w", "b0003w"]
    assert len(books["double_attack"]) == 1 and "endgame" not in books


async def test_the_overview_counts_books_and_progress_and_a_solve_keeps_the_rating(client, db_session, token_user_1):
    await _load(db_session)
    body = client.get(API, headers=_auth(token_user_1)).json()
    assert [book["code"] for book in body["books"]] == list(puzzle_books.BOOK_CODES)
    first = body["books"][0]
    assert first == {"code": "mate_in_1", "total": 3, "solved": 0, "next": 0}
    assert next(book for book in body["books"] if book["code"] == "endgame")["total"] == 0

    task = client.get(f"{API}/mate_in_1/0", headers=_auth(token_user_1)).json()
    assert task["book"] == "mate_in_1" and task["index"] == 0 and task["total"] == 3 and not task["solved_before"]
    assert task["first_move"] == "g8f8" and task["color"] == "white"
    done = client.post(f"/api/v1/puzzles/{task['id']}/move", json={"move": "d1d8"}, headers=_auth(token_user_1)).json()
    assert done["done"] and done["result"]["solved"]
    assert done["result"]["rating_after"] == done["result"]["rating_before"]

    first = client.get(API, headers=_auth(token_user_1)).json()["books"][0]
    assert first == {"code": "mate_in_1", "total": 3, "solved": 1, "next": 1}
    again = client.get(f"{API}/mate_in_1/0", headers=_auth(token_user_1)).json()
    assert again["solved_before"]


async def test_refusals(client, db_session, token_user_1):
    await _load(db_session)
    unknown = client.get(f"{API}/no_such_book/0", headers=_auth(token_user_1))
    assert unknown.status_code == 404 and unknown.json()["detail"]["code"] == "unknown_book"
    outside = client.get(f"{API}/mate_in_1/3", headers=_auth(token_user_1))
    assert outside.status_code == 404 and outside.json()["detail"]["code"] == "no_puzzles_available"
    assert client.get(f"{API}/mate_in_1/-1", headers=_auth(token_user_1)).status_code == 404
    assert client.get(API).status_code == 401
