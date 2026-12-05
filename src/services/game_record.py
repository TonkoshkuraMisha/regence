"""
One reading of a game of any origin (task 29.2, database audit 29.1, finding 2). A game is stored in three tables:

* games - own games against people and bots, tournament games, the masters' archive (a PGN string, the start FEN in
  initial_fen or the FEN header, the review in analysis_json);
* library_games - the library (moves as UCI separated by spaces plus start_fen: the compact form for a million-game
  import, src/services/library.py);
* imported_games - games from other sites (a PGN string and the review, src/services/game_import.py).

Code that needs the moves of a game (personal puzzles, repertoire deviations, the "guess the move" caption) reads a
GameRecord instead of parsing the PGN in its own way: the same start board (chess960 too), the same main line, the
same result and names. A record is built from a row by from_game, from_library or from_imported; a PGN that cannot be
read gives None. What is stored as a PGN string and what in separate tables is decided in
docs/RESEARCH.md: positions for search live in position_games / position_stats (position_index.py),
the moves table is only the anti-cheat telemetry buffer (telemetry_retention.py).
"""

from __future__ import annotations

import json
from collections.abc import Iterator
from dataclasses import dataclass
from typing import Literal

import chess

from src.core.types import JsonObject
from src.models.game import Game
from src.models.imported_game import ImportedGame
from src.models.library import LibraryGame
from src.services.game_engine import read_pgn_game

GameSource = Literal["game", "library", "imported"]
# The result of a game that has none recorded.
NO_RESULT = "*"


@dataclass(frozen=True)
class GameRecord:
    """A game read the same way whatever table it lives in; moves are the main line in UCI from the start position."""
    source: GameSource
    id: int
    white: str
    black: str
    result: str
    eco: str | None
    event: str | None
    date: str | None
    # None - the ordinary starting position.
    initial_fen: str | None
    chess960: bool
    moves_uci: tuple[str, ...]
    pgn: str | None
    analysis_json: str | None

    def start_board(self) -> chess.Board:
        """The board before the first move."""
        return chess.Board(self.initial_fen, chess960=self.chess960) if self.initial_fen else chess.Board()

    def standard_start(self) -> bool:
        """Whether the game starts from the ordinary setup (repertoires and the opening index compare only those)."""
        return self.initial_fen is None and not self.chess960

    def positions(self) -> Iterator[tuple[chess.Board, chess.Move]]:
        """Each position of the main line (a copy without the move stack) with the move played in it."""
        board = self.start_board()
        for uci in self.moves_uci:
            move = chess.Move.from_uci(uci)
            yield board.copy(stack=False), move
            board.push(move)

    def analysis(self) -> JsonObject | None:
        """The stored review (analysis_service.py format) or None when there is none or it is not valid JSON."""
        if not self.analysis_json:
            return None
        try:
            value = json.loads(self.analysis_json)
        except ValueError:
            return None
        return value if isinstance(value, dict) else None


def _header(value: str | None) -> str | None:
    """A PGN header value, with the "unknown" placeholders ("?", "????.??.??") as None."""
    if not value or set(value) <= set("?."):
        return None
    return value


def _from_pgn(source: GameSource, row_id: int, pgn: str, *, result: str | None, eco: str | None,
              analysis_json: str | None, initial_fen: str | None = None, white: str | None = None,
              black: str | None = None) -> GameRecord | None:
    """A record from a PGN string; the row's own columns (result, names, start FEN) win over the PGN headers."""
    parsed = read_pgn_game(pgn)
    if parsed is None:
        return None
    headers = parsed.headers
    board = parsed.board()
    fen = initial_fen or headers.get("FEN")
    return GameRecord(
        source=source, id=row_id,
        white=white or headers.get("White", "?"), black=black or headers.get("Black", "?"),
        result=result or headers.get("Result") or NO_RESULT, eco=eco or _header(headers.get("ECO")),
        event=_header(headers.get("Event")), date=_header(headers.get("Date")),
        initial_fen=fen if fen and fen != chess.STARTING_FEN else None, chess960=board.chess960,
        moves_uci=tuple(move.uci() for move in parsed.mainline_moves()), pgn=pgn, analysis_json=analysis_json,
    )


def from_game(game: Game) -> GameRecord | None:
    """A game of the games table (own, tournament, archive); None without a readable PGN."""
    if not game.pgn:
        return None
    return _from_pgn("game", game.id, game.pgn, result=game.result, eco=game.eco, analysis_json=game.analysis_json,
                     initial_fen=game.initial_fen)


def from_imported(game: ImportedGame) -> GameRecord | None:
    """A game imported from another site; the names are the columns written at import."""
    return _from_pgn("imported", game.id, game.pgn, result=game.result, eco=None, analysis_json=game.analysis_json,
                     white=game.white_name or None, black=game.black_name or None)


def from_library(game: LibraryGame) -> GameRecord:
    """
    A library game: moves and the start position are columns, there is no PGN string and no review. The library holds
    ordinary chess only (library.py skips games of other variants).
    """
    fen = game.start_fen if game.start_fen and game.start_fen != chess.STARTING_FEN else None
    return GameRecord(
        source="library", id=game.id, white=game.white or "?", black=game.black or "?", result=game.result or NO_RESULT,
        eco=game.eco or None, event=game.event or None, date=game.date or None, initial_fen=fen, chess960=False,
        moves_uci=tuple(game.moves.split()), pgn=None, analysis_json=None,
    )
