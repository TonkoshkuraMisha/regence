# --- FILE: tests/test_engine_position_guard.py ---
"""
No engine for the position of one's own correspondence game (task 48.37, owner decision of 26.12.2026): the engine routes
refuse the current position of a correspondence game or a simul board the player is playing (409
engine_locked_correspondence) and answer every other position - another position, a finished game, a guest, another
player's game - however the position is sent, and with Redis down; unreadable games refuse (503). A game in a book
position (the start or a position of the openings table) locks nothing (task 39.193, owner decision of 27.12.2026), so
the route tests use a game off the book. The pure rules: a
position matches by the placement of its pieces, whatever its side, castling, en passant or counters say; every
guarded route reads its position or is a whole-game route.
"""

import io
import json
import typing

import chess
import chess.pgn
import pytest

from src.api import fair_play
from src.api.fair_play import forbid_engine_help_during_game
from src.core.security import create_user_token
from src.main import app
from src.models.correspondence import CorrespondenceGame, Simul
from src.models.user import User
from src.services import correspondence, game_import, openings
from src.services.engine_position_guard import (
    API,
    MAX_GUARD_MOVES,
    POSITIONS_OF_ROUTE,
    WHOLE_GAME_ROUTES,
    book_position_keys,
    game_meets,
    key_of_fen,
    locked_keys,
    position_key,
    positions_match,
    request_position_keys,
    route_of,
)
from tests.test_route_limits import _calls, _routes

AFTER_E4_E5 = "rnbqkbnr/pppp1ppp/8/4p3/4P3/8/PPPP1PPP/RNBQKBNR w KQkq e6 0 2"
LINE = ["e2e4", "e7e5"]
OTHER_FEN = "rnbqkbnr/pppppppp/8/8/4P3/8/PPPP1PPP/RNBQKBNR b KQkq - 0 1"
# The correspondence game of the route tests stands outside the opening book (1.e4 e5 2.Qh5 Ke7): since task 39.193 a book
# position - the start, 1.e4 e5 and every other position of the openings table - locks nothing (owner decision 27.12).
GAME_LINE = ["e2e4", "e7e5", "d1h5", "e8e7"]
GAME_FEN = "rnbq1bnr/ppppkppp/8/4p2Q/4P3/8/PPPP1PPP/RNB1KBNR w KQ - 2 3"
LOCKED = "engine_locked_correspondence"


def auth(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture
async def corr_game(db_session, test_user_1, test_user_2):
    """test_user_1 plays White in a correspondence game after 1.e4 e5 2.Qh5 Ke7 (off the book), White to move."""
    game = CorrespondenceGame(white_id=test_user_1.id, black_id=test_user_2.id, days_per_move=3,
                              moves=" ".join(GAME_LINE), fen=GAME_FEN)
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
    assert positions_match("/api/v1/analysis/advice", b'{"fen": "%s"}' % GAME_FEN.encode(), [OTHER_FEN, GAME_FEN])


@pytest.mark.parametrize(("route", "body"), [
    ("/api/v1/analysis/position", {"moves": ["e4", "e7e5"]}),
    ("/api/v1/analysis/position", {"moves": ["e2e4", "e7e5", "zz"]}),   # the route evaluates where the readable moves end
    ("/api/v1/analysis/tablebase", {"fen": AFTER_E4_E5}),
    ("/api/v1/analysis/find-mate", {"fen": AFTER_E4_E5, "moves": 3}),
    ("/api/v1/analysis/opening-explorer", {"moves": LINE}),
    ("/api/v1/analysis/chess960-explorer", {"number": 518, "moves": LINE}),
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
        refused = client.post("/api/v1/analysis/advice", json={"fen": GAME_FEN}, headers=auth(token))
        assert refused.status_code == 409
        assert refused.json()["detail"]["code"] == LOCKED
    by_moves = client.post("/api/v1/analysis/opening-explorer", json={"moves": GAME_LINE}, headers=auth(token_user_1))
    assert by_moves.status_code == 409
    bot = client.post("/api/v1/bots/move", json={"bot_id": "philidor", "fen": GAME_FEN}, headers=auth(token_user_1))
    assert bot.json()["detail"]["code"] == LOCKED


async def test_each_way_of_sending_the_position_is_refused(client, corr_game, token_user_1):
    """Moves from a start FEN (SAN or UCI), a Fischer setup 518 with moves, and the same pieces with the side flipped."""
    for url, body in [
        ("/api/v1/analysis/position", {"moves": ["e4", "e5", "Qh5", "Ke7"]}),
        ("/api/v1/chess960/bot-move", {"number": 518, "moves": GAME_LINE}),
        ("/api/v1/analysis/advice", {"fen": GAME_FEN.replace(" w KQ -", " b - -")}),
    ]:
        answer = client.post(url, json=body, headers=auth(token_user_1))
        assert answer.status_code == 409, url
        assert answer.json()["detail"]["code"] == LOCKED


async def test_with_redis_down_the_position_is_still_refused(client, corr_game, token_user_1, monkeypatch):
    async def broken(*args, **kwargs):
        raise ConnectionError("redis is down")

    monkeypatch.setattr(fair_play, "active_rated_game_id", broken)
    answer = client.post("/api/v1/analysis/advice", json={"fen": GAME_FEN}, headers=auth(token_user_1))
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
    assert client.post("/api/v1/analysis/opening-explorer", json={"moves": GAME_LINE}).status_code == 200
    assert client.post("/api/v1/analysis/opening-explorer", json={"moves": GAME_LINE},
                       headers=auth(create_user_token(stranger))).status_code == 200
    corr_game.status = "finished"
    await db_session.commit()
    assert await correspondence.active_positions(db_session, corr_game.white_id) == []
    assert client.post("/api/v1/analysis/opening-explorer", json={"moves": GAME_LINE},
                       headers=auth(token_user_1)).status_code == 200


async def test_a_simul_board_counts_like_a_correspondence_game(db_session, test_user_1, test_user_2):
    simul = Simul(host_id=test_user_2.id, max_boards=2, status="running")
    db_session.add(simul)
    await db_session.flush()
    db_session.add(CorrespondenceGame(white_id=test_user_2.id, black_id=test_user_1.id, days_per_move=None,
                                      moves=" ".join(GAME_LINE), fen=GAME_FEN, simul_id=simul.id))
    await db_session.commit()
    assert await correspondence.active_positions(db_session, test_user_1.id) == [GAME_FEN]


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
    refused = client.post("/api/v1/analysis/advice", json={"fen": GAME_FEN}, headers=auth(token_user_1))
    assert refused.json()["detail"]["code"] == LOCKED
    assert order[:2] == ["end_reads", "replay"]
@pytest.mark.parametrize("number", ["518", 518.0, " 518"])
async def test_a_setup_number_sent_another_way_is_still_guarded(client, corr_game, token_user_1, number):
    """Cold audit 27.12 (task 39.194): the model reads "518" as 518, the standard setup; the guard reads it the same."""
    body = {"number": number, "moves": GAME_LINE}
    assert request_position_keys(f"{API}/chess960/bot-move", body) == {position_key(chess.Board(GAME_FEN))}
    refused = client.post("/api/v1/chess960/bot-move", json=body, headers=auth(token_user_1))
    assert refused.json()["detail"]["code"] == LOCKED


# --- cold audit 27.12, task 39.193: a book position locks nothing (owner decision 27.12, option A) ---------------------

BOOK_LINE = ["e2e4", "e7e5", "g1f3", "b8c6"]


def _after(moves: list[str]) -> chess.Board:
    board = chess.Board()
    for uci in moves:
        board.push_uci(uci)
    return board


def test_the_book_is_the_start_and_every_position_of_the_openings_table():
    """Every position along every line of the openings table (src/services/data/openings.tsv) - its named end and the
    positions on the way to it - and the start; nothing off the table."""
    book = book_position_keys()
    assert position_key(chess.Board()) in book
    for line in openings.lines().values():
        board = chess.Board()
        for uci in line.moves:
            board.push_uci(uci)
            assert position_key(board) in book, line.name
    assert position_key(_after(GAME_LINE)) not in book


def test_a_correspondence_game_in_a_book_position_locks_nothing():
    """The start and 1.e4 e5 2.Nf3 Nc6 are what every opening reference shows; a game standing there for days must not
    take the engine from its player everywhere (cold audit 27.12)."""
    start = chess.Board().fen()
    book = _after(BOOK_LINE).fen()
    assert not positions_match(f"{API}/bots/move", json.dumps({"bot_id": "philidor", "fen": start}).encode(), [start])
    assert not positions_match(f"{API}/analysis/opening-explorer", json.dumps({"moves": []}).encode(), [start])
    assert not positions_match(f"{API}/analysis/opening-explorer", json.dumps({"moves": BOOK_LINE}).encode(),
                               [book, start])
    # The same request still meets the player's other game once that game leaves the book.
    assert positions_match(f"{API}/analysis/opening-explorer", json.dumps({"moves": GAME_LINE}).encode(),
                           [start, GAME_FEN])


async def test_a_new_correspondence_game_leaves_the_bot_and_the_explorer_open(client, db_session, test_user_1,
                                                                             test_user_2, token_user_1):
    """The reported case: test_user_1 has a new correspondence game still at the start. A bot game where the player is
    Black (the bot moves first from the start) and the opening explorer at the start and after 1.e4 e5 2.Nf3 Nc6 answer."""
    db_session.add(CorrespondenceGame(white_id=test_user_2.id, black_id=test_user_1.id, days_per_move=3, moves="",
                                      fen=chess.STARTING_FEN))
    await db_session.commit()
    assert await correspondence.active_positions(db_session, test_user_1.id) == [chess.STARTING_FEN]
    bot = client.post("/api/v1/bots/move", json={"bot_id": "philidor", "fen": chess.STARTING_FEN},
                      headers=auth(token_user_1))
    assert bot.status_code < 500, bot.json()
    assert bot.json().get("detail", {}).get("code") != LOCKED
    for moves in ([], BOOK_LINE):
        explorer = client.post("/api/v1/analysis/opening-explorer", json={"moves": moves}, headers=auth(token_user_1))
        assert explorer.status_code == 200, moves


# --- cold audit 27.12, task 39.194 part 1: the routes that take whole games meet the player's off-book game ----------

# A game of "player1" (test_user_1) that passes through the correspondence game's position (1.e4 e5 2.Qh5 Ke7) and goes
# on, and one that never does.
PGN_THROUGH = '[White "player1"]\n[Black "rival"]\n[Result "*"]\n\n1. e4 e5 2. Qh5 Ke7 3. Nf3 d6 *\n'
PGN_OTHER = '[White "player1"]\n[Black "rival"]\n[Result "*"]\n\n1. d4 d5 2. c4 e6 *\n'


def _read(pgn: str) -> chess.pgn.Game:
    game = chess.pgn.read_game(io.StringIO(pgn))
    assert game is not None
    return game


def test_a_pgn_game_meets_the_players_off_book_position():
    """Any position of the game's main line counts, the start included; book positions lock nothing (39.193)."""
    assert game_meets(_read(PGN_THROUGH), locked_keys([GAME_FEN]))
    assert not game_meets(_read(PGN_THROUGH), locked_keys([chess.STARTING_FEN, AFTER_E4_E5]))
    assert locked_keys([chess.STARTING_FEN, AFTER_E4_E5]) == frozenset()
    assert not game_meets(_read(PGN_OTHER), locked_keys([GAME_FEN]))


async def test_a_pgn_through_ones_correspondence_position_is_not_imported(client, corr_game, token_user_1):
    """Pasting the moves of one's own correspondence game would put its current position into the engine's review."""
    refused = client.post("/api/v1/imports/pgn", json={"pgn": PGN_THROUGH}, headers=auth(token_user_1))
    assert refused.status_code == 409
    assert refused.json()["detail"]["code"] == LOCKED
    assert client.get("/api/v1/imports/games", headers=auth(token_user_1)).json()["total"] == 0   # nothing saved
    other = client.post("/api/v1/imports/pgn", json={"pgn": PGN_OTHER}, headers=auth(token_user_1))
    assert other.status_code == 200, other.text
    assert len(other.json()["added"]) == 1


async def test_a_site_import_through_ones_correspondence_position_is_not_imported(client, corr_game, token_user_1,
                                                                                    monkeypatch):
    async def fetched(source, username, limit):
        return [("abcd1234", _read(PGN_THROUGH.replace('"player1"', '"site_name"')), "blitz")]

    monkeypatch.setattr(game_import, "fetch_games", fetched)
    refused = client.post("/api/v1/imports/fetch", json={"source": "lichess", "username": "site_name"},
                          headers=auth(token_user_1))
    assert refused.status_code == 409
    assert refused.json()["detail"]["code"] == LOCKED
    assert client.get("/api/v1/imports/games", headers=auth(token_user_1)).json()["total"] == 0   # nothing saved


async def test_unreadable_games_refuse_the_import_and_the_review(client, test_user_1, token_user_1, monkeypatch):
    """Fail closed, as the guard does: the correspondence games cannot be read, so no import and no review."""
    added = client.post("/api/v1/imports/pgn", json={"pgn": PGN_OTHER}, headers=auth(token_user_1)).json()["added"]

    async def broken(*args, **kwargs):
        raise ConnectionError("database is down")

    monkeypatch.setattr(correspondence, "active_positions", broken)
    for answer in (client.post("/api/v1/imports/pgn", json={"pgn": PGN_THROUGH}, headers=auth(token_user_1)),
                   client.get(f"/api/v1/imports/games/{added[0]['id']}/analysis", headers=auth(token_user_1))):
        assert answer.status_code == 503, answer.text
        assert answer.json()["detail"]["code"] == "engine_check_unavailable"


async def test_an_imported_game_is_not_reviewed_once_ones_correspondence_game_stands_in_it(client, db_session,
                                                                                         test_user_1, test_user_2,
                                                                                         token_user_1):
    """Imported before the correspondence game got there: the stored review and a new one are refused while it stands
    there (the import's own background review ran before, when nothing was locked)."""
    added = client.post("/api/v1/imports/pgn", json={"pgn": PGN_THROUGH}, headers=auth(token_user_1))
    assert added.status_code == 200, added.text
    game_id = added.json()["added"][0]["id"]
    db_session.add(CorrespondenceGame(white_id=test_user_1.id, black_id=test_user_2.id, days_per_move=3,
                                      moves=" ".join(GAME_LINE), fen=GAME_FEN))
    await db_session.commit()
    for answer in (client.get(f"/api/v1/imports/games/{game_id}/analysis", headers=auth(token_user_1)),
                   client.post(f"/api/v1/imports/games/{game_id}/analysis", headers=auth(token_user_1))):
        assert answer.status_code == 409, answer.text
        assert answer.json()["detail"]["code"] == LOCKED
