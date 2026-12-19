"""
Engine and content defects of the second cold pass (task 45.18):
- a full review is recomputed on request (force) only for the game's players and moderators - it occupies a pool engine
  for up to a minute, anyone else gets the stored review (403 not_a_player); while it waits for the game's lock it
  holds no pool connection (task 39.98);
- the tablebase cache key leaves out the full-move number (the same position at another move number was a new request
  to the external server), but keeps the half-move clock, which decides "cursed" and "maybe" results;
- en passant takes a pawn that is not on the target square: game_engine.captured_piece reports it, so the mentor's
  "the capture pays off" check and the drill generator no longer count it as taking nothing.
"""

from contextlib import asynccontextmanager

import chess
import pytest

from src.api import analysis as analysis_api
from src.db.session import get_db
from src.main import app
from src.models.game import Game, GameStatus
from src.services import analysis_service, tablebase
from src.services.drill_generator import _capture_moves
from src.services.game_engine import captured_piece

API = "/api/v1/analysis/game"
SHORT_PGN = '[Result "0-1"]\n\n1. f3 e5 2. g4 Qh4# 0-1'
# White to move, the black pawn d7-d5 just passed the white pawn on e5: exd6 en passant takes the pawn on d5.
EN_PASSANT = "4k3/8/8/3pP3/8/8/8/4K3 w - d6 0 2"


def auth(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture
async def finished(db_session, test_user_1, test_user_2):
    game = Game(white_player_id=test_user_1.id, black_player_id=test_user_2.id, status=GameStatus.COMPLETED,
                base_time_ms=180000, increment_ms=0, is_rated=True, result="0-1", pgn=SHORT_PGN)
    db_session.add(game)
    await db_session.commit()
    return game


@pytest.fixture
def review(monkeypatch):
    runs: list[str] = []

    async def evaluate(pgn):
        runs.append(pgn)
        side = {"accuracy": 100.0, "best": 0, "good": 0, "inaccuracies": 0, "mistakes": 0, "blunders": 0,
                "avg_cp_loss": 0.0}
        return {"format_version": analysis_service.ANALYSIS_FORMAT_VERSION, "engine": "stub", "white": side,
                "black": side, "moves": []}

    monkeypatch.setattr(analysis_service, "evaluate_pgn", evaluate)
    return runs


async def test_only_a_player_or_a_moderator_may_force_a_recomputation(client, db_session, finished, review,
                                                                      token_user_1):
    from src.core.security import create_user_token
    from src.models.user import User

    stranger = User(username="by_stander", hashed_password="pw")
    moderator = User(username="mod_erator", hashed_password="pw", is_moderator=True)
    db_session.add_all([stranger, moderator])
    await db_session.commit()

    assert client.post(f"{API}/{finished.id}").status_code == 200                       # the first review: anyone
    assert len(review) == 1
    for headers in ({}, auth(create_user_token(stranger))):
        refused = client.post(f"{API}/{finished.id}?force=true", headers=headers)
        assert refused.status_code == 403 and refused.json()["detail"]["code"] == "not_a_player"
    assert len(review) == 1                                                             # refused before any engine work
    for token in (token_user_1, create_user_token(moderator)):
        assert client.post(f"{API}/{finished.id}?force=true", headers=auth(token)).status_code == 200
    assert len(review) == 3


async def test_a_forced_review_waits_for_the_game_lock_without_holding_a_connection(client, monkeypatch, finished,
                                                                                    review, token_user_1):
    """
    Task 39.98: the force branch read the game and the player and then waited for the game's lock - as long as another
    request's whole review - with that read transaction, and so a pool connection, still open.
    """
    sessions: list = []
    test_db = app.dependency_overrides[get_db]                       # the test session (tests/conftest.py)

    async def recording_db():
        async for session in test_db():
            sessions.append(session)
            yield session

    held_while_waiting: list[bool] = []
    real_lock = analysis_api._game_analysis_lock

    @asynccontextmanager
    async def observed_lock(game_id):
        held_while_waiting.append(sessions[-1].in_transaction())
        async with real_lock(game_id):
            yield

    monkeypatch.setitem(app.dependency_overrides, get_db, recording_db)
    monkeypatch.setattr(analysis_api, "_game_analysis_lock", observed_lock)
    assert client.post(f"{API}/{finished.id}?force=true", headers=auth(token_user_1)).status_code == 200
    assert held_while_waiting == [False]


def test_the_tablebase_cache_ignores_the_move_number_but_not_the_half_move_clock(client, monkeypatch):
    calls: list[str] = []

    async def fake(fen: str) -> dict:
        calls.append(fen)
        return {"category": "win", "dtm": 17, "dtz": 17, "moves": []}

    monkeypatch.setattr(tablebase, "_fetch", fake)
    for fen in ("8/8/8/4k3/8/8/8/KQ6 w - - 0 1", "8/8/8/4k3/8/8/8/KQ6 w - - 0 57", "8/8/8/4k3/8/8/8/KQ6 w - - 30 57"):
        assert client.post("/api/v1/analysis/tablebase", json={"fen": fen}).status_code == 200
    assert len(calls) == 2   # move 57 came from the cache; another half-move clock is another question


def test_en_passant_takes_a_pawn():
    board = chess.Board(EN_PASSANT)
    move = chess.Move.from_uci("e5d6")
    assert board.is_en_passant(move)
    assert captured_piece(board, move) == chess.Piece(chess.PAWN, chess.BLACK)
    assert captured_piece(board, chess.Move.from_uci("e1e2")) is None
    assert move in _capture_moves(board)    # an undefended pawn taken en passant is a capture drill like any other
