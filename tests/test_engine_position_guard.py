# --- FILE: tests/test_engine_position_guard.py ---
"""
No engine for the position of one's own correspondence game (task 48.37, owner decision of 26.12.2026): the engine routes
refuse the current position of a correspondence game or a simul board the player is playing (409
engine_locked_correspondence) and answer every other position - another position, a finished game, a guest, another
player's game - however the position is sent, and with Redis down; unreadable games refuse (503). The pure rules: a
position matches by the placement of its pieces, whatever its side, castling, en passant or counters say; every
guarded route reads its position or is a whole-game route.
"""

import typing

import chess
import pytest

from src.api import fair_play
from src.api.fair_play import forbid_engine_help_during_game
from src.core.security import create_user_token
from src.main import app
from src.models.correspondence import CorrespondenceGame, Simul
from src.models.user import User
from src.services import correspondence
from src.services.engine_position_guard import (
    API,
    MAX_GUARD_MOVES,
    POSITIONS_OF_ROUTE,
    WHOLE_GAME_ROUTES,
    key_of_fen,
    position_key,
    positions_match,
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

def test_a_position_is_the_placement_of_its_pieces():
    """Changing only the side to move, the castling rights, the en passant square or the counters asks about the same
    position (the review of 48.37: a stricter key let such a request through)."""
    same = [AFTER_E4_E5.replace(" 0 2", " 7 31"), AFTER_E4_E5.replace(" e6 ", " - "), AFTER_E4_E5.replace(" w ", " b "),
            AFTER_E4_E5.replace("KQkq", "-"), AFTER_E4_E5.replace("KQkq", "Kkq")]
    assert {key_of_fen(fen) for fen in same} == {key_of_fen(AFTER_E4_E5)}
    assert key_of_fen(AFTER_E4_E5) != key_of_fen(OTHER_FEN)
    # Setup 518 written as a Shredder FEN is the standard start.
    assert key_of_fen(chess.STARTING_FEN.replace("KQkq", "HAha")) == position_key(chess.Board())
    assert key_of_fen("not a fen") is None
    assert not positions_match("/api/v1/analysis/advice", b"not json", [AFTER_E4_E5])
    assert positions_match("/api/v1/analysis/advice", b'{"fen": "%s"}' % AFTER_E4_E5.encode(), [OTHER_FEN, AFTER_E4_E5])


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


async def test_each_way_of_sending_the_position_is_refused(client, corr_game, token_user_1):
    """Moves from a start FEN (SAN or UCI), a Fischer setup 518 with moves, and the same pieces with the side flipped."""
    for url, body in [
        ("/api/v1/analysis/position", {"moves": ["e4", "e5"]}),
        ("/api/v1/chess960/bot-move", {"number": 518, "moves": LINE}),
        ("/api/v1/analysis/advice", {"fen": AFTER_E4_E5.replace(" w KQkq e6", " b - -")}),
    ]:
        answer = client.post(url, json=body, headers=auth(token_user_1))
        assert answer.status_code == 409, url
        assert answer.json()["detail"]["code"] == LOCKED


async def test_with_redis_down_the_position_is_still_refused(client, corr_game, token_user_1, monkeypatch):
    async def broken(*args, **kwargs):
        raise ConnectionError("redis is down")

    monkeypatch.setattr(fair_play, "active_rated_game_id", broken)
    answer = client.post("/api/v1/analysis/advice", json={"fen": AFTER_E4_E5}, headers=auth(token_user_1))
    assert answer.json()["detail"]["code"] == LOCKED


async def test_unreadable_games_refuse_rather_than_let_the_engine_answer(client, test_user_1, token_user_1, monkeypatch):
    async def broken(*args, **kwargs):
        raise ConnectionError("database is down")

    monkeypatch.setattr(correspondence, "active_positions", broken)
    answer = client.post("/api/v1/analysis/advice", json={"fen": OTHER_FEN}, headers=auth(token_user_1))
    assert answer.status_code == 503
    assert answer.json()["detail"]["code"] == "engine_check_unavailable"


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


# --- cold audit 27.12, task 39.201 ------------------------------------------------------------------------------------

def test_a_move_list_longer_than_any_route_accepts_is_not_replayed(monkeypatch):
    pushed: list[str] = []
    real_push = chess.Board.push_uci
    monkeypatch.setattr(chess.Board, "push_uci", lambda board, uci: pushed.append(uci) or real_push(board, uci))
    too_long = ["e2e4", "e7e5"] + ["g1f3", "b8c6", "f3g1", "c6b8"] * (MAX_GUARD_MOVES // 4)
    assert request_position_keys(f"{API}/analysis/opening-explorer", {"moves": too_long}) == set()
    assert pushed == []


def test_the_guards_bound_covers_every_guarded_routes_move_list():
    """A route accepting more moves than the guard replays would let a long list past the guard (task 39.201)."""
    from annotated_types import MaxLen

    checked = 0
    for path, route, _outer in _routes(app.routes):
        if path not in POSITIONS_OF_ROUTE:
            continue
        for param in route.dependant.body_params:
            field = getattr(param.field_info.annotation, "model_fields", {}).get("moves")
            if field is None or typing.get_origin(field.annotation) is not list:  # find-mate's moves is a depth
                continue
            bound = next((meta.max_length for meta in field.metadata if isinstance(meta, MaxLen)), None)
            assert bound is not None and bound <= MAX_GUARD_MOVES, path
            checked += 1
    assert checked >= 4  # analysis position, opening explorer, two Fischer routes, the repertoire opponent


async def test_the_pool_connection_is_free_before_the_replay_waits_for_a_thread(client, corr_game, token_user_1,
                                                                                 monkeypatch):
    order: list[str] = []
    real_end, real_match = fair_play.end_reads, fair_play.positions_match

    async def end(db):
        order.append("end_reads")
        await real_end(db)

    def match(*args):
        order.append("replay")
        return real_match(*args)

    monkeypatch.setattr(fair_play, "end_reads", end)
    monkeypatch.setattr(fair_play, "positions_match", match)
    refused = client.post("/api/v1/analysis/advice", json={"fen": AFTER_E4_E5}, headers=auth(token_user_1))
    assert refused.json()["detail"]["code"] == LOCKED
    assert order[:2] == ["end_reads", "replay"]
@pytest.mark.parametrize("number", ["518", 518.0, " 518"])
async def test_a_setup_number_sent_another_way_is_still_guarded(client, corr_game, token_user_1, number):
    """Cold audit 27.12 (task 39.194): the model reads "518" as 518, the standard setup; the guard reads it the same."""
    body = {"number": number, "moves": LINE}
    assert request_position_keys(f"{API}/chess960/bot-move", body) == {position_key(chess.Board(AFTER_E4_E5))}
    refused = client.post("/api/v1/chess960/bot-move", json=body, headers=auth(token_user_1))
    assert refused.json()["detail"]["code"] == LOCKED
