"""
Which positions an engine request asks about (task 48.37, owner decision of 26.12.2026): the server refuses engine help
for the current position of a correspondence game (or a simul board) the player is playing, and leaves every other
position open - the least ban that closes the obvious hole, a move of one's own game read off an engine in another tab.

Pure rules, no database or network (src/api/fair_play.py reads the player's games and calls these):
* position_key - the placement of the pieces. The side to move, the castling rights, the en passant square and the
  move counters do not count: a request that changes only one of them asks the engine about the same position (the
  independent review of 48.37 found such a request passing a stricter key).
* book_position_keys - the opening book: the start and every position along every line of the openings table
  (src/services/openings.py). A game standing in one of them locks nothing (task 39.193, owner decision 27.12.2026):
  a new correspondence game or simul board waits days at the start, and the ordinary openings are shared by countless
  games, so locking them took the bot's first move, the opening explorer and every engine route from the player
  everywhere - while what the engine says about them is in any opening reference. Off the book a game's exact
  placement is hardly shared by another position.
* positions_match - whether a request's body asks about one of the player's positions off the book (CPU work: run in a
  thread).
* POSITIONS_OF_ROUTE - for each engine route, keyed by its path template, how to read from the request's JSON body the
  position(s) the engine would work on: a FEN, moves from the standard start, moves from a start FEN, or a Fischer
  setup with moves (where the bot moves after the player's move too). A new engine route gets an entry here; a route
  with no entry is not checked by position. The routes that take whole games (WHOLE_GAME_ROUTES) are checked by the
  games themselves instead: an import of PGN or of one's games from another site, and the review of an imported game,
  refuse a game whose main line passes the player's off-book position (game_meets, task 39.194 - pasting one's own
  correspondence moves got the engine's review of its current position); the analysis of a finished Fischer game is
  no correspondence game in progress. A body that does not read gives no position: the route's own validation then
  answers it.
* locked_keys / game_meets - the player's positions that lock (off the book) and whether a PGN game passes one.

Accepted limits (owner's choice of the least ban, 26.12.2026): a request without a token is not checked - a
correspondence game, unlike a live one, has no address the guard could tie a guest to; and the positions after a
candidate move are open, as any other position is.
"""

from __future__ import annotations

import json
import threading
from collections.abc import Callable, Iterable

import chess
import chess.pgn
from pydantic import TypeAdapter, ValidationError
from starlette.routing import compile_path

from src.core.types import JsonObject
from src.services import chess960 as c960
from src.services import openings
from src.services.analysis_service import _replay_moves
from src.services.game_engine import board_from_fen, board_from_start_fen

API = "/api/v1"
# The refusal of engine help for the player's correspondence position, on the guarded routes (src/api/fair_play.py) and
# on the imports that take whole games (src/services/game_import.py).
LOCKED_CODE = "engine_locked_correspondence"
# The longest move list the guard replays: the largest a guarded route accepts (the analysis position's moves, 1000). The
# guard runs before FastAPI reports body errors, so the routes' own limits do not protect its replay; a longer list
# reads as no position, and the route then refuses the body itself (cold audit 27.12, task 39.201; the bound is kept
# against every guarded route's model by tests/test_engine_position_guard.py).
MAX_GUARD_MOVES = 1000


def position_key(board: chess.Board) -> str:
    """The position the guard compares: the placement of the pieces (see the module description)."""
    return board.board_fen()


# The openings table's lines as a tree of their moves: each move leads to the lines that continue it.
type _LineTree = dict[str, _LineTree]


_book: frozenset[str] | None = None
# One build per process: right after a deploy many players' first engine requests arrive together, and each building the
# book in its own worker thread would hold the GIL that much longer (the independent review of 39.193).
_book_lock = threading.Lock()


def book_position_keys() -> frozenset[str]:
    """The keys of the opening book: the start and every position along every line of the openings table (7,980
    placements from 3,865 lines on 27.12.2026). Built once per process, under _book_lock; the first call is CPU work like
    the rest of the guard and runs in its worker thread (positions_match)."""
    global _book
    if _book is None:
        with _book_lock:
            if _book is None:
                _book = _build_book()
    return _book


def _build_book() -> frozenset[str]:
    """The book from a tree of the table lines' shared beginnings, so each position is replayed once (about 8,000
    moves, a few tenths of a second)."""
    tree: _LineTree = {}
    for line in openings.lines().values():
        node = tree
        for uci in line.moves:
            node = node.setdefault(uci, {})
    board = chess.Board()
    keys = {position_key(board)}

    def walk(node: _LineTree) -> None:
        for uci, child in node.items():
            board.push(chess.Move.from_uci(uci))   # the table's own lines: legal, checked by its build and its tests
            keys.add(position_key(board))
            walk(child)
            board.pop()

    walk(tree)
    return frozenset(keys)


def key_of_fen(fen: str) -> str | None:
    """The key of a stored FEN; None for one that does not read."""
    try:
        return position_key(board_from_fen(fen))
    except ValueError:
        return None


def _strings(value: object) -> list[str]:
    """A list of strings from the body, or nothing: anything else - or a list longer than MAX_GUARD_MOVES - does not read."""
    if isinstance(value, list) and len(value) <= MAX_GUARD_MOVES and all(isinstance(item, str) for item in value):
        return value
    raise ValueError("not a list of moves")


def _fen(body: JsonObject) -> list[chess.Board]:
    fen = body.get("fen")
    if not isinstance(fen, str):
        return []
    return [board_from_fen(fen)]


def _moves_from_start(body: JsonObject) -> list[chess.Board]:
    board = chess.Board()
    for uci in _strings(body.get("moves", [])):
        board.push_uci(uci)
    return [board]


def _moves_from_start_fen(body: JsonObject) -> list[chess.Board]:
    start = body.get("start_fen")
    board = board_from_start_fen(start if isinstance(start, str) else None)
    _replay_moves(board, _strings(body.get("moves", [])))   # SAN or UCI; the route evaluates where the readable moves end
    return [board]


# The setup number read as the routes' model reads it (pydantic's lax int: "518" and 518.0 are 518): reading only true
# ints let {"number": "518", ...} - the standard setup - past the guard to the bot's engine (cold audit 27.12, 39.194).
_SETUP_NUMBER = TypeAdapter(int)


def _fischer(body: JsonObject) -> list[chess.Board]:
    try:
        number = _SETUP_NUMBER.validate_python(body.get("number"))
    except ValidationError:
        return []
    game = c960.replay(number, _strings(body.get("moves", [])))
    boards = [game.board.copy()]
    move = body.get("move")
    if isinstance(move, str):   # the player's move, after which the bot answers
        game.board.push_uci(move)
        boards.append(game.board)
    return boards


# The engine routes that work on one position (or a few), by path template, and how to read them. Kept beside the
# guarded routes by tests/test_engine_position_guard.py: every route guarded by forbid_engine_help_during_game has an
# entry here or is named in WHOLE_GAME_ROUTES.
POSITIONS_OF_ROUTE: dict[str, Callable[[JsonObject], list[chess.Board]]] = {
    f"{API}/analysis/position": _moves_from_start_fen,
    f"{API}/analysis/tablebase": _fen,
    f"{API}/analysis/find-mate": _fen,
    f"{API}/analysis/opening-explorer": _moves_from_start,
    f"{API}/analysis/chess960-explorer": _fischer,
    f"{API}/analysis/advice": _fen,
    f"{API}/analysis/hint": _fen,
    f"{API}/analysis/check-move": _fen,
    f"{API}/bots/move": _fen,
    f"{API}/bots/custom-move": _fen,
    f"{API}/bots/draw-offer": _fen,
    f"{API}/chess960/move": _fischer,
    f"{API}/chess960/bot-move": _fischer,
    f"{API}/repertoires/{{repertoire_id}}/opponent": _moves_from_start,
}

# Guarded routes that take whole games, not a position of a game in progress (see the module description).
WHOLE_GAME_ROUTES = frozenset({
    f"{API}/chess960/archive/{{game_id}}/analysis",
    f"{API}/imports/fetch",
    f"{API}/imports/pgn",
    f"{API}/imports/games/{{imported_id}}/analysis",
})


# Each template's pattern: a request is matched by its own path, because the route FastAPI records for it carries only the
# path inside its router (/move is both a bot route and a Fischer one).
_PATTERNS = [(compile_path(template)[0], template) for template in POSITIONS_OF_ROUTE]


def route_of(path: str) -> str | None:
    """The template of POSITIONS_OF_ROUTE a request path belongs to; None for any other path."""
    return next((template for pattern, template in _PATTERNS if pattern.match(path)), None)


def request_position_keys(route: str, body: object) -> set[str]:
    """The keys of the positions an engine request on `route` works on; empty when the route has none or the body
    does not read (CPU work - up to MAX_GUARD_MOVES moves replayed: the caller runs it in a worker thread)."""
    read = POSITIONS_OF_ROUTE.get(route)
    if read is None or not isinstance(body, dict):
        return set()
    try:
        boards: Iterable[chess.Board] = read(body)
        return {position_key(board) for board in boards}
    except (ValueError, TypeError, AssertionError):   # DomainValueError and python-chess's move errors are ValueErrors
        return set()


def locked_keys(playing_fens: Iterable[str]) -> frozenset[str]:
    """The keys of the player's positions that lock: their games' stored FENs off the book (a book position locks
    nothing, task 39.193). The first call builds the book: CPU work, run in a worker thread."""
    return frozenset(key for key in (key_of_fen(fen) for fen in playing_fens) if key is not None) - book_position_keys()


def game_meets(game: chess.pgn.Game, locked: frozenset[str]) -> bool:
    """Whether a position of a PGN game's main line - from its own start, a Fischer setup or a FEN header too - is one
    of `locked` (task 39.194). CPU work, at most MAX_GUARD_MOVES moves: run in a worker thread."""
    if not locked:
        return False
    board = game.board()
    if position_key(board) in locked:
        return True
    for ply, move in enumerate(game.mainline_moves()):
        if ply >= MAX_GUARD_MOVES:
            break
        board.push(move)
        if position_key(board) in locked:
            return True
    return False


def positions_match(route: str, raw_body: bytes, playing_fens: Iterable[str]) -> bool:
    """Whether the request body on `route` asks about one of the player's positions (their games' stored FENs) that is
    off the book (book_position_keys: a game in a book position locks nothing). A body that is not JSON matches nothing:
    the route's own validation answers it."""
    try:
        body = json.loads(raw_body or b"null")
    except ValueError:
        return False
    playing = locked_keys(playing_fens)
    if not playing:
        return False
    return bool(playing & request_position_keys(route, body))
