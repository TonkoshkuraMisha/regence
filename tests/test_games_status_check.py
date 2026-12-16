# --- FILE: tests/test_games_status_check.py ---
"""
The status of a game agrees with its outcome (task 42.17, CHECK ck_games_status_outcome and ck_games_turn, the model
and migration e8b3d6f1a9c4 freeze the same SQL): what the database refuses, and the half states a finish and an abort
pass through inside one transaction, which it must accept.
"""

import pytest
from sqlalchemy.exc import IntegrityError

from src.models.game import STATUS_OUTCOME_SQL, Game, GameStatus


async def _write(db, white, black, **fields) -> None:
    db.add(Game(white_player_id=white.id, black_player_id=black.id, pgn="", **fields))
    await db.commit()


@pytest.mark.parametrize(("fields", "constraint"), [
    ({"status": GameStatus.COMPLETED}, "ck_games_status_outcome"),
    ({"status": GameStatus.COMPLETED, "result": "*", "termination": "aborted"}, "ck_games_status_outcome"),
    ({"status": GameStatus.ABORTED, "result": "1-0", "termination": "resignation"}, "ck_games_status_outcome"),
    ({"status": GameStatus.ABORTED, "result": "1/2-1/2"}, "ck_games_status_outcome"),
    ({"status": GameStatus.IN_PROGRESS, "turn": "x"}, "ck_games_turn"),
])
async def test_the_database_refuses_a_status_that_contradicts_the_outcome(db_session, test_user_1, test_user_2, fields,
                                                                          constraint):
    with pytest.raises(IntegrityError, match=constraint):
        await _write(db_session, test_user_1, test_user_2, **fields)
    await db_session.rollback()


@pytest.mark.parametrize("fields", [
    {"status": GameStatus.COMPLETED, "result": "1-0", "termination": "checkmate"},
    {"status": GameStatus.COMPLETED, "result": "1/2-1/2"},                 # an imported game: no recorded reason
    {"status": GameStatus.COMPLETED, "result": "*"},                       # an imported game the source left open
    {"status": GameStatus.ABORTED, "result": "*", "termination": "aborted"},
    {"status": GameStatus.ABORTED},                                        # the abort sets the status first; a Swiss stub
    {"status": GameStatus.IN_PROGRESS, "result": "0-1", "termination": "resignation"},  # the finish sets the result first
    {"status": GameStatus.IN_PROGRESS, "turn": "b"},
])
async def test_the_database_accepts_every_state_the_code_writes(db_session, test_user_1, test_user_2, fields):
    await _write(db_session, test_user_1, test_user_2, **fields)


def test_the_migration_freezes_the_model_sql():
    from importlib import import_module
    migration = import_module("migrations.versions.e8b3d6f1a9c4_games_status_outcome_check")
    assert migration.CONSTRAINTS["ck_games_status_outcome"] == STATUS_OUTCOME_SQL
