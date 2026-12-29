"""
Engine match of a reviewed rated game (task 58.1, src/services/engine_match.py): the pure rules of which positions count,
the stored summary and the signal; then the database path - stored once, a review request for the side that followed the
first line, none for a bot, a marked player, an unrated game or a second run. The race of two runs at once is proved on a
real PostgreSQL in tests/integration/test_engine_match_races.py.
"""

import chess
import pytest
from sqlalchemy import func, select

from src.core.anticheat_thresholds import AntiCheatThresholds
from src.models.game import Game, GameStatus
from src.models.moderation import Report
from src.models.move import Move
from src.models.user import User
from src.services import engine_match
from tests.engine_match_games import made_up_game

THRESHOLDS = AntiCheatThresholds()


def _entry(move_number: int, color: str = "white", *, uci: str = "e2e4", best: str | None = "e2e4", eval_cp: int = 0,
           mate: int | None = None, cp_loss: int = 0, phase: str = "middlegame") -> dict:
    return {"move_number": move_number, "color": color, "uci": uci, "best_move_uci": best, "eval_cp": eval_cp, "mate": mate,
            "cp_loss": cp_loss, "phase": phase}


def test_only_real_choices_past_the_opening_count():
    cutoff = THRESHOLDS.opening_move_cutoff
    level = _entry(cutoff, "black")                                   # sets a level evaluation before the next move
    moves = [
        _entry(cutoff),                                               # the opening: not counted
        level,
        _entry(cutoff + 1),                                           # counted
        _entry(cutoff + 1, "black", eval_cp=THRESHOLDS.engine_match_decided_cp + 1),
        _entry(cutoff + 2),                                           # decided before it (eval of the move before): not
        _entry(cutoff + 2, "black", mate=3),
        _entry(cutoff + 3),                                           # a mate announced before it: not
        _entry(cutoff + 3, "black"),
        _entry(cutoff + 4, best=None),                                # no best move known: not
        _entry(cutoff + 4, "black"),
        _entry(cutoff + 5),                                           # a forced move (one legal move): not
    ]
    choices = [20] * 10 + [1]
    rows = engine_match.samples(moves, choices, {}, THRESHOLDS)
    assert [row.counted for row in rows] == [False, False, True, True, False, True, False, True, False, True, False]


def test_the_first_move_has_no_evaluation_before_it_and_does_not_count():
    rows = engine_match.samples([_entry(THRESHOLDS.opening_move_cutoff + 1)], [20], {}, THRESHOLDS)
    assert rows[0].counted is False


def test_the_summary_counts_matches_losses_phases_and_time_bands():
    cutoff = THRESHOLDS.opening_move_cutoff + 1
    moves = [_entry(cutoff - 1, "black")] + [
        _entry(cutoff, phase="middlegame"),                                      # matched, fast
        _entry(cutoff + 1, uci="d2d4", cp_loss=60, phase="middlegame"),          # missed, slow
        _entry(cutoff + 2, phase="endgame"),                                     # matched, a premove (no time band)
        _entry(cutoff + 3, uci="g1f3", cp_loss=30, phase="endgame"),             # missed, no telemetry row
    ]
    times = {(cutoff, "white"): 1_200, (cutoff + 1, "white"): 25_000, (cutoff + 2, "white"): None}
    rows = engine_match.samples(moves, [20] * len(moves), times, THRESHOLDS)
    summary = engine_match.side_summary([row for row in rows if row.color == "white"])
    assert summary == {
        "positions": 4, "matched": 2, "share": 0.5, "avg_cp_loss": 22.5,
        "by_phase": {"endgame": {"positions": 2, "matched": 1}, "middlegame": {"positions": 2, "matched": 1}},
        "by_time": {"fast": {"positions": 1, "matched": 1}, "normal": {"positions": 0, "matched": 0},
                    "slow": {"positions": 1, "matched": 0}},
    }
    empty = engine_match.side_summary([])
    assert empty["positions"] == 0 and empty["share"] is None and empty["avg_cp_loss"] is None


def test_the_signal_needs_enough_positions_and_a_high_share():
    need, share = THRESHOLDS.engine_match_min_positions, THRESHOLDS.engine_match_share
    assert engine_match.engine_match_signal({"positions": need, "share": share}, THRESHOLDS)
    assert not engine_match.engine_match_signal({"positions": need - 1, "share": 1.0}, THRESHOLDS)
    assert not engine_match.engine_match_signal({"positions": need, "share": round(share - 0.001, 3)}, THRESHOLDS)
    assert not engine_match.engine_match_signal({"positions": 0, "share": None}, THRESHOLDS)
    strict = AntiCheatThresholds(engine_match_min_positions=40, engine_match_share=0.95)
    assert not engine_match.engine_match_signal({"positions": 39, "share": 1.0}, strict)


def test_legal_counts_replay_the_review_and_stop_at_an_illegal_move():
    assert engine_match.legal_counts(chess.Board(), ["e2e4", "e7e5"]) == [20, 20]
    assert engine_match.legal_counts(chess.Board(), ["e2e4", "e2e4"]) is None
    assert engine_match.legal_counts(chess.Board(), ["zz"]) is None


def test_the_made_up_game_gives_white_every_match_and_black_none():
    pgn, moves = made_up_game()
    choices = engine_match.legal_counts(chess.Board(), [move["uci"] for move in moves])
    result = engine_match.assess(moves, choices, {}, THRESHOLDS)
    assert result["white"]["share"] == 1.0 and result["white"]["signal"] is True
    assert result["black"]["share"] == 0.0 and result["black"]["signal"] is False
    assert result["white"]["positions"] >= THRESHOLDS.engine_match_min_positions
    assert engine_match.review_context(result["white"]) == f"engine_match:100:{result['white']['positions']}"


async def _game(db, *, rated: bool = True, white_bot: bool = False, white_cheater: bool = False,
                status: GameStatus = GameStatus.COMPLETED) -> tuple[Game, dict, User, User]:
    pgn, moves = made_up_game()
    white = User(username="em_white", hashed_password="pw", is_bot=white_bot, is_cheater=white_cheater)
    black = User(username="em_black", hashed_password="pw")
    db.add_all([white, black])
    await db.commit()
    game = Game(white_player_id=white.id, black_player_id=black.id, status=status, is_rated=rated, result="1-0", pgn=pgn)
    db.add(game)
    await db.commit()
    db.add_all([Move(game_id=game.id, player_id=white.id if entry["color"] == "white" else black.id,
                     move_number=entry["move_number"], notation=entry["uci"], time_taken_ms=4_000,
                     is_premove=entry["move_number"] % 7 == 0) for entry in moves])
    await db.commit()
    return game, {"moves": moves}, white, black


async def _reviews(db) -> list[tuple[int, str | None]]:
    return list((await db.execute(select(Report.target_id, Report.context).where(Report.kind == "cheat_review"))).all())


@pytest.mark.asyncio
async def test_a_reviewed_rated_game_is_stored_once_and_the_matching_side_reaches_a_moderator(db_session):
    game, report, white, _ = await _game(db_session)
    result = await engine_match.evaluate_game(db_session, game.id, report)
    assert result is not None and result["white"]["signal"] and not result["black"]["signal"]
    await db_session.refresh(game)
    assert game.engine_match == result
    assert result["white"]["by_time"]["normal"]["positions"] > 0          # the telemetry times were joined
    assert await _reviews(db_session) == [(white.id, engine_match.review_context(result["white"]))]
    # A second run (a retried task) evaluates nothing and asks nothing more.
    assert await engine_match.evaluate_game(db_session, game.id, report) is None
    assert len(await _reviews(db_session)) == 1


@pytest.mark.asyncio
@pytest.mark.parametrize("kind", ["bot", "cheater"])
async def test_a_bot_or_a_marked_player_is_not_asked_about(db_session, kind):
    game, report, _, _ = await _game(db_session, white_bot=kind == "bot", white_cheater=kind == "cheater")
    result = await engine_match.evaluate_game(db_session, game.id, report)
    assert result is not None and result["white"]["signal"]            # stored for the moderator's reading all the same
    assert await _reviews(db_session) == []


@pytest.mark.asyncio
async def test_an_unrated_unfinished_or_unreplayable_game_is_not_evaluated(db_session):
    casual, report, _, _ = await _game(db_session, rated=False)
    assert await engine_match.evaluate_game(db_session, casual.id, report) is None
    await db_session.refresh(casual)
    assert casual.engine_match is None
    assert await engine_match.evaluate_game(db_session, 999_999, report) is None
    broken = {"moves": [dict(report["moves"][0], uci="a1a8")]}
    rated = Game(white_player_id=casual.white_player_id, black_player_id=casual.black_player_id,
                 status=GameStatus.COMPLETED, is_rated=True, result="1-0", pgn=casual.pgn)
    running = Game(white_player_id=casual.white_player_id, black_player_id=casual.black_player_id,
                   status=GameStatus.IN_PROGRESS, is_rated=True, pgn=casual.pgn)
    db_session.add_all([rated, running])
    await db_session.commit()
    assert await engine_match.evaluate_game(db_session, rated.id, broken) is None
    assert await engine_match.evaluate_game(db_session, rated.id, {"moves": []}) is None
    assert await engine_match.evaluate_game(db_session, running.id, report) is None
    assert (await db_session.execute(select(func.count()).select_from(Report))).scalar_one() == 0
