"""
Building the PGN document of a finished game played on this site: games with a bot (src/api/bots.py), simulated
tournament games (tournament_simulation.py) and correspondence games (correspondence.py). The moves are replayed and
checked on the way, so an illegal move never reaches the archive; a game from a set-up position gets the SetUp/FEN
headers and no ECO code, an ordinary one gets the ECO code of the openings table (openings.py). The Seven Tag Roster
is complete (Round "-") and the Termination tag carries the PGN standard's word for the reason
(game_outcome.PGN_TERMINATION, task 35.19) - the same tags as a live game's record (game_state.finish_game).
"""

from datetime import UTC, datetime

import chess
import chess.pgn

from src.core.errors import DomainValueError
from src.models.game_outcome import PGN_TERMINATION, normalize
from src.services import openings
from src.services.game_engine import board_from_start_fen, fen_of, is_standard_start

# The Event and Site headers of a game with a bot (and of tournament simulations, which are bot games too).
BOT_EVENT = "Historical Bot Match"
BOT_SITE = "Regence Bot Arena"


def build_pgn(moves_uci: list[str], *, white_name: str, black_name: str, result: str, white_elo: int | None = None,
              black_elo: int | None = None, start_fen: str | None = None, event: str = BOT_EVENT,
              site: str = BOT_SITE, termination: str | None = None) -> tuple[str, str]:
    """
    A PGN document with headers and the final position: (pgn_text, final_fen). An illegal move is the refusal
    illegal_history_move. termination - the registry code of the reason (or a legacy spelling); None - no Termination tag.
    """
    board = board_from_start_fen(start_fen)
    custom_start = not is_standard_start(board)
    pgn_game = chess.pgn.Game()
    if custom_start:
        # The SetUp/FEN headers are the standard way to record a game that does not start from the initial setup.
        pgn_game.setup(board)
    pgn_game.headers["Event"] = event
    pgn_game.headers["Site"] = site
    pgn_game.headers["Date"] = datetime.now(UTC).strftime("%Y.%m.%d")
    pgn_game.headers["Round"] = "-"
    pgn_game.headers["White"] = white_name
    pgn_game.headers["Black"] = black_name
    pgn_game.headers["Result"] = result
    if white_elo is not None:
        pgn_game.headers["WhiteElo"] = str(white_elo)
    if black_elo is not None:
        pgn_game.headers["BlackElo"] = str(black_elo)
    if not custom_start:
        pgn_game.headers["ECO"] = openings.eco_code(moves_uci)
    if termination:
        pgn_game.headers["Termination"] = PGN_TERMINATION[normalize(termination)]

    node: chess.pgn.GameNode = pgn_game
    for uci_str in moves_uci:
        move = chess.Move.from_uci(uci_str)
        if move not in board.legal_moves:
            raise DomainValueError("illegal_history_move", move=uci_str)
        board.push(move)
        node = node.add_variation(move)

    exporter = chess.pgn.StringExporter(headers=True, variations=False, comments=False)
    return pgn_game.accept(exporter).strip(), fen_of(board)   # a Fischer game is stored in Shredder-FEN
