"""Win trading (task 41.6): the pure rule (src/services/rating_abuse_rules.py) and the daily sweep over the database
(src/services/rating_abuse.py) - who is asked about, who is not, and that a request opens once."""

from dataclasses import replace
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import func, select

from src.core.anticheat_thresholds import AntiCheatThresholds
from src.models.game import Game, GameStatus
from src.models.moderation import Report
from src.models.move import Move
from src.models.user import User
from src.services import rating_abuse
from src.services.rating_abuse_rules import PairGame, win_trading

T = AntiCheatThresholds()
GAINER, GIVER = 1, 2
NOW = datetime(2026, 12, 30, 12, 0, tzinfo=UTC)


def _won_by(winner: int, *, plies: int = 10, points: int = 8, white: int = GAINER) -> PairGame:
    black = GIVER if white == GAINER else GAINER
    delta = {winner: points, (GIVER if winner == GAINER else GAINER): -points}
    return PairGame(white_id=white, black_id=black, winner_id=winner, white_delta=delta[white],
                    black_delta=delta[black], plies=plies)


def _poured(count: int = 8) -> list[PairGame]:
    """count short games, all won by GAINER, half of them as Black."""
    return [_won_by(GAINER, white=GAINER if i % 2 else GIVER) for i in range(count)]


def test_short_lopsided_games_that_carry_points_match():
    verdict = win_trading(_poured(), T)
    assert verdict is not None
    assert (verdict.beneficiary_id, verdict.donor_id, verdict.games, verdict.wins, verdict.points) == (GAINER, GIVER, 8, 8, 64)
    assert verdict.context() == f"win_trading:8:64:{GIVER}"


def test_too_few_games_do_not_match():
    assert win_trading(_poured(T.win_trading_min_games - 1), T) is None


def test_an_even_score_does_not_match():
    games = _poured(6) + [_won_by(GIVER), _won_by(GIVER), replace(_won_by(GAINER), winner_id=None)]
    assert win_trading(games, T) is None     # 6 of 9 = 67 % < 80 %


def test_long_real_games_do_not_match():
    """A strong player who beats a friend in full games is not asked about: the points were won, not handed over."""
    assert win_trading([replace(game, plies=80) for game in _poured()], T) is None


def test_the_short_share_is_inclusive_at_its_boundary():
    half = [replace(game, plies=80) if i % 2 else game for i, game in enumerate(_poured())]
    assert win_trading(half, T) is not None                  # 4 of 8 short = exactly 50 %
    assert win_trading([replace(half[0], plies=80)] + half[1:], T) is None


def test_few_points_do_not_match():
    assert win_trading([_won_by(GAINER, points=2) for _ in range(8)], T) is None    # 16 < 40


def test_a_missing_delta_counts_as_no_points():
    games = [replace(game, white_delta=None, black_delta=None) for game in _poured()]
    assert win_trading(games, T) is None


def test_the_thresholds_come_from_the_block():
    assert win_trading(_poured(), AntiCheatThresholds(win_trading_min_games=9)) is None
    assert win_trading(_poured(), AntiCheatThresholds(win_trading_min_points=65)) is None


async def _players(db, *names: str, bot: str | None = None) -> list[User]:
    users = [User(username=name, hashed_password="pw", is_bot=name == bot) for name in names]
    db.add_all(users)
    await db.commit()
    return users


async def _game(db, white: User, black: User, winner: User | None, *, plies: int = 10, points: int = 8,
                ago: timedelta = timedelta(days=1), rated: bool = True, simulation: bool = False,
                status: GameStatus = GameStatus.COMPLETED) -> None:
    game = Game(white_player_id=white.id, black_player_id=black.id, status=status, is_rated=rated, is_simulation=simulation,
                result="1-0" if winner is white else "0-1", winner_id=winner.id if winner else None,
                white_rating_delta=points if winner is white else -points,
                black_rating_delta=points if winner is black else -points, finished_at=NOW - ago)
    db.add(game)
    await db.commit()
    db.add_all([Move(game_id=game.id, player_id=white.id if ply % 2 == 0 else black.id, move_number=ply // 2 + 1,
                     notation="e2e4", time_taken_ms=2_000) for ply in range(plies)])
    await db.commit()


async def _reviews(db) -> list[tuple[int, str | None]]:
    return list((await db.execute(select(Report.target_id, Report.context).where(Report.kind == "cheat_review"))).all())


async def _pour(db, gainer: User, giver: User, count: int = 8, **kwargs) -> None:
    for i in range(count):
        white, black = (gainer, giver) if i % 2 else (giver, gainer)
        await _game(db, white, black, gainer, **kwargs)


@pytest.mark.asyncio
async def test_the_sweep_asks_about_the_gainer_once(db_session):
    gainer, giver, honest = await _players(db_session, "wt_gain", "wt_give", "wt_honest")
    await _pour(db_session, gainer, giver)
    await _pour(db_session, honest, giver, count=8, plies=90)       # full games: points won, not handed over
    assert await rating_abuse.sweep(db_session, now=NOW) == rating_abuse.SweepResult(pairs=2, matched=1, opened=1)
    assert await _reviews(db_session) == [(gainer.id, f"win_trading:8:64:{giver.id}")]
    # The next day's sweep over the same games asks nothing new, also once the moderator closed the request.
    report = (await db_session.execute(select(Report))).scalar_one()
    report.status, report.resolved_at = "resolved", NOW
    await db_session.commit()
    assert (await rating_abuse.sweep(db_session, now=NOW + timedelta(days=1))).skipped == 1
    assert await db_session.scalar(select(func.count()).select_from(Report)) == 1


@pytest.mark.asyncio
async def test_the_sweep_skips_bots_unrated_old_games_and_a_marked_player(db_session):
    gainer, giver, bot = await _players(db_session, "wt_g2", "wt_v2", "wt_bot", bot="wt_bot")
    await _pour(db_session, bot, giver)                                     # against a bot
    await _pour(db_session, gainer, giver, rated=False)                     # unrated
    await _pour(db_session, gainer, giver, ago=rating_abuse.WINDOW + timedelta(hours=1))   # out of the window
    await _pour(db_session, gainer, giver, simulation=True)                 # a tournament simulation
    await _pour(db_session, gainer, giver, status=GameStatus.IN_PROGRESS)   # not completed
    assert await rating_abuse.sweep(db_session, now=NOW) == rating_abuse.SweepResult()
    await _pour(db_session, gainer, giver)
    gainer.is_cheater = True
    await db_session.commit()
    assert await rating_abuse.sweep(db_session, now=NOW) == rating_abuse.SweepResult(pairs=1, matched=1, skipped=1)
    assert await _reviews(db_session) == []


@pytest.mark.asyncio
async def test_another_open_request_is_not_doubled_and_is_logged(db_session, caplog):
    import logging

    from src.services import moderation

    gainer, giver = await _players(db_session, "wt_g3", "wt_v3")
    await _pour(db_session, gainer, giver)
    await moderation.flag_for_review(db_session, gainer, None, "engine_match:93:30")
    await db_session.commit()
    with caplog.at_level(logging.INFO):
        result = await rating_abuse.sweep(db_session, now=NOW)
    assert result == rating_abuse.SweepResult(pairs=1, matched=1, already_open=1)
    assert await _reviews(db_session) == [(gainer.id, "engine_match:93:30")]
    assert f"Win trading by user {gainer.id}" in caplog.text


def test_the_sweep_is_scheduled_daily_on_the_analysis_queue():
    from src.worker.celery_app import ACKS_LATE_TASKS, celery_app

    assert "review_win_trading" in {entry["task"] for entry in celery_app.conf.beat_schedule.values()}
    assert celery_app.conf.task_routes["review_win_trading"] == {"queue": "analysis"}
    assert "review_win_trading" in ACKS_LATE_TASKS
