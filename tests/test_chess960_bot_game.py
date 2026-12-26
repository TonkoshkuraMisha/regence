# --- FILE: tests/test_chess960_bot_game.py ---
"""
Task 48.35: a Fischer game against a house bot on the main board. The client sends the position in Shredder-FEN (its rook
files are the castling rights, as the server stores every 960 position); the bot routes build that board in 960 mode
(game_engine.board_from_fen), so the bot castles by the Fischer rules and answers in the server's notation (king takes
rook), the repetition guard compares positions in the same notation, and a saved game keeps its Variant header and
Shredder-FEN. The real path: POST /bots/move and /bots/save-game.
"""

import io

import chess
import chess.pgn

from src.models.game import Game
from src.services.bots import BOT_INSTANCES
from src.services.bots.base import Candidates
from src.services.bots.repetition import avoid_repetition

API = "/api/v1"
# A setup where both sides may castle with the h-file rook at once: king b1/b8, rooks a1, h1 / a8, h8.
START = "rk5r/pppppppp/8/8/8/8/PPPPPPPP/RK5R w HAha - 0 1"
CASTLE = chess.Move.from_uci("b1h1")     # O-O in the Fischer notation: the king takes its own rook
QUIET = chess.Move.from_uci("a2a3")


def _auth(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


def test_the_bot_castles_by_the_fischer_rules_and_answers_in_shredder_fen(client, monkeypatch):
    bot = BOT_INSTANCES["morphy"]
    monkeypatch.setattr(bot, "_book_move", lambda board: None)
    monkeypatch.setattr(bot, "_candidate_scores", lambda board: Candidates({CASTLE: 90.0, QUIET: 10.0}, CASTLE, True, None))

    answer = client.post(f"{API}/bots/move", json={"bot_id": "morphy", "fen": START})

    assert answer.status_code == 200
    body = answer.json()
    assert (body["uci"], body["san"]) == ("b1h1", "O-O")
    assert body["fen_after"] == "rk5r/pppppppp/8/8/8/8/PPPPPPPP/R4RK1 b ha - 1 1"


def test_a_winning_bot_sees_a_fischer_position_it_was_sent_in_shredder_fen():
    board = chess.Board(START, chess960=True)
    after_castle = board.copy()
    after_castle.push(CASTLE)
    seen = [after_castle.fen(shredder=True)]           # what the client sends (Chess960.fen)
    scores = {CASTLE: 900.0, QUIET: 850.0}
    assert avoid_repetition(board, scores, seen) == {QUIET: 850.0}


async def test_a_fischer_bot_game_is_saved_with_its_variant_and_shredder_fen(client, db_session, token_user_1):
    payload = {"bot_id": "philidor", "player_color": "white", "result": "0-1", "termination": "resignation",
               "start_fen": START, "moves_uci": ["b1h1", "a7a6", "a2a4"]}

    response = client.post(f"{API}/bots/save-game", json=payload, headers=_auth(token_user_1))

    assert response.status_code == 200
    game = await db_session.get(Game, response.json()["game_id"])
    parsed = chess.pgn.read_game(io.StringIO(game.pgn))
    assert parsed.headers["Variant"] == "Chess960"
    assert [move.uci() for move in parsed.mainline_moves()] == ["b1h1", "a7a6", "a2a4"]
    # Black may still castle: the stored position names its rooks' files (Shredder-FEN), not "kq".
    assert parsed.end().board().fen(shredder=True) == "rk5r/1ppppppp/p7/8/P7/8/1PPPPPPP/R4RK1 b ha - 0 2"
    assert game.board_fen == "rk5r/1ppppppp/p7/8/P7/8/1PPPPPPP/R4RK1 b ha - 0 2"
    assert "1. O-O a6" in game.pgn
