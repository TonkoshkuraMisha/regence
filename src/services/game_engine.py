# --- FILE: src/services/game_engine.py ---
"""
Chess rules for games: move validation, the game result, starting positions, PGN writing. All on python-chess,
without an engine.

* legal_move -- a player's UCI move accepted only if it is exactly one of the position's legal moves: one function for
  every place that takes a move from a player (games, correspondence, puzzles, trainers, repertoire). python-chess's own
  parsing would also take "king takes rook" castling in ordinary chess and the null move 0000 - both are refused here.
* process_move -- whether a move is legal in the position; the new position, the move record and, if the game ended, its
  result.
* terminal_outcome -- mate, stalemate, insufficient material, threefold repetition and the 50-move rule; draws
  by repetition and by 50 moves are awarded automatically, without a claim, but only when the position has already arisen on
  the board.
  Repetition cannot be checked from a single position, so restore_board replays the game from the PGN.
  The replay grows with the game and runs on the event loop for every move (task 39.47: ~1.5 ms at 131 half-moves), so
  process_move keeps the board after each move in a small per-process cache (BoardCache) keyed by the start position,
  the move list and the position: the next move of the game copies it (~0.2 ms) instead of replaying; a miss (another
  worker, a restart, an evicted game) replays as before.
* flag_outcome -- time ran out: a loss, except when the opponent cannot deliver mate by any
  sequence of moves -- then a draw (FIDE rule 6.9).
* A starting position of a game with odds or from a custom position is checked for validity by the rules
  (board_from_start_fen); Fischer chess is stored in Shredder-FEN -- the record shows the variant (is_chess960_fen).
* normalize_pgn_text -- a game in canonical form so that extra blank lines do not break reading.
* normalize_result -- a result from a foreign PGN is mapped to one of GAME_RESULTS.

The module takes no data from the DB, Redis or settings: everything comes from arguments (the board cache holds only
boards this process built from them; process_move itself is called only by game_state). Called by src/api/bots.py,
websockets.py and
analysis.py; the services game_state, matchmaker, analysis_service, library, game_import, mate_finder, move_check, odds,
personal_puzzles; the game and imported_game models (the GAME_RESULTS set of results) and src/db/seed.py.
"""

import io
import logging
import re
from collections import OrderedDict
from typing import Any

import chess
import chess.pgn

from src.core.errors import DomainValueError
from src.models.game_outcome import GameResult, Termination

logger = logging.getLogger(__name__)

# The ordinary initial setup; the empty value and a start_fen equal to it also return it.
STARTING_FEN = "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1"


class InvalidStartPositionError(DomainValueError):
    """The starting position cannot be parsed or is impossible by the rules."""


def board_from_start_fen(start_fen: str | None) -> chess.Board:
    """
    A board for a game or analysis from a given starting position (None -- the ordinary setup).

    Not only the FEN syntax is checked but the position itself: chess.Board also accepts impossible ones
    (no king, kings adjacent, the side that has just moved is in check) -- the engine may
    crash on such, and a "game" from them makes no sense.
    """
    if start_fen is None or not start_fen.strip() or start_fen.strip() == STARTING_FEN:
        return chess.Board()
    try:
        clean = start_fen.strip()
        # A Fischer start (Shredder-FEN) needs the 960 board: castling is king-takes-rook, and moves_uci replays it.
        board = chess.Board(clean, chess960=is_chess960_fen(clean))
    except ValueError:
        raise InvalidStartPositionError("invalid_fen") from None
    if not board.is_valid():
        raise InvalidStartPositionError("invalid_position")
    return board


# File letters in the castling field of the FEN -- a sign of Shredder-FEN, that is, a Fischer game.
_CHESS960_CASTLING = set("ABCDEFGHabcdefgh")
# The value of the PGN Variant header of a Fischer game, and the whole header line as an exported PGN writes it.
CHESS960_VARIANT = "Chess960"
CHESS960_HEADER = f'[Variant "{CHESS960_VARIANT}"]'


def is_chess960_fen(fen: str | None) -> bool:
    """
    A Fischer game position (21.3): castling rights are written with file letters (Shredder-FEN, "HAha"). Chess960 games
    store positions only this way -- ordinary chess never has such a record, so the FEN shows which rules
    the game follows.
    """
    parts = (fen or "").split()
    return len(parts) > 2 and any(c in _CHESS960_CASTLING for c in parts[2])


def game_variant(fen: str | None, pgn: str | None = "") -> str:
    """The variant of a running game for the client: "chess960" (by the PGN header or Shredder-FEN) or "standard"."""
    return "chess960" if CHESS960_HEADER in (pgn or "") or is_chess960_fen(fen) else "standard"


def starting_side(fen: str | None) -> str:
    """
    Who moves first in a game from this start position: "white" or "black" (the side-to-move field of the FEN; the
    standard start - White). A game is created and its state initialised by it (task 42.1): the "two moves in a row" odds
    given by Black start with Black to move, and a game that said White had Black's moves refused and White's illegal.
    """
    return "black" if fen and len(fen.split()) > 1 and fen.split()[1] == "b" else "white"


def captured_piece(board: chess.Board, move: chess.Move) -> chess.Piece | None:
    """
    The piece a move takes, None for a quiet move or castling. En passant takes a pawn that is not on the target square:
    reading the target square gave "nothing taken", so the mentor and the drills counted the capture as 0 (task 45.18).
    """
    if board.is_en_passant(move):
        return chess.Piece(chess.PAWN, not board.turn)
    return board.piece_at(move.to_square) if board.is_capture(move) else None


def legal_move(board: chess.Board, uci: str) -> chess.Move | None:
    """
    The player's move uci if it is exactly one of the legal moves of the position, as the rules library writes them
    (ordinary castling e1g1, Fischer castling king-takes-rook); None otherwise. Nothing is reinterpreted: SAN (task 35.9),
    the null move 0000 and castling in the other variant's notation are refused, so a stored move is always canonical.
    """
    try:
        move = chess.Move.from_uci(uci)
    except ValueError:
        return None
    # Compared with the generated moves, not with "move in board.legal_moves": that check normalises castling notation.
    return move if move in set(board.generate_legal_moves()) else None


def board_from_fen(fen: str, chess960: bool = False) -> chess.Board:
    """A board from a game FEN: in 960 mode if so stated or if the FEN is written in the 960 way."""
    return chess.Board(fen, chess960=chess960 or is_chess960_fen(fen))


def fen_of(board: chess.Board) -> str:
    """The FEN for storage: for a 960 game -- Shredder-FEN (see is_chess960_fen)."""
    return board.fen(shredder=True) if board.chess960 else board.fen()


def validate_start_fen(start_fen: str | None) -> str:
    """
    Canonical record of a starting position: STARTING_FEN for the empty value, otherwise the FEN after
    validation. InvalidStartPositionError (a ValueError) -- for an unparsable or impossible position.
    """
    return fen_of(board_from_start_fen(start_fen))  # a Fischer start keeps its Shredder-FEN (is_chess960_fen)


def is_standard_start(board: chess.Board) -> bool:
    """
    A game started from the ordinary setup (the board has no moves and the position is the starting one). A Fischer
    game never is, even from setup No. 518: its castling is king takes rook, which a standard board refuses (task 48.35).
    """
    return not board.chess960 and board.root().fen() == STARTING_FEN


# Game results stored by the database (the CHECK on games, imported_games, library_games, arena_games): White wins,
# Black wins, a draw, "unfinished / unknown".
GAME_RESULTS = (GameResult.WHITE_WINS, GameResult.BLACK_WINS, GameResult.DRAW, "*")
# Other ways a result is written in foreign PGNs -- mapped to the standard.
_RESULT_ALIASES = {
    "½-½": GameResult.DRAW, "1/2": GameResult.DRAW, "0.5-0.5": GameResult.DRAW, "=": GameResult.DRAW,
    "1:0": GameResult.WHITE_WINS, "0:1": GameResult.BLACK_WINS, "1–0": GameResult.WHITE_WINS, "0–1": GameResult.BLACK_WINS,
}


def normalize_result(tag: str | None) -> str:
    """
    A result from the Result header of a foreign PGN -- as one of GAME_RESULTS: known spellings (1/2-1/2, 1:0, a dash instead
    of
    a hyphen) are mapped to the standard, everything else (empty, "?", junk) -- "*". Used by the library import
    (library.py), the import from sites (game_import.py) and the archive loader (src/db/seed.py).
    """
    value = (tag or "").strip()
    if value in GAME_RESULTS:
        return value
    return _RESULT_ALIASES.get(value, "*")


# Any line break, including the doubled "\\r\\r\\n" from Windows text mode.
_LINE_BREAK_RE = re.compile(r"\r+\n|\r")


def normalize_pgn_text(pgn_text: str) -> str:
    """
    One game in canonical form: headers in a row, one blank line, moves without blank lines.

    By the PGN standard a blank line ends a game. Files saved on Windows in text mode
    on top of already Windows line breaks get "\\r\\r\\n" -- after parsing that is a blank line after
    each line, and python-chess sees a game of one header with no moves (analysis "at 100 %" of an empty
    game). The frontend (chess.js) tolerates such lines, so the game looked normal at that.
    """
    lines = [line.strip() for line in _LINE_BREAK_RE.sub("\n", pgn_text.lstrip("﻿")).split("\n")]
    headers: list[str] = []
    i = 0
    while i < len(lines) and (not lines[i] or lines[i].startswith("[")):
        if lines[i]:
            headers.append(lines[i])
        i += 1
    movetext = "\n".join(line for line in lines[i:] if line)
    if not headers:
        return movetext
    return "\n".join(headers) + "\n\n" + movetext + "\n"


def read_pgn_game(pgn_text: str) -> chess.pgn.Game | None:
    """chess.pgn.read_game for one saved game, resistant to extra blank lines."""
    return chess.pgn.read_game(io.StringIO(normalize_pgn_text(pgn_text)))


def start_fen_of(pgn_text: str | None) -> str | None:
    """
    The starting position of a game from the FEN header of its PGN (a game from a position: odds, Fischer); without the
    header -- None.
    """
    game = read_pgn_game(pgn_text or "")
    return game.headers.get("FEN") if game is not None else None


def _replay_pgn_document(pgn_text: str) -> chess.Board | None:
    """The board at the end of a PGN document with headers (including SetUp/FEN) -- with the move history."""
    game = read_pgn_game(pgn_text)
    if game is None or game.errors:
        return None
    return game.end().board()


def _pgn_start_fen(movetext: str) -> str | None:
    """The [FEN "..."] header of a PGN document, if any (a game from a position)."""
    match = re.search(r'\[FEN "([^"]+)"\]', movetext)
    return match.group(1) if match else None


def restore_board(fen: str, pgn_movetext: str = "", start_fen: str | None = None,
                  moves_uci: str | None = None) -> chess.Board:
    """
    Restores the board together with the move history.

    The history is needed for the position repetition rules (threefold / fivefold), which
    cannot be checked from a single FEN. The primary source is the game's UCI move list (task 35.3: the Redis state keeps
    it as moves_uci), replayed from the start position (start_fen, the PGN's FEN header or the ordinary setup). Older
    states without the list replay the PGN string ("1. e4 e5 2. Nf3 ..."); a full PGN document (headers, with or without
    a FEN header - a finished game's row keeps the whole document) is parsed whole. If nothing leads to the given FEN,
    the board from the FEN without history is used and the loss of the history is logged as an error: repetitions can no
    longer be detected in that game.
    """
    safe_fen = fen.strip() if fen and fen.strip() else STARTING_FEN
    movetext = (pgn_movetext or "").strip()

    if moves_uci and moves_uci.strip():
        try:
            board = board_from_start_fen(start_fen or _pgn_start_fen(movetext))
            for uci in moves_uci.split():
                board.push_uci(uci)
        except ValueError as exc:
            logger.error("Cannot replay the UCI move list (%s); trying the PGN", exc)
        else:
            if fen_of(board) == safe_fen:
                return board
            logger.error("The UCI move list does not lead to the stored FEN; trying the PGN")

    chess960 = CHESS960_HEADER in movetext or is_chess960_fen(safe_fen)
    if movetext.startswith("["):   # a PGN document with headers, not a bare move string
        replayed = _replay_pgn_document(movetext)
        if replayed is not None and fen_of(replayed) == safe_fen:
            return replayed
        logger.warning("PGN document does not lead to the stored FEN, falling back to FEN-only board")
    elif movetext:
        try:
            board = board_from_start_fen(start_fen)
            for token in movetext.split():
                # Move numbers ("12.", "12...") and the result ("1-0") start with a digit, SAN never does.
                if token[0].isascii() and token[0].isdigit() or token == "*":
                    continue
                board.push_san(token)
        except ValueError as exc:
            logger.warning("Cannot replay PGN history (%s), falling back to FEN-only board", exc)
        else:
            if board.fen() == safe_fen:
                return board
            logger.warning("Replayed PGN does not match stored FEN, falling back to FEN-only board")

    if movetext or moves_uci:
        logger.error("Move history lost: the board is restored from the FEN alone, repetitions cannot be detected")
    return board_from_fen(safe_fen, chess960)


def terminal_outcome(board: chess.Board) -> tuple[str, Termination] | None:
    """
    The game result by the position on the board (with move history) or None if the game continues. The reason is a
    registry code (src/models/game_outcome.py).

    Draws by threefold repetition and the 50-move rule are automatic (owner decision 7.1), but only by the position
    that has actually arisen: board.is_game_over(claim_draw=True) would award a draw when a repetition is merely
    reachable with the next move. Fivefold repetition and the 75-move rule are always automatic and keep their own
    reasons; mate takes priority over every draw rule.
    """
    if board.is_checkmate():
        return (GameResult.BLACK_WINS if board.turn == chess.WHITE else GameResult.WHITE_WINS), Termination.CHECKMATE
    if board.is_stalemate():
        return GameResult.DRAW, Termination.STALEMATE
    if board.is_insufficient_material():
        return GameResult.DRAW, Termination.INSUFFICIENT_MATERIAL
    if board.is_seventyfive_moves():
        return GameResult.DRAW, Termination.SEVENTY_FIVE_MOVE_RULE
    if board.is_fivefold_repetition():
        return GameResult.DRAW, Termination.FIVEFOLD_REPETITION
    if board.is_fifty_moves():
        return GameResult.DRAW, Termination.FIFTY_MOVE_RULE
    if board.is_repetition(3):
        return GameResult.DRAW, Termination.THREEFOLD_REPETITION
    return None


def side_has_mating_material(board_fen: str | None, color: str) -> bool:
    """
    Whether color ("white" / "black") can in principle deliver mate by any sequence of legal moves
    (by material, taking bishop square colours into account). If the FEN cannot be parsed -- we assume it can.
    """
    try:
        board = chess.Board(board_fen or STARTING_FEN, chess960=is_chess960_fen(board_fen))
    except ValueError:
        return True
    return not board.has_insufficient_material(chess.WHITE if color == "white" else chess.BLACK)


# Termination reason for a draw on flag: the opponent has no mating material.
FLAG_DRAW_TERMINATION = Termination.TIMEOUT_VS_INSUFFICIENT_MATERIAL


def flag_outcome(board_fen: str | None, flagged_color: str) -> tuple[str, Termination]:
    """
    The game result when flagged_color has run out of time (FIDE rule 6.9).

    A loss, unless the opponent has material with which mate is impossible by any
    sequence of legal moves -- then a draw. has_insufficient_material considers
    only material (and bishop square colours) and is guaranteed not to declare a draw where mate
    is possible: for example, knight against rook is a win (a cooperative mate exists).
    Returns (result, termination).
    """
    winner = "black" if flagged_color == "white" else "white"
    if not side_has_mating_material(board_fen, winner):
        return GameResult.DRAW, FLAG_DRAW_TERMINATION
    return (GameResult.BLACK_WINS if flagged_color == "white" else GameResult.WHITE_WINS), Termination.TIMEOUT


# How many boards the per-process cache keeps (task 39.47): one per live game this worker served last, a few hundred
# plies of history each - tens of megabytes at most. The least recently used is evicted.
BOARD_CACHE_SIZE = 256


class BoardCache:
    """
    The boards after the latest moves of live games, keyed by (start FEN, UCI move list, position FEN) - the same facts
    restore_board replays from, so a hit is the board restore_board would build. Taking a board removes it: the game
    moves on and its next key is a new one, so the cache holds one board per game rather than one per half-move (a dead
    entry per ply used to crowd the live ones out). The caller owns the board it takes and may play on it; only
    process_move uses the cache, from one event loop thread, without awaits in between.
    """

    def __init__(self, size: int = BOARD_CACHE_SIZE) -> None:
        self.size = size
        self._boards: OrderedDict[tuple[str, str, str], chess.Board] = OrderedDict()

    def take(self, key: tuple[str, str, str]) -> chess.Board | None:
        """The board under key (with its move history), removed from the cache; None if it is not there."""
        return self._boards.pop(key, None)

    def __len__(self) -> int:
        return len(self._boards)

    def put(self, key: tuple[str, str, str], board: chess.Board) -> None:
        """Keeps board under key (the cache owns it from now on: the caller must not change it)."""
        self._boards[key] = board
        self._boards.move_to_end(key)
        while len(self._boards) > self.size:
            self._boards.popitem(last=False)

    def clear(self) -> None:
        self._boards.clear()


board_cache = BoardCache()


class GameEngine:
    """
    Validation and application of a move (process_move) is the only point through which a move of a game with a human gets
    into the
    position. It stores no state: the ready instance is `engine` at the end of the module.
    """
    @staticmethod
    def process_move(fen: str, move_str: str, current_pgn: str = "",
                     moves_uci: str | None = None) -> tuple[bool, dict[str, Any] | None]:
        """
        Validates the move, applies it to the current position (FEN) and returns the new data.

        Returns: (is_valid, move_data)
        Where move_data contains:
        - new_fen: str (the new board state)
        - new_pgn: str (the updated PGN move string)
        - san: str (pretty notation, for example "Nf3")
        - uci: str (universal notation, for example "g1f3")
        - fullmove_number: int (the move number)
        - is_obvious: bool (flag of the only legal move, for the anti-cheat)
        - is_game_over: bool
        - result: str | None ("1-0", "0-1", "1/2-1/2")
        - termination: str | None (a registry code: "checkmate", "stalemate", "repetition", ...)
        - new_moves_uci: str (moves_uci with this move appended; the history for repetitions, task 35.3)
        """
        start = _pgn_start_fen(current_pgn or "") or ""
        board = board_cache.take((start, moves_uci, fen)) if moves_uci else None
        if board is None:
            try:
                board = restore_board(fen, current_pgn, moves_uci=moves_uci)
            except ValueError:
                return False, None
        # Only a board whose history is the game's own list is kept for the next move: one restore_board had to rebuild
        # from the PGN or the bare FEN (a list that does not lead to the position) is not, so every worker treats such a
        # game alike.
        cacheable = bool(moves_uci) and " ".join(m.uci() for m in board.move_stack) == moves_uci

        # 1. The move: UCI only, legal, in canonical form
        move = legal_move(board, move_str)
        if move is None:
            return False, None

        # 2. Collect metadata BEFORE making the move
        legal_moves_count = board.legal_moves.count()
        is_obvious = legal_moves_count == 1
        is_white_turn = board.turn == chess.WHITE
        fullmove_number = board.fullmove_number

        san = board.san(move)
        uci = move.uci()

        # Build the PGN string in O(1) without rebuilding the whole tree
        pgn_base = (current_pgn or "").strip()
        # A Black move is numbered ("1... e5") when it is the first move written - after no moves or only the headers of a
        # game from a position (task 42.1: the headers made the first Black move a bare "e5").
        no_moves_yet = not pgn_base or pgn_base.endswith("]")
        if is_white_turn:
            move_token = f"{fullmove_number}. {san}"
        else:
            move_token = f"{fullmove_number}... {san}" if no_moves_yet else san
        # After the headers of a game from a position (SetUp/FEN) the moves start on a new line, as in a PGN document.
        separator = "\n\n" if pgn_base.endswith("]") else " "
        new_pgn = f"{pgn_base}{separator}{move_token}".strip()

        # The full history as UCI, when it is known: the board was replayed from the start (its move stack reaches the
        # root) - otherwise None, and the state keeps replaying its PGN (a game started before the list existed).
        history_known = bool(board.move_stack) or board.root().fen() == board.fen() and (
            moves_uci is not None or not (current_pgn or "").strip() or "[FEN " in (current_pgn or ""))

        # 3. Apply the move on the board
        board.push(move)
        new_moves_uci = " ".join(m.uci() for m in board.move_stack) if history_known else None
        new_fen = fen_of(board)

        # 4. Check the game-end conditions
        outcome = terminal_outcome(board)
        is_game_over = outcome is not None
        result, termination = outcome if outcome else (None, None)
        if cacheable and new_moves_uci and not is_game_over:
            board_cache.put((start, new_moves_uci, new_fen), board)   # the next move of this game starts from it

        return True, {
            "new_fen": new_fen,
            "new_pgn": new_pgn,
            "new_moves_uci": new_moves_uci,
            "san": san,
            "uci": uci,
            "fullmove_number": fullmove_number,
            "is_obvious": is_obvious,
            "is_game_over": is_game_over,
            "result": result,
            "termination": termination
        }


engine = GameEngine()


def fen_ply(fen: str) -> int:
    """
    The half-move number of a position by its FEN: 0 before White's first move, 1 before Black's reply, and so on.
    A game from a set position starts from that position's own move number - the client counts it the same way.
    """
    parts = fen.split()
    try:
        fullmove = int(parts[5])
    except (IndexError, ValueError):
        fullmove = 1
    black_to_move = len(parts) > 1 and parts[1] == "b"
    return max(0, (fullmove - 1) * 2 + (1 if black_to_move else 0))
