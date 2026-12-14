# --- FILE: tests/test_game_summary.py ---
"""Game summary (task 11.5): game type from synthetic evaluation curves, key moments, the review endpoint."""

import json

import pytest

from src.models.game import Game, GameStatus
from src.models.user import User
from src.schemas.analysis import GameSummary
from src.services.analysis_service import ANALYSIS_FORMAT_VERSION
from src.services.game_summary import summarize


def moves_from(evals: list[int], losses: dict[int, int] | None = None) -> list[dict]:
    """Review moves from evaluations after each ply (White is the odd plies). losses: ply -> cp_loss."""
    losses = losses or {}
    return [
        {"ply": ply, "color": "white" if ply % 2 else "black", "eval_cp": value, "cp_loss": losses.get(ply, 0)}
        for ply, value in enumerate(evals, start=1)
    ]


def test_domination():
    evals = [20, 30, 60, 50, 120, 110, 200, 190, 300, 280, 450, 430, 700, 690, 1000]
    assert summarize(moves_from(evals), "1-0")["kind"] == "domination"


def test_decisive_blunder_names_the_turning_point():
    evals_white_blunders = [20, 10, 30, 20, 30, 10, -380, -400, -390, -420, -500, -480]
    summary = summarize(moves_from(evals_white_blunders, {7: 390}), "0-1")
    assert summary["kind"] == "decisive_blunder"
    assert summary["turning_point_ply"] == 7
    assert summary["white"]["worst_ply"] == 7


def test_seesaw():
    evals = [0, 50, 200, 210, 180, -250, -240, -260, 300, 320, 500, 520]
    summary = summarize(moves_from(evals, {6: 430, 9: 0}), "1-0")
    assert summary["kind"] == "seesaw" and summary["lead_changes"] == 2


def test_missed_win_in_a_draw():
    evals = [0, 10, 40, 30, 350, 340, 300, 120, 60, 20, 0, 0]
    assert summarize(moves_from(evals, {8: 180}), "1/2-1/2")["kind"] == "missed_win"


def test_balanced():
    evals = [10, 0, 30, 20, -20, 10, 40, 30, 60, 50, 20, 0]
    summary = summarize(moves_from(evals), "1/2-1/2")
    assert summary["kind"] == "balanced" and summary["equal_share"] == 1.0


def test_gradual():
    # White was clearly worse in the opening (no domination), then gained an advantage without gross opponent errors.
    evals = [-120, -180, -190, -160, -120, -60, 160, 200, 260, 300, 380, 420]
    summary = summarize(moves_from(evals), "1-0")
    assert summary["kind"] == "gradual" and summary["lead_changes"] == 1


def test_key_moments_and_mate_clamp():
    evals = [20, 30, 25, -10000, 10000]
    summary = summarize(moves_from(evals, {4: 900}), "1-0")
    assert summary["black"]["worst_ply"] == 4
    assert summary["white"]["best_ply"] == 5
    assert summary["white"]["worst_ply"] is None


@pytest.mark.parametrize("moves", [[]])
def test_empty_game_has_no_summary(moves):
    assert summarize(moves, "1-0") is None


async def test_cached_analysis_comes_with_a_summary(client, db_session):
    pgn = '[Result "0-1"]\n\n1. f3 e5 2. g4 Qh4# 0-1'
    moves = [
        {"ply": 1, "move_number": 1, "color": "white", "san": "f3", "uci": "f2f3", "eval_cp": -60,
         "eval_display": "-0.6", "cp_loss": 90, "classification": "Inaccuracy", "symbol": "?!"},
        {"ply": 2, "move_number": 1, "color": "black", "san": "e5", "uci": "e7e5", "eval_cp": -50,
         "eval_display": "-0.5", "cp_loss": 0, "classification": "Best", "symbol": "!"},
        {"ply": 3, "move_number": 2, "color": "white", "san": "g4", "uci": "g2g4", "eval_cp": -10000,
         "eval_display": "#-1", "mate": -1, "cp_loss": 9950, "classification": "Blunder", "symbol": "??"},
        {"ply": 4, "move_number": 2, "color": "black", "san": "Qh4#", "uci": "d8h4", "eval_cp": -10000,
         "eval_display": "#", "cp_loss": 0, "classification": "Best", "symbol": "!"},
    ]
    body = await _cached_review(client, db_session, "sum", pgn, "0-1", moves)
    assert body["summary"]["kind"] == "decisive_blunder"
    assert body["summary"]["turning_point_ply"] == 3


async def test_the_answer_keeps_the_missed_chances(client, db_session):
    # 1...e5?! loses 200 and 2. g4 does not punish it (loses 200 too): the summary lists the missed chance, and the
    # answer's schema must carry it to the client (it used to drop the field).
    pgn = '[Result "1/2-1/2"]\n\n1. f3 e5 2. g4 Qh4# 1/2-1/2'
    moves = [
        {"ply": 1, "move_number": 1, "color": "white", "san": "f3", "uci": "f2f3", "eval_cp": 0,
         "eval_display": "0.0", "cp_loss": 0, "classification": "Best", "symbol": "!"},
        {"ply": 2, "move_number": 1, "color": "black", "san": "e5", "uci": "e7e5", "eval_cp": 200,
         "eval_display": "+2.0", "cp_loss": 200, "classification": "Blunder", "symbol": "??"},
        {"ply": 3, "move_number": 2, "color": "white", "san": "g4", "uci": "g2g4", "eval_cp": 0,
         "eval_display": "0.0", "cp_loss": 200, "classification": "Blunder", "symbol": "??"},
        {"ply": 4, "move_number": 2, "color": "black", "san": "Qh4#", "uci": "d8h4", "eval_cp": 0,
         "eval_display": "0.0", "cp_loss": 0, "classification": "Best", "symbol": "!"},
    ]
    body = await _cached_review(client, db_session, "miss", pgn, "1/2-1/2", moves)
    assert body["summary"]["missed"] == [{"ply": 3, "color": "white", "cp": 200}]


async def _cached_review(client, db_session, prefix: str, pgn: str, result: str, moves: list[dict]) -> dict:
    """A finished game between two new players with a stored current review; returns GET /analysis/game/{id}."""
    white = User(username=f"{prefix}_w", hashed_password="pw")
    black = User(username=f"{prefix}_b", hashed_password="pw")
    db_session.add_all([white, black])
    await db_session.commit()
    side = {"accuracy": 50.0, "best": 1, "good": 0, "inaccuracies": 0, "mistakes": 0, "blunders": 0, "avg_cp_loss": 0.0}
    analysis = {"format_version": ANALYSIS_FORMAT_VERSION, "engine": "test",
                "white": side, "black": side, "moves": moves}
    game = Game(white_player_id=white.id, black_player_id=black.id, status=GameStatus.COMPLETED,
                base_time_ms=180000, increment_ms=0, is_rated=False, result=result, pgn=pgn,
                analysis_json=json.dumps(analysis))
    db_session.add(game)
    await db_session.commit()
    return client.get(f"/api/v1/analysis/game/{game.id}").json()


def test_punishing_a_blunder_is_the_best_moment():
    # Scholar's mate: 3...Nf6?? is already a won position, and 4.Qxf7# is the move that exploited it.
    evals = [30, 25, 30, 40, 50, 10000, 10000]
    summary = summarize(moves_from(evals, {6: 9950}), "1-0")
    assert summary["kind"] == "decisive_blunder" and summary["turning_point_ply"] == 6
    assert summary["white"]["best_ply"] == 7


def test_missed_punishment_is_listed():
    # 3... Black blunders (-250), 4. White does not punish it (loses 230), then equal.
    evals = [20, 25, 30, 280, 50, 40, 30, 35]
    summary = summarize(moves_from(evals, {4: 250, 5: 230}), "1/2-1/2")
    assert summary["missed"] == [{"ply": 5, "color": "white", "cp": 230}]
    # Punished: no missed chance.
    assert summarize(moves_from(evals, {4: 250}), "1/2-1/2")["missed"] == []


def test_the_schema_declares_every_summary_field():
    # Guard for the class (the missed chances were dropped by the answer's schema): every field summarize returns is
    # declared in GameSummary, so a new one cannot vanish on the way to the client again.
    evals = [20, 25, 30, 280, 50, 40, 30, 35]
    summary = summarize(moves_from(evals, {4: 250, 5: 230}), "1/2-1/2")
    assert set(summary) <= set(GameSummary.model_fields)
    assert GameSummary.model_validate(summary).model_dump() == summary
