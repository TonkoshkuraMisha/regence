# --- FILE: tests/test_engine_position_guard.py ---
"""
No engine for the position of one's own correspondence game (task 48.37, owner decision of 26.12.2026): the engine routes
refuse the current position of a correspondence game or a simul board the player is playing (409
engine_locked_correspondence) and answer every other position - another position, a finished game, a guest, another
player's game. The pure rules: a position matches by its pieces, side, castling and a real en passant capture, never by
the move counters or the FEN's castling spelling; every guarded route reads its position or is a whole-game route.
"""

import chess
import pytest

from src.api.fair_play import forbid_engine_help_during_game
from src.core.security import create_user_token
from src.main import app
from src.models.correspondence import CorrespondenceGame, Simul
from src.models.user import User
from src.services import correspondence
from src.services.engine_position_guard import (
    POSITIONS_OF_ROUTE,
    WHOLE_GAME_ROUTES,
    key_of_fen,
    position_key,
    request_position_keys,
    route_of,
)
from tests.test_route_limits import _calls, _routes

AFTER_E4_E5 = "rnbqkbnr/pppp1ppp/8/4p3/4P3/8/PPPP1PPP/RNBQKBNR w KQkq e6 0 2"
LINE = ["e2e4", "e7e5"]
OTHER_FEN = "rnbqkbnr/pppppppp/8/8/4P3/8/PPPP1PPP/RNBQKBNR b KQkq - 0 1"
LOCKED = "engine_locked_correspondence"


def auth(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture
async def corr_game(db_session, test_user_1, test_user_2):
    """test_user_1 plays White in a correspondence game after 1.e4 e5, White to move."""
    game = CorrespondenceGame(white_id=test_user_1.id, black_id=test_user_2.id, days_per_move=3,
                              moves=" ".join(LINE), fen=AFTER_E4_E5)
    db_session.add(game)
    await db_session.commit()
    return game


# --- the pure rules ---------------------------------------------------------------------------------------------------

def test_a_position_is_its_pieces_side_castling_and_a_real_en_passant():
    assert key_of_fen(AFTER_E4_E5) == key_of_fen(AFTER_E4_E5.replace(" 0 2", " 7 31"))
    # e6 is written by some FENs and not by others; no white pawn can take there, so it does not count.
    assert key_of_fen(AFTER_E4_E5) == key_of_fen(AFTER_E4_E5.replace(" e6 ", " - "))
    assert key_of_fen(AFTER_E4_E5) != key_of_fen(AFTER_E4_E5.replace(" w ", " b "))
    assert key_of_fen(AFTER_E4_E5) != key_of_fen(AFTER_E4_E5.replace("KQkq", "Kkq"))
    # A real en passant capture is part of the position.
    passant = "rnbqkbnr/ppp1p1pp/8/3pPp2/8/8/PPPP1PPP/RNBQKBNR w KQkq f6 0 3"
    assert key_of_fen(passant) != key_of_fen(passant.replace(" f6 ", " - "))
    # Setup 518 written as a Shredder FEN is the standard start.
    assert key_of_fen(chess.STARTING_FEN.replace("KQkq", "HAha")) == position_key(chess.Board())
    assert key_of_fen("not a fen") is None


@pytest.mark.parametrize(("route", "body"), [
    ("/api/v1/analysis/position", {"moves": ["e4", "e7e5"]}),
    ("/api/v1/analysis/position", {"moves": ["e2e4", "e7e5", "zz"]}),   # the route evaluates where the readable moves end
    ("/api/v1/analysis/tablebase", {"fen": AFTER_E4_E5}),
    ("/api/v1/analysis/find-mate", {"fen": AFTER_E4_E5, "moves": 3}),
    ("/api/v1/analysis/opening-explorer", {"moves": LINE}),
    ("/api/v1/analysis/advice", {"fen": AFTER_E4_E5}),
    ("/api/v1/analysis/hint", {"fen": AFTER_E4_E5, "step": 1}),
    ("/api/v1/analysis/check-move", {"fen": AFTER_E4_E5, "move": "g1f3"}),
    ("/api/v1/bots/move", {"bot_id": "philidor", "fen": AFTER_E4_E5}),
    ("/api/v1/bots/custom-move", {"fen": AFTER_E4_E5}),
    ("/api/v1/bots/draw-offer", {"fen": AFTER_E4_E5}),
    ("/api/v1/chess960/bot-move", {"number": 518, "moves": LINE}),
    ("/api/v1/chess960/move", {"number": 518, "moves": ["e2e4"], "move": "e7e5"}),   # the bot answers after the move
    ("/api/v1/repertoires/{repertoire_id}/opponent", {"moves": LINE}),
])
def test_every_position_route_reads_the_position_its_engine_works_on(route, body):
    assert key_of_fen(AFTER_E4_E5) in request_position_keys(route, body)


def test_a_body_that_does_not_read_gives_no_position():
    assert request_position_keys("/api/v1/analysis/tablebase", {"fen": 7}) == set()
    assert request_position_keys("/api/v1/analysis/opening-explorer", {"moves": ["e2e5"]}) == set()
    assert request_position_keys("/api/v1/chess960/bot-move", {"number": 2000, "moves": []}) == set()
    assert request_position_keys("/api/v1/analysis/tablebase", ["not", "an", "object"]) == set()
    assert request_position_keys("/api/v1/imports/pgn", {"pgn": "1. e4 e5"}) == set()


def test_a_request_path_finds_its_route_and_no_other():
    assert route_of("/api/v1/repertoires/12/opponent") == "/api/v1/repertoires/{repertoire_id}/opponent"
    assert route_of("/api/v1/bots/move") == "/api/v1/bots/move"
    assert route_of("/api/v1/chess960/move") == "/api/v1/chess960/move"
    assert route_of("/api/v1/analysis/game/5") is None
    assert route_of("/api/v1/bots/move/extra") is None


def test_every_guarded_route_reads_its_position_or_takes_whole_games():
    """A new engine route gets an entry in POSITIONS_OF_ROUTE (or WHOLE_GAME_ROUTES): none slips past the check."""
    guarded = {path for path, route, outer in _routes(app.routes)
               if forbid_engine_help_during_game in [*outer, *_calls(route.dependant)]}
    assert guarded == set(POSITIONS_OF_ROUTE) | WHOLE_GAME_ROUTES
    assert not set(POSITIONS_OF_ROUTE) & WHOLE_GAME_ROUTES


# --- the client's real path -------------------------------------------------------------------------------------------

async def test_the_engine_refuses_the_position_of_ones_own_correspondence_game(client, corr_game, token_user_1, token_user_2):
    for token in (token_user_1, token_user_2):   # both players: White to move now, Black to answer it
        refused = client.post("/api/v1/analysis/advice", json={"fen": AFTER_E4_E5}, headers=auth(token))
        assert refused.status_code == 409
        assert refused.json()["detail"]["code"] == LOCKED
    by_moves = client.post("/api/v1/analysis/opening-explorer", json={"moves": LINE}, headers=auth(token_user_1))
    assert by_moves.status_code == 409
    bot = client.post("/api/v1/bots/move", json={"bot_id": "philidor", "fen": AFTER_E4_E5}, headers=auth(token_user_1))
    assert bot.json()["detail"]["code"] == LOCKED


async def test_every_other_position_stays_open(client, corr_game, token_user_1):
    answer = client.post("/api/v1/analysis/position", json={"moves": ["e2e4"]}, headers=auth(token_user_1))
    assert answer.status_code == 200
    assert client.post("/api/v1/analysis/opening-explorer", json={"moves": ["e2e4"]},
                       headers=auth(token_user_1)).status_code == 200


async def test_a_finished_game_a_guest_and_a_stranger_are_not_refused(client, db_session, corr_game, token_user_1):
    stranger = User(username="stranger", hashed_password="fakehash")
    db_session.add(stranger)
    await db_session.commit()
    assert client.post("/api/v1/analysis/opening-explorer", json={"moves": LINE}).status_code == 200
    assert client.post("/api/v1/analysis/opening-explorer", json={"moves": LINE},
                       headers=auth(create_user_token(stranger))).status_code == 200
    corr_game.status = "finished"
    await db_session.commit()
    assert await correspondence.active_positions(db_session, corr_game.white_id) == []
    assert client.post("/api/v1/analysis/opening-explorer", json={"moves": LINE},
                       headers=auth(token_user_1)).status_code == 200


async def test_a_simul_board_counts_like_a_correspondence_game(db_session, test_user_1, test_user_2):
    simul = Simul(host_id=test_user_2.id, max_boards=2, status="running")
    db_session.add(simul)
    await db_session.flush()
    db_session.add(CorrespondenceGame(white_id=test_user_2.id, black_id=test_user_1.id, days_per_move=None,
                                      moves=" ".join(LINE), fen=AFTER_E4_E5, simul_id=simul.id))
    await db_session.commit()
    assert await correspondence.active_positions(db_session, test_user_1.id) == [AFTER_E4_E5]
