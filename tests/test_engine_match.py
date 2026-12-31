"""
Engine match of a reviewed rated game (task 58.1, src/services/engine_match.py): the pure rules of which positions count,
the stored summary and the signal; then the database path - stored once, a review request for the side that followed the
first line, none for a marked player, a light review or a second run, no evaluation of a game with a bot or an unrated
game. The race of two runs at once is proved on a
real PostgreSQL in tests/integration/test_engine_match_races.py.
"""

import json
from datetime import UTC, datetime, timedelta

import chess
import pytest
from sqlalchemy import func, select

from src.core.anticheat_thresholds import AntiCheatThresholds
from src.models.game import Game, GameStatus
from src.models.moderation import Report
from src.models.move import Move
from src.models.user import User
from src.services import engine_match
from src.services.analysis_service import ANALYSIS_FORMAT_VERSION, LIGHT_REVIEW_DEPTH, REVIEW_DEPTH
from src.services.engine_match import Position
from tests.engine_match_games import made_up_game

THRESHOLDS = AntiCheatThresholds()
OPEN = Position(choices=20, recapture=False)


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
        _entry(cutoff + 5, "black"),                                  # an obvious recapture: not
        _entry(cutoff + 6),                                           # a premove: not
        _entry(cutoff + 6, "black"),                                  # counted
    ]
    positions = [OPEN] * 10 + [Position(choices=1, recapture=False), Position(choices=20, recapture=True), OPEN, OPEN]
    times = {(cutoff + 6, "white"): None, (cutoff + 6, "black"): 5_000}
    rows = engine_match.samples(moves, positions, times, THRESHOLDS)
    assert [row.counted for row in rows] == [False, False, True, True, False, True, False, True, False, True, False,
                                             False, False, True]


def test_the_first_move_has_no_evaluation_before_it_and_does_not_count():
    rows = engine_match.samples([_entry(THRESHOLDS.opening_move_cutoff + 1)], [OPEN], {}, THRESHOLDS)
    assert rows[0].counted is False


def test_the_summary_counts_matches_losses_phases_and_time_bands():
    cutoff = THRESHOLDS.opening_move_cutoff + 1
    moves = [_entry(cutoff - 1, "black")] + [
        _entry(cutoff, phase="middlegame"),                                      # matched, fast
        _entry(cutoff + 1, uci="d2d4", cp_loss=60, phase="middlegame"),          # missed, slow
        _entry(cutoff + 2, phase="endgame"),                                     # matched, no telemetry row (no band)
        _entry(cutoff + 3, uci="g1f3", cp_loss=30, phase="endgame"),             # missed, normal
    ]
    times = {(cutoff, "white"): 1_200, (cutoff + 1, "white"): 25_000, (cutoff + 3, "white"): 3_000}
    rows = engine_match.samples(moves, [OPEN] * len(moves), times, THRESHOLDS)
    summary = engine_match.side_summary([row for row in rows if row.color == "white"])
    assert summary == {
        "positions": 4, "matched": 2, "share": 0.5, "avg_cp_loss": 22.5,
        "by_phase": {"endgame": {"positions": 2, "matched": 1}, "middlegame": {"positions": 2, "matched": 1}},
        "by_time": {"fast": {"positions": 1, "matched": 1}, "normal": {"positions": 1, "matched": 0},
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


def test_replay_counts_choices_marks_an_obvious_recapture_and_stops_at_an_illegal_move():
    line = ["e2e4", "d7d5", "e4d5", "d8d5"]
    # After exd5 the best move Qxd5 takes back on d5; Black's d5 before it took nothing.
    assert engine_match.replay(chess.Board(), line, ["e2e4", "d7d5", "e4d5", "d8d5"]) == [
        OPEN, OPEN, Position(choices=31, recapture=False), Position(choices=28, recapture=True)]
    other_best = engine_match.replay(chess.Board(), line, [None, None, None, "g8f6"])
    assert other_best is not None and other_best[3].recapture is False
    assert engine_match.replay(chess.Board(), ["e2e4", "e2e4"], [None, None]) is None
    assert engine_match.replay(chess.Board(), ["zz"], [None]) is None
    assert engine_match.replay(chess.Board(), ["e2e4", "d7d5", "e4d5"], [None, None, "zz"]) is not None


def test_the_made_up_game_gives_white_every_match_and_black_none():
    pgn, moves = made_up_game()
    positions = engine_match.replay(chess.Board(), [move["uci"] for move in moves], [move["best_move_uci"] for move in moves])
    assert positions is not None
    result = engine_match.assess(moves, positions, {}, THRESHOLDS, REVIEW_DEPTH)
    assert result["review_depth"] == REVIEW_DEPTH
    assert result["white"]["share"] == 1.0 and result["white"]["signal"] is True
    assert result["black"]["share"] == 0.0 and result["black"]["signal"] is False
    assert result["white"]["positions"] >= THRESHOLDS.engine_match_min_positions
    assert engine_match.review_context(result["white"]) == f"engine_match:100:{result['white']['positions']}"
    # A light review is stored with its depth but never signals: a shallow first line is often the natural move.
    light = engine_match.assess(moves, positions, {}, THRESHOLDS, LIGHT_REVIEW_DEPTH)
    assert light["white"]["share"] == 1.0 and light["white"]["signal"] is False


async def _game(db, *, rated: bool = True, white_bot: bool = False, white_cheater: bool = False,
                status: GameStatus = GameStatus.COMPLETED, depth: int | None = REVIEW_DEPTH,
                name: str = "em") -> tuple[Game, dict, User, User]:
    pgn, moves = made_up_game()
    white = User(username=f"{name}_white", hashed_password="pw", is_bot=white_bot, is_cheater=white_cheater)
    black = User(username=f"{name}_black", hashed_password="pw")
    db.add_all([white, black])
    await db.commit()
    game = Game(white_player_id=white.id, black_player_id=black.id, status=status, is_rated=rated, result="1-0", pgn=pgn)
    db.add(game)
    await db.commit()
    db.add_all([Move(game_id=game.id, player_id=white.id if entry["color"] == "white" else black.id,
                     move_number=entry["move_number"], notation=entry["uci"], time_taken_ms=4_000,
                     is_premove=entry["move_number"] % 7 == 0) for entry in moves])
    await db.commit()
    return game, {"depth": depth, "moves": moves}, white, black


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
async def test_a_marked_player_is_not_asked_about_again(db_session):
    game, report, _, _ = await _game(db_session, white_cheater=True)
    result = await engine_match.evaluate_game(db_session, game.id, report)
    assert result is not None and result["white"]["signal"]            # stored for the moderator's reading all the same
    assert await _reviews(db_session) == []


@pytest.mark.asyncio
async def test_a_light_review_is_stored_without_a_request(db_session):
    game, report, _, _ = await _game(db_session, depth=LIGHT_REVIEW_DEPTH)
    result = await engine_match.evaluate_game(db_session, game.id, report)
    assert result is not None and result["review_depth"] == LIGHT_REVIEW_DEPTH and not result["white"]["signal"]
    assert await _reviews(db_session) == []


@pytest.mark.asyncio
@pytest.mark.parametrize("depth", [None, "10"])
async def test_a_review_without_a_depth_is_not_evaluated(db_session, depth):
    """A static review or one stored before the depth was recorded: no evidence of what the first line was."""
    game, report, _, _ = await _game(db_session, depth=None)
    assert await engine_match.evaluate_game(db_session, game.id, dict(report, depth=depth)) is None
    await db_session.refresh(game)
    assert game.engine_match is None


@pytest.mark.asyncio
async def test_a_game_with_a_bot_is_not_evaluated(db_session):
    """In a tournament bot game hints are allowed (they cost the game): following the engine there proves nothing."""
    game, report, _, _ = await _game(db_session, white_bot=True)
    assert await engine_match.evaluate_game(db_session, game.id, report) is None
    await db_session.refresh(game)
    assert game.engine_match is None
    assert await _reviews(db_session) == []


@pytest.mark.asyncio
async def test_an_unrated_unfinished_or_unreplayable_game_is_not_evaluated(db_session):
    casual, report, _, _ = await _game(db_session, rated=False)
    assert await engine_match.evaluate_game(db_session, casual.id, report) is None
    await db_session.refresh(casual)
    assert casual.engine_match is None
    assert await engine_match.evaluate_game(db_session, 999_999, report) is None
    broken = {"depth": REVIEW_DEPTH, "moves": [dict(report["moves"][0], uci="a1a8")]}
    rated = Game(white_player_id=casual.white_player_id, black_player_id=casual.black_player_id,
                 status=GameStatus.COMPLETED, is_rated=True, result="1-0", pgn=casual.pgn)
    running = Game(white_player_id=casual.white_player_id, black_player_id=casual.black_player_id,
                   status=GameStatus.IN_PROGRESS, is_rated=True, pgn=casual.pgn)
    db_session.add_all([rated, running])
    await db_session.commit()
    assert await engine_match.evaluate_game(db_session, rated.id, broken) is None
    assert await engine_match.evaluate_game(db_session, rated.id, {"depth": REVIEW_DEPTH, "moves": []}) is None
    assert await engine_match.evaluate_game(db_session, running.id, report) is None
    assert (await db_session.execute(select(func.count()).select_from(Report))).scalar_one() == 0


SWEEP_NOW = datetime(2026, 12, 29, 12, 0, tzinfo=UTC)


async def _stored(db, game: Game, report: dict, *, finished_ago: timedelta = timedelta(hours=2)) -> int:
    """The game as the background review leaves it: the review stored, finished `finished_ago` before the sweep."""
    game.analysis_json = json.dumps(dict(report, format_version=ANALYSIS_FORMAT_VERSION, engine="Stockfish"))
    game.finished_at = SWEEP_NOW - finished_ago
    await db.commit()
    return game.id


@pytest.mark.asyncio
async def test_the_sweep_evaluates_a_stored_review_the_step_never_reached(db_session):
    game, report, white, _ = await _game(db_session)
    game_id = await _stored(db_session, game, report)
    assert await engine_match.evaluate_missed(db_session, now=SWEEP_NOW) == (1, 0, 0)
    stored = (await db_session.execute(select(Game.engine_match).where(Game.id == game_id))).scalar_one()
    assert stored is not None and stored["white"]["signal"]
    assert [target for target, _ in await _reviews(db_session)] == [white.id]
    assert await engine_match.evaluate_missed(db_session, now=SWEEP_NOW) == (0, 0, 0)   # evaluated: not picked again


@pytest.mark.asyncio
@pytest.mark.parametrize("ago", [engine_match.RETRY_GRACE - timedelta(minutes=1),
                                 engine_match.RETRY_WINDOW + timedelta(minutes=1)])
async def test_the_sweep_leaves_recent_games_to_the_review_and_old_ones_alone(db_session, ago):
    game, report, _, _ = await _game(db_session)
    await _stored(db_session, game, report, finished_ago=ago)
    assert await engine_match.evaluate_missed(db_session, now=SWEEP_NOW) == (0, 0, 0)


@pytest.mark.asyncio
async def test_the_sweep_skips_bot_games_unreviewed_stale_and_unreadable_reviews(db_session):
    bot_game, report, _, _ = await _game(db_session, white_bot=True, name="bot")
    await _stored(db_session, bot_game, report)
    unreviewed, _, _, _ = await _game(db_session, name="unrev")
    unreviewed.finished_at = SWEEP_NOW - timedelta(hours=2)
    stale, stale_report, _, _ = await _game(db_session, name="stale")
    await _stored(db_session, stale, dict(stale_report, moves=stale_report["moves"][:-1]))   # fewer moves than the record
    broken, _, _, _ = await _game(db_session, name="broken")
    broken.analysis_json, broken.finished_at = "{not json", SWEEP_NOW - timedelta(hours=2)
    await db_session.commit()
    # The bot game and the unreviewed one are not selected; the stale and the unreadable review are read and skipped.
    assert await engine_match.evaluate_missed(db_session, now=SWEEP_NOW) == (0, 0, 2)
    assert (await db_session.execute(select(func.count()).select_from(Game)
                                     .where(Game.engine_match.is_not(None)))).scalar_one() == 0


@pytest.mark.asyncio
async def test_one_failing_game_does_not_stop_the_sweep(db_session, monkeypatch):
    first, report, _, _ = await _game(db_session, name="first")
    first_id = await _stored(db_session, first, report, finished_ago=timedelta(hours=1))
    second, report2, _, _ = await _game(db_session, name="second")
    second_id = await _stored(db_session, second, report2, finished_ago=timedelta(hours=3))
    real = engine_match.evaluate_game

    async def failing_newest(db, game_id, report):
        if game_id == first_id:
            raise ConnectionError("lost")
        return await real(db, game_id, report)

    monkeypatch.setattr(engine_match, "evaluate_game", failing_newest)
    assert await engine_match.evaluate_missed(db_session, now=SWEEP_NOW) == (1, 1, 0)
    stored = dict((await db_session.execute(select(Game.id, Game.engine_match)
                                            .where(Game.id.in_([first_id, second_id])))).all())
    assert stored[first_id] is None and stored[second_id] is not None


def test_the_engine_match_sweep_is_scheduled_hourly_on_the_analysis_queue():
    from src.worker.celery_app import ACKS_LATE_TASKS, celery_app

    assert "evaluate_missed_engine_match" in {entry["task"] for entry in celery_app.conf.beat_schedule.values()}
    assert celery_app.conf.task_routes["evaluate_missed_engine_match"] == {"queue": "analysis"}
    assert "evaluate_missed_engine_match" in ACKS_LATE_TASKS


@pytest.mark.asyncio
async def test_the_games_the_review_never_reached_are_counted_not_lost(db_session):
    """Step 3: a game of the sweep's window with no stored review cannot be evaluated (no engine pass) - it is counted
    (regence_engine_match_unreviewed_games). Only the sweep's own games: rated, completed, two people, unevaluated, in
    the window; a stored review is the sweep's to evaluate, not a miss."""
    def finished(game: Game, ago: timedelta) -> None:
        game.finished_at = SWEEP_NOW - ago

    missed, _, _, _ = await _game(db_session, name="miss")
    finished(missed, timedelta(days=1))
    reviewed, report, _, _ = await _game(db_session, name="seen")
    await _stored(db_session, reviewed, report)
    against_bot, _, _, _ = await _game(db_session, white_bot=True, name="bot")
    finished(against_bot, timedelta(days=1))
    unrated, _, _, _ = await _game(db_session, rated=False, name="free")
    finished(unrated, timedelta(days=1))
    too_fresh, _, _, _ = await _game(db_session, name="fresh")
    finished(too_fresh, engine_match.RETRY_GRACE / 2)
    too_old, _, _, _ = await _game(db_session, name="old")
    finished(too_old, engine_match.RETRY_WINDOW + timedelta(days=1))
    evaluated, _, _, _ = await _game(db_session, name="done")
    finished(evaluated, timedelta(days=1))
    evaluated.engine_match = {"white": {}, "black": {}}
    await db_session.commit()

    assert await engine_match.count_unreviewed(db_session, now=SWEEP_NOW) == 1


@pytest.mark.asyncio
async def test_the_games_to_review_again_are_the_counted_ones_newest_first(db_session):
    """Step 4: the re-review run reads the same games count_unreviewed counts, newest first, up to its limit."""
    games = []
    for days, name in ((3, "older"), (1, "newer"), (2, "middle")):
        game, _, _, _ = await _game(db_session, name=name)
        game.finished_at = SWEEP_NOW - timedelta(days=days)
        games.append(game)
    reviewed, report, _, _ = await _game(db_session, name="seen")
    await _stored(db_session, reviewed, report)
    older, newer, middle = (game.id for game in games)

    assert await engine_match.unreviewed_ids(db_session, now=SWEEP_NOW) == [newer, middle, older]
    assert await engine_match.unreviewed_ids(db_session, now=SWEEP_NOW, limit=2) == [newer, middle]
    assert await engine_match.count_unreviewed(db_session, now=SWEEP_NOW) == 3
    # A game inside REREVIEW_GRACE is counted, but its own task may still come back from a lost worker: not re-sent.
    recent, _, _, _ = await _game(db_session, name="recent")
    recent.finished_at = SWEEP_NOW - engine_match.REREVIEW_GRACE / 2
    await db_session.commit()
    assert await engine_match.count_unreviewed(db_session, now=SWEEP_NOW) == 4
    assert await engine_match.unreviewed_ids(db_session, now=SWEEP_NOW) == [newer, middle, older]


def test_a_run_reads_more_games_than_can_carry_a_mark():
    """Marked games (sent in the last REREVIEW_SPACING) must not fill the read and hide the ones still to send."""
    runs_per_spacing = engine_match.REREVIEW_SPACING // timedelta(hours=1)
    assert engine_match.REREVIEW_BATCH * runs_per_spacing < engine_match.REREVIEW_SCAN


def test_the_rereview_run_is_scheduled_hourly_on_the_analysis_queue():
    from src.worker.celery_app import celery_app

    entry = celery_app.conf.beat_schedule["rereview-unreviewed-games"]
    assert entry["task"] == "rereview_unreviewed_games"
    assert entry["schedule"].minute == {53} and len(entry["schedule"].hour) == 24
    assert celery_app.conf.task_routes["rereview_unreviewed_games"] == {"queue": "analysis"}


def test_a_lost_workers_review_comes_back_before_a_rereview_is_sent():
    """A worker lost mid-review hands its message back within the visibility timeout: no second review meanwhile."""
    from src.worker.celery_app import BROKER_VISIBILITY_TIMEOUT_S

    assert engine_match.REREVIEW_GRACE.total_seconds() > BROKER_VISIBILITY_TIMEOUT_S


@pytest.mark.parametrize(("length", "fuse", "room"), [
    (None, 50, 0),                                   # Redis cannot say
    (None, 0, 0),
    (0, 0, engine_match.REREVIEW_BATCH),             # the fuse off: no review runs lighter
    (0, 50, engine_match.REREVIEW_BATCH),
    (20, 50, 5),                                     # the queue after the batch stays at half the fuse
    (25, 50, 0),
    (49, 50, 0),                                     # just under the fuse: the batch would turn it on
])
def test_the_rereview_batch_never_turns_the_fuse_on(length, fuse, room):
    assert engine_match.rereview_room(length, fuse) == room




@pytest.mark.asyncio
async def test_the_unreviewed_gauge_is_refreshed_and_a_failed_count_keeps_the_last_value(monkeypatch):
    from prometheus_client import REGISTRY

    from src.core import observability

    async def three(db, now=None):
        return 3

    monkeypatch.setattr(engine_match, "count_unreviewed", three)
    await observability.refresh_engine_match_unreviewed()
    assert REGISTRY.get_sample_value("regence_engine_match_unreviewed_games") == 3

    async def broken(db, now=None):
        raise ConnectionError("database down")

    monkeypatch.setattr(engine_match, "count_unreviewed", broken)
    await observability.refresh_engine_match_unreviewed()           # logged, /metrics still served
    assert REGISTRY.get_sample_value("regence_engine_match_unreviewed_games") == 3
