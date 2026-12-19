# --- FILE: tests/test_position_index.py ---
"""Position index and opening table (task 16.1)."""

import re
from datetime import UTC, datetime, timedelta

import chess
import pytest

from src.models.game import Game, GameStatus
from src.services import openings, position_index


def _pgn(moves: str, result: str, fen: str | None = None) -> str:
    headers = f'[Result "{result}"]\n' + (f'[SetUp "1"]\n[FEN "{fen}"]\n' if fen else "")
    return f"{headers}\n{moves} {result}\n"


@pytest.fixture
def make_game(db_session, test_user_1, test_user_2):
    async def make(moves: str, result: str = "1-0", **extra) -> Game:
        fen = extra.pop("fen", None)
        extra.setdefault("status", GameStatus.COMPLETED)
        game = Game(white_player_id=test_user_1.id, black_player_id=test_user_2.id,
                    pgn=_pgn(moves, result, fen), result=result, **extra)
        db_session.add(game)
        await db_session.commit()
        return game
    return make


# --- openings --------------------------------------------------------------------------------------

def test_openings_table_is_complete_and_well_formed():
    table = openings._table()
    assert len(table) > 3000
    assert all(re.fullmatch(r"[A-E]\d\d", o.eco) and o.name for o in table.values())


def test_opening_by_position_recognises_transpositions():
    direct = openings.classify(["d2d4", "g8f6", "c2c4", "e7e6", "b1c3", "f8b4"])
    transposed = openings.classify(["c2c4", "e7e6", "b1c3", "g8f6", "d2d4", "f8b4"])
    assert direct == transposed and direct is not None and direct.eco == "E20"
    assert openings.classify(["e2e4", "e7e5", "g1f3", "b8c6", "f1b5"]).name == "Ruy Lopez"


def test_unknown_or_broken_moves_fall_back():
    assert openings.classify([]) is None
    assert openings.eco_code([]) == "A00"
    assert openings.classify(["e2e4", "zzzz"]).eco == "B00"   # "King's Pawn Game" up to the broken move


# --- position index ----------------------------------------------------------------------------------

async def test_moves_and_results_are_counted(db_session, make_game):
    for result in ("1-0", "1-0", "1/2-1/2", "0-1"):
        await position_index.index_game(db_session, await make_game("1. e4 e5 2. Nf3", result))
    await position_index.index_game(db_session, await make_game("1. d4 d5", "0-1"))
    await db_session.commit()
    stats = {s.move_uci: s for s in await position_index.moves_from(db_session, chess.Board())}
    assert [m for m in stats] == ["e2e4", "d2d4"]           # from most to least frequent
    e4 = stats["e2e4"]
    assert (e4.white_wins, e4.draws, e4.black_wins, e4.games) == (2, 1, 1, 4)
    board = chess.Board()
    board.push_san("e4")
    assert len(await position_index.games_through(db_session, board)) == 4


async def test_game_is_indexed_once(db_session, make_game):
    game = await make_game("1. e4 e5")
    assert await position_index.index_game(db_session, game)
    assert not await position_index.index_game(db_session, game)
    await db_session.commit()
    stats = await position_index.moves_from(db_session, chess.Board())
    assert stats[0].games == 1 and game.positions_indexed


async def test_skipped_games(db_session, make_game):
    simulation = await make_game("1. e4 e5", is_simulation=True)
    own_position = await make_game("1. e4 e5", fen="4k3/8/8/8/8/8/4P3/4K3 w - - 0 1")
    unfinished = await make_game("1. e4 e5", status=GameStatus.IN_PROGRESS)
    no_result = await make_game("1. e4 e5", "*")
    for game in (simulation, own_position, unfinished, no_result):
        await position_index.index_game(db_session, game)
    await db_session.commit()
    assert await position_index.moves_from(db_session, chess.Board()) == []


async def test_depth_and_repetitions(db_session, make_game):
    # Knights back and forth: the starting position repeats, but the game counts once in it; the index goes no further
    # than 30 plies.
    shuffle = " ".join(f"{2 * i + 1}. Nf3 Nf6 {2 * i + 2}. Ng1 Ng8" for i in range(10))
    game = await make_game(shuffle, "1/2-1/2")
    await position_index.index_game(db_session, game)
    await db_session.commit()
    stats = await position_index.moves_from(db_session, chess.Board())
    assert [(s.move_uci, s.games) for s in stats] == [("g1f3", 1)]
    assert len(await position_index.games_through(db_session, chess.Board())) == 1
    parsed = position_index.plies_of(game.pgn)
    assert parsed is not None and len(parsed[1]) == position_index.MAX_PLIES


def test_position_key_fits_signed_bigint():
    key = position_index.position_key(chess.Board())
    assert -(1 << 63) <= key < (1 << 63)


# --- the sweep of games the analysis task missed (task 45.20, F-1) -----------------------------------------------------

NOW = datetime(2026, 12, 10, 12, 0, tzinfo=UTC)


async def test_the_sweep_indexes_a_game_the_task_missed_and_leaves_a_fresh_one(db_session, make_game):
    # Before: a failed indexing in the analysis task was logged and never retried - the explorer undercounted for good.
    missed = await make_game("1. e4 e5", finished_at=NOW - timedelta(hours=2))
    fresh = await make_game("1. d4 d5", finished_at=NOW - timedelta(minutes=10))     # still the task's
    legacy = await make_game("1. c4 e5", finished_at=None)
    simulation = await make_game("1. e4 c5", finished_at=NOW - timedelta(hours=2), is_simulation=True)
    missed_id, fresh_id, legacy_id, simulation_id = missed.id, fresh.id, legacy.id, simulation.id

    assert await position_index.index_missed(db_session, now=NOW) == (2, 0)
    assert await position_index.index_missed(db_session, now=NOW) == (0, 0)          # once only
    flags = {game_id: (await db_session.get(Game, game_id, populate_existing=True)).positions_indexed
             for game_id in (missed_id, fresh_id, legacy_id, simulation_id)}
    assert flags == {missed_id: True, fresh_id: False, legacy_id: True, simulation_id: False}
    assert {s.move_uci for s in await position_index.moves_from(db_session, chess.Board())} == {"e2e4", "c2c4"}


async def test_one_failing_game_does_not_stop_the_sweep(db_session, make_game, monkeypatch):
    broken = await make_game("1. e4 e5", finished_at=NOW - timedelta(hours=2))
    good = await make_game("1. d4 d5", finished_at=NOW - timedelta(hours=2))
    broken_id, good_id = broken.id, good.id
    real = position_index.index_by_id

    async def flaky(db, game_id):
        if game_id == broken_id:
            raise RuntimeError("deadlock detected")
        return await real(db, game_id)

    monkeypatch.setattr(position_index, "index_by_id", flaky)
    assert await position_index.index_missed(db_session, now=NOW) == (1, 1)
    assert (await db_session.get(Game, good_id, populate_existing=True)).positions_indexed
    assert not (await db_session.get(Game, broken_id, populate_existing=True)).positions_indexed   # next hour again


def test_the_sweep_is_scheduled_on_the_analysis_queue():
    from src.worker.celery_app import celery_app

    assert "index_missed_positions" in {entry["task"] for entry in celery_app.conf.beat_schedule.values()}
    assert celery_app.conf.task_routes["index_missed_positions"] == {"queue": "analysis"}


def test_only_the_locked_path_indexes_a_game():
    # Review of #793: the archive script called index_game on rows read earlier, without the lock, while the hourly
    # sweep could index the same game - counted twice. Every caller goes through index_by_id now.
    from pathlib import Path

    root = Path(__file__).resolve().parents[1]
    callers = sorted(
        str(path.relative_to(root)) for folder in ("src", "scripts") for path in (root / folder).rglob("*.py")
        if re.search(r"\bindex_game\(", path.read_text(encoding="utf-8"))
    )
    assert callers == [str(Path("src/services/position_index.py"))]


async def test_the_soft_time_limit_ends_the_sweep_instead_of_counting_a_failure(db_session, make_game, monkeypatch):
    """Task 39.98: the sweep's per-game except swallowed the Celery soft limit and ran on to the hard kill."""
    from celery.exceptions import SoftTimeLimitExceeded

    for moves in ("1. e4 e5", "1. d4 d5"):
        await make_game(moves, finished_at=NOW - timedelta(hours=2))
    seen: list[int] = []

    async def over_the_limit(db, game_id):
        seen.append(game_id)
        raise SoftTimeLimitExceeded()

    monkeypatch.setattr(position_index, "index_by_id", over_the_limit)
    with pytest.raises(SoftTimeLimitExceeded):
        await position_index.index_missed(db_session, now=NOW)
    assert len(seen) == 1
