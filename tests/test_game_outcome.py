# --- FILE: tests/test_game_outcome.py ---
"""
Task 35.3: a game's result and termination reason are one checked pair. The registry (src/models/game_outcome.py)
allows exactly the pairs of the standard's appendix B; finish_game refuses any other pair before writing, the database
CHECK refuses it as a second line, legacy spellings are written as registry codes, fivefold repetition and the 75-move
rule have their own reasons, and repetitions are found from the UCI move list even when the PGN cannot be replayed.
"""

import chess
import pytest
from prometheus_client import REGISTRY
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from src.models.game import Game, GameStatus
from src.models.game_outcome import (
    ALLOWED_RESULTS,
    InvalidOutcome,
    Termination,
    from_chess,
    normalize,
    validate,
)
from src.models.user import User
from src.services.game_engine import GameEngine, restore_board, terminal_outcome
from src.services.game_state import state_manager

ALL_RESULTS = ("1-0", "0-1", "1/2-1/2", "*")
# Knights out and back: four plies that repeat the start position.
KNIGHT_DANCE = ["g1f3", "g8f6", "f3g1", "f6g8"]


@pytest.mark.parametrize("reason", list(Termination))
def test_every_reason_allows_exactly_its_results(reason):
    for result in ALL_RESULTS:
        if result in ALLOWED_RESULTS[reason]:
            assert validate(result, reason.value) is reason
        else:
            with pytest.raises(InvalidOutcome):
                validate(result, reason.value)


def test_legacy_and_python_chess_spellings_map_to_registry_codes():
    assert normalize("agreement") is Termination.DRAW_AGREEMENT
    assert normalize("threefold_repetition") is Termination.THREEFOLD_REPETITION
    assert from_chess(chess.Termination.FIVEFOLD_REPETITION) is Termination.FIVEFOLD_REPETITION
    with pytest.raises(InvalidOutcome):
        normalize("draw")


def test_fivefold_repetition_and_the_75_move_rule_have_their_own_reasons():
    board = chess.Board()
    for _ in range(4):
        for uci in KNIGHT_DANCE:
            board.push_uci(uci)
    assert terminal_outcome(board) == ("1/2-1/2", Termination.FIVEFOLD_REPETITION)

    rook_ending = chess.Board("8/8/8/4k3/8/8/8/R3K3 w - - 150 120")
    assert terminal_outcome(rook_ending) == ("1/2-1/2", Termination.SEVENTY_FIVE_MOVE_RULE)
    # A position that is not over is not a draw by some generic reason.
    assert terminal_outcome(chess.Board()) is None


def test_repetition_is_found_from_the_uci_list_even_when_the_pgn_is_damaged():
    board = chess.Board()
    for uci in KNIGHT_DANCE * 2:
        board.push_uci(uci)
    restored = restore_board(board.fen(), "garbage that is not a game", moves_uci=" ".join(KNIGHT_DANCE * 2))
    assert restored.is_repetition(3)


def test_a_move_extends_the_uci_list():
    ok, data = GameEngine.process_move(chess.STARTING_FEN, "e2e4", "", moves_uci="")
    assert ok and data["new_moves_uci"] == "e2e4"
    ok, data = GameEngine.process_move(data["new_fen"], "e7e5", data["new_pgn"], moves_uci=data["new_moves_uci"])
    assert ok and data["new_moves_uci"] == "e2e4 e7e5"


async def _game(db_session) -> Game:
    white = User(username="w_outcome", hashed_password="pw", bullet_rating=1500, blitz_rating=1500,
                 rapid_rating=1500, classical_rating=1500)
    black = User(username="b_outcome", hashed_password="pw", bullet_rating=1500, blitz_rating=1500,
                 rapid_rating=1500, classical_rating=1500)
    db_session.add_all([white, black])
    await db_session.commit()
    game = Game(white_player_id=white.id, black_player_id=black.id, status=GameStatus.IN_PROGRESS,
                base_time_ms=180000, increment_ms=0, is_rated=False)
    db_session.add(game)
    await db_session.commit()
    return game


async def test_finish_game_refuses_a_pair_the_registry_does_not_allow(db_session):
    game = await _game(db_session)
    with pytest.raises(InvalidOutcome):
        await state_manager.finish_game(db_session, game.id, "1-0", termination="stalemate")
    await db_session.refresh(game)
    assert game.status == GameStatus.IN_PROGRESS and game.result is None


async def test_finish_game_writes_a_legacy_spelling_as_the_registry_code(db_session, no_celery_publish):
    game = await _game(db_session)
    await state_manager.finish_game(db_session, game.id, "1/2-1/2", termination="agreement")
    await db_session.refresh(game)
    assert (game.result, game.termination) == ("1/2-1/2", "draw_agreement")


FINISH_PHASES = ("redis_read", "game_lock", "player_locks", "writes", "commit", "cleanup")


def _phase_counts() -> dict[str, float]:
    return {phase: REGISTRY.get_sample_value("regence_game_finish_phase_seconds_count", {"phase": phase}) or 0.0
            for phase in FINISH_PHASES}


async def test_a_recorded_finish_times_each_of_its_phases_once(db_session, no_celery_publish):
    # Task 40.7: every step of recording a result is timed, so a load test names the step a slow finish waits in; a
    # repeated call records nothing and times nothing.
    game = await _game(db_session)
    before = _phase_counts()
    await state_manager.finish_game(db_session, game.id, "1-0", termination="resignation")
    assert _phase_counts() == {phase: count + 1 for phase, count in before.items()}
    await state_manager.finish_game(db_session, game.id, "1-0", termination="resignation")
    assert _phase_counts() == {phase: count + 1 for phase, count in before.items()}


async def test_the_database_check_refuses_a_decisive_result_with_a_draw_reason(db_session):
    game = await _game(db_session)
    game_id = game.id
    game.result, game.termination = "1-0", "stalemate"
    with pytest.raises(IntegrityError):
        await db_session.commit()
    await db_session.rollback()

    # An imported game with a result but no recorded reason is allowed.
    game = await db_session.get(Game, game_id)
    game.result, game.termination = "1-0", None
    await db_session.commit()


def test_a_bot_game_drawn_by_agreement_is_stored_with_the_registry_code(client, token_user_1, db_session):
    res = client.post(
        "/api/v1/bots/save-game",
        json={"bot_id": "morphy", "player_color": "white", "result": "1/2-1/2", "moves_uci": ["e2e4", "e7e5"],
              "termination": "agreement"},
        headers={"Authorization": f"Bearer {token_user_1}"},
    )
    assert res.status_code == 200

    claimed_mate = client.post(
        "/api/v1/bots/save-game",
        json={"bot_id": "morphy", "player_color": "white", "result": "1-0", "moves_uci": ["e2e4", "e7e5"],
              "termination": "checkmate"},
        headers={"Authorization": f"Bearer {token_user_1}"},
    )
    assert claimed_mate.status_code == 422


async def test_the_stored_bot_game_has_the_draw_agreement_code(client, token_user_1, db_session):
    client.post(
        "/api/v1/bots/save-game",
        json={"bot_id": "morphy", "player_color": "white", "result": "1/2-1/2", "moves_uci": ["e2e4", "e7e5"],
              "termination": "agreement"},
        headers={"Authorization": f"Bearer {token_user_1}"},
    )
    stored = (await db_session.execute(select(Game).order_by(Game.id.desc()))).scalars().first()
    assert stored is not None and stored.termination == "draw_agreement"
