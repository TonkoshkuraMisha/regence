"""
Every engine-help endpoint notes a ladder or tournament game with a bot in that game's session (task 39.157, CLAUDE.md
rule 2): a request the PvP guard lets through during such a game makes it a game "with a hint" - a ladder game without a
climb, a tournament loss.

The routes are found, not listed: every route of the app with forbid_engine_help_during_game among its dependencies.
Each must also carry note_ladder_analysis after the guard (a request the guard refuses notes nothing), or be one of
HANDLER_MARKS, whose handler notes the session itself, with the test that proves it. The HTTP tests below prove the mark
on each route task 39.157 added it to: before it, a player of a counted game could paste its PGN into the import, ask the
Fischer bot for a move in setup 518 (the standard one), probe evaluations through draw offers or play against their
repertoire, and the game stayed counted.
"""

from pathlib import Path
from types import SimpleNamespace

import pytest

from src.api import ladder as ladder_api
from src.api.fair_play import forbid_engine_help_during_game
from src.api.ladder import note_ladder_analysis
from src.main import app
from src.services import chess960 as c960
from src.services import game_import, ladder, move_check
from src.services.engine_pool import EngineBusyError
from tests.test_bots_api_extra import LATE
from tests.test_chess960 import _pgn_960, _stored
from tests.test_game_import import _pgn, sites  # noqa: F401 - the fixture, used by name
from tests.test_repertoire_drill import make
from tests.test_route_limits import _calls, _routes

ENGINE_ANALYSIS = "engine_analysis"
# A setup of the standard starting position in Fischer chess: its bot moves are moves for a standard game.
STANDARD_SETUP = 518
# Routes whose handler notes the session itself, by what the request was, instead of note_ladder_analysis:
# (method, path) -> (why, the test file, the test that proves the mark).
HANDLER_MARKS = {
    ("POST", "/api/v1/bots/move"): (
        "a hint, a takeback or another opponent, judged by the position (ladder.note_bot_move_request)",
        "tests/test_ladder.py", "test_engine_hint_for_players_side_voids_the_game"),
    ("POST", "/api/v1/bots/custom-move"): (
        "the same as /bots/move, for a workshop opponent", "tests/test_ladder.py", "test_weakened_opponent_voids_the_game"),
    ("POST", "/api/v1/bots/draw-offer"): (
        "from move 10 only, when the bot's answer rests on an engine evaluation; before it the answer is fixed",
        "tests/test_engine_marks.py", "test_a_draw_offer_answered_by_an_evaluation_is_noted"),
}


def auth(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


def _guarded() -> list[tuple[str, str, list, str]]:
    """
    (method, path, the dependency callables in the order they run - the including routers' first, the endpoint's
    module) for every route of the app the PvP engine guard is on. The walk is the route-limit guard's: FastAPI resolves
    included routers lazily.
    """
    found = []
    for path, route, outer in _routes(app.routes):
        calls = [*outer, *_calls(route.dependant)]
        if forbid_engine_help_during_game in calls:
            found.extend((method, path, calls, route.endpoint.__module__) for method in sorted(route.methods))
    return found


def _guarded_routes() -> dict[tuple[str, str], list]:
    """(method, path) -> the dependency callables, for every guarded route."""
    return {(method, path): calls for method, path, calls, _ in _guarded()}


async def _open_game(user_id: int) -> None:
    """A counted game of the player in progress: a tournament game with a bot, its session fresh and unmarked."""
    await ladder.open_session(user_id, "bot:morphy", "white", scope="tournament", tournament_game_id=1)


async def _mark(user_id: int) -> str | None:
    session = await ladder.get_session(user_id, "tournament")
    assert session is not None
    return session.assisted


def test_every_engine_help_route_notes_a_counted_game():
    guarded = _guarded_routes()
    assert ("POST", "/api/v1/analysis/position") in guarded, "the route walk no longer sees the guarded routes"
    unmarked = []
    for route, calls in sorted(guarded.items()):
        if route in HANDLER_MARKS:
            continue
        if note_ladder_analysis not in calls:
            unmarked.append(f"{route}: no note_ladder_analysis")
        elif calls.index(note_ladder_analysis) < calls.index(forbid_engine_help_during_game):
            unmarked.append(f"{route}: note_ladder_analysis before the guard - a refused request would be noted")
    assert unmarked == []


def test_the_walk_sees_every_module_that_guards_a_route():
    # The walk must not quietly miss a router: every API module that puts the guard on a route has a route found here.
    api = Path(__file__).resolve().parents[1] / "src" / "api"
    guard = "Depends(forbid_engine_help_during_game)"
    guarding = {f"src.api.{source.stem}" for source in api.glob("*.py")
                if source.stem != "fair_play" and guard in source.read_text(encoding="utf-8")}
    seen = {module for *_, module in _guarded()}
    assert guarding, "no API module puts the guard on a route - the source scan is broken"
    assert guarding <= seen, f"the walk misses the guarded routes of {sorted(guarding - seen)}"


def test_the_routes_that_note_in_their_handler_are_guarded_and_proved():
    guarded = _guarded_routes()
    for route, (_, test_file, test_name) in HANDLER_MARKS.items():
        assert route in guarded, f"{route} is no longer a guarded route: drop it from HANDLER_MARKS"
        source = (Path(__file__).resolve().parents[1] / test_file).read_text(encoding="utf-8")
        assert f"def {test_name}(" in source, f"{route}: its proof {test_file}::{test_name} is gone"


@pytest.mark.parametrize("path, body", [
    ("/api/v1/chess960/move", {"number": STANDARD_SETUP, "moves": [], "move": "e2e4"}),
    ("/api/v1/chess960/bot-move", {"number": STANDARD_SETUP, "moves": ["e2e4"]}),
])
async def test_a_fischer_bot_move_notes_a_counted_game(client, monkeypatch, test_user_1, token_user_1, path, body):
    monkeypatch.setattr(c960, "bot_move", lambda board, level: next(iter(board.legal_moves)))
    await _open_game(test_user_1.id)
    assert client.post(path, json=body, headers=auth(token_user_1)).status_code == 200
    assert await _mark(test_user_1.id) == ENGINE_ANALYSIS


async def test_a_fischer_archive_analysis_notes_a_counted_game(client, db_session, monkeypatch, test_user_1, test_user_2,
                                                               token_user_1):
    stored = await _stored(db_session, test_user_1, test_user_2, _pgn_960(["e2e4", "e7e5", "b2b3"]))
    monkeypatch.setattr(c960, "evaluate_positions", lambda fens: [10] * len(fens))
    await _open_game(test_user_1.id)
    assert client.get(f"/api/v1/chess960/archive/{stored}/analysis", headers=auth(token_user_1)).status_code == 200
    assert await _mark(test_user_1.id) == ENGINE_ANALYSIS


async def test_playing_against_the_repertoire_notes_a_counted_game(client, test_user_1, token_user_1):
    rep_id = make(client, token_user_1, color="black", lines=(("e2e4", "c7c6"), ("d2d4", "d7d5")))
    await _open_game(test_user_1.id)
    reply = client.post(f"/api/v1/repertoires/{rep_id}/opponent", json={"moves": []}, headers=auth(token_user_1))
    assert reply.status_code == 200 and reply.json()["reply"] in ("e2e4", "d2d4")
    assert await _mark(test_user_1.id) == ENGINE_ANALYSIS


async def test_importing_and_reviewing_a_game_notes_a_counted_game(client, monkeypatch, sites, test_user_1,  # noqa: F811
                                                                   token_user_1):
    # The PGN of the game in progress pasted into the import - the review it queues is an engine analysis.
    await _open_game(test_user_1.id)
    added = client.post("/api/v1/imports/pgn", json={"pgn": _pgn("player1", "rival")}, headers=auth(token_user_1))
    assert added.status_code == 200
    assert await _mark(test_user_1.id) == ENGINE_ANALYSIS
    game_id = added.json()["added"][0]["id"]

    await _open_game(test_user_1.id)
    assert client.get(f"/api/v1/imports/games/{game_id}/analysis", headers=auth(token_user_1)).status_code == 200
    assert await _mark(test_user_1.id) == ENGINE_ANALYSIS

    async def review(*args, **kwargs):
        raise EngineBusyError("busy")

    monkeypatch.setattr(game_import, "analyze", review)
    await _open_game(test_user_1.id)
    assert client.post(f"/api/v1/imports/games/{game_id}/analysis", headers=auth(token_user_1)).status_code == 503
    assert await _mark(test_user_1.id) == ENGINE_ANALYSIS

    await _open_game(test_user_1.id)
    fetched = client.post("/api/v1/imports/fetch", json={"source": "lichess", "username": "player1"},
                          headers=auth(token_user_1))
    assert fetched.status_code == 200
    assert await _mark(test_user_1.id) == ENGINE_ANALYSIS


async def test_a_draw_offer_answered_by_an_evaluation_is_noted(client, monkeypatch, test_user_1, token_user_1):
    # A counted game never offers a draw (the client keeps it on the board): an offer from move 10, answered by an
    # engine evaluation, is a probe of a position - noted like any analysis.
    async def evaluation(board):
        return SimpleNamespace(cp_white=0)

    monkeypatch.setattr(move_check, "evaluate_cached", evaluation)
    await _open_game(test_user_1.id)
    body = {"fen": LATE, "bot_id": "morphy", "bot_color": "black"}
    assert client.post("/api/v1/bots/draw-offer", json=body, headers=auth(token_user_1)).status_code == 200
    assert await _mark(test_user_1.id) == ENGINE_ANALYSIS


async def test_a_draw_offer_before_move_ten_is_not_noted(client, monkeypatch, test_user_1, token_user_1):
    # Before move 10 the bot declines without the engine: the answer says nothing about the position, so nothing is noted.
    async def evaluation(board):
        raise AssertionError("no evaluation before move 10")

    monkeypatch.setattr(move_check, "evaluate_cached", evaluation)
    await _open_game(test_user_1.id)
    body = {"fen": "r1bqkbnr/pppp1ppp/2n5/4p3/4P3/5N2/PPPP1PPP/RNBQKB1R w KQkq - 2 3", "bot_id": "morphy",
            "bot_color": "black"}
    answer = client.post("/api/v1/bots/draw-offer", json=body, headers=auth(token_user_1))
    assert answer.status_code == 200 and answer.json()["accepted"] is False
    assert await _mark(test_user_1.id) is None


async def test_a_player_with_no_counted_game_is_not_affected(client, monkeypatch, test_user_1, token_user_1):
    monkeypatch.setattr(c960, "bot_move", lambda board, level: next(iter(board.legal_moves)))
    body = {"number": STANDARD_SETUP, "moves": ["e2e4"]}
    assert client.post("/api/v1/chess960/bot-move", json=body, headers=auth(token_user_1)).status_code == 200
    assert await ladder.get_session(test_user_1.id, "tournament") is None
    assert await ladder.get_session(test_user_1.id, "ladder") is None


async def test_the_mark_runs_with_no_transaction_open(client, monkeypatch, test_user_1, token_user_1):
    # The token check reads the database; the Redis round trips of the mark come after that read ends, so no pool
    # connection is held while they run.
    events: list[tuple[str, bool]] = []
    request_db = []
    real_end, real_note = ladder_api.end_reads, ladder.note_analysis

    async def end_spy(db):
        request_db.append(db)
        events.append(("end_reads", db.in_transaction()))
        await real_end(db)

    async def note_spy(user_id):
        events.append(("mark", request_db[-1].in_transaction()))
        await real_note(user_id)

    monkeypatch.setattr(ladder_api, "end_reads", end_spy)
    monkeypatch.setattr(ladder, "note_analysis", note_spy)
    monkeypatch.setattr(c960, "bot_move", lambda board, level: next(iter(board.legal_moves)))
    await _open_game(test_user_1.id)
    body = {"number": STANDARD_SETUP, "moves": ["e2e4"]}
    assert client.post("/api/v1/chess960/bot-move", json=body, headers=auth(token_user_1)).status_code == 200
    assert events == [("end_reads", True), ("mark", False)]
    assert await _mark(test_user_1.id) == ENGINE_ANALYSIS
