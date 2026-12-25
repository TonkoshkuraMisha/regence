# --- FILE: tests/test_review_engine_start.py ---
"""
A review the engine did not start for (task 39.177, cold audit 25.12.2026). Where a Stockfish binary is installed but
fails to start (EngineUnavailableError: a failed spawn under memory pressure, a pool closed by a stopping worker), the
review falls back to the static evaluator so a player who asked still gets one. That review used to be stored in
games.analysis_json for good: is_current_analysis never looked at the engine, so the weak review (no coach comments)
stayed until a forced recompute, and the background task built personal puzzles and a bot's rival errors from it.

The invariant now: a stored review is an engine review wherever an engine is installed. Each failure scenario of the
mini-spec has its test here - the player's request (service and HTTP), a forced recompute over an engine review, a static
review stored before the fix, a machine with no engine at all (unchanged: its static review is the only one and is kept),
an imported game, and the background review of a site game and of an imported game (retried like a busy pool, nothing
stored, no puzzles and no rival errors built). The class guard: every function that writes a review into an
analysis_json column checks is_fallback_review first.
"""
import ast
import asyncio
import json
from contextlib import contextmanager
from pathlib import Path

import chess
import chess.engine
from celery.exceptions import Retry
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from src.models.base import Base
from src.models.game import Game, GameStatus
from src.models.imported_game import ImportedGame
from src.models.user import User
from src.services import analysis_service as analysis_module
from src.services import game_import, personal_puzzles, position_index
from src.services.analysis_service import (
    STATIC_ENGINE_LABEL,
    analysis_service,
    is_current_analysis,
    is_fallback_review,
)
from src.services.bots import memory as bot_memory
from src.services.engine_pool import EngineFailedError, EngineUnavailableError
from src.worker import tasks

SHORT_PGN = '[Result "1-0"]\n\n1. e4 e5 2. Qh5 Nc6 3. Bc4 Nf6 4. Qxf7# 1-0\n'
ENGINE_NAME = "FakeFish"


class _FakeEngine:
    """Stub engine: +30 for White and the best move e2e4 everywhere."""

    id = {"name": ENGINE_NAME}

    def analyse(self, board, limit):
        return {"score": chess.engine.PovScore(chess.engine.Cp(30), chess.WHITE), "pv": [chess.Move.from_uci("e2e4")]}


def _installed_engine(monkeypatch, *, starts: bool) -> None:
    """An installed binary (this file stands in for it) whose pool hands out the stub engine or fails to start one."""

    class Pool:
        @contextmanager
        def acquire(self, *args, **kwargs):
            if not starts:
                raise EngineUnavailableError("Failed to start the engine")
            yield _FakeEngine()

    monkeypatch.setattr(analysis_module, "resolve_stockfish_path", lambda *a, **k: __file__)
    monkeypatch.setattr(analysis_module, "get_engine_pool", lambda path: Pool())


def _no_engine(monkeypatch) -> None:
    """A machine with no Stockfish binary at all (development without the download)."""
    monkeypatch.setattr(analysis_module, "resolve_stockfish_path", lambda *a, **k: None)


async def _finished_game(db_session, white: User, black: User) -> Game:
    game = Game(white_player_id=white.id, black_player_id=black.id, status=GameStatus.COMPLETED, base_time_ms=180000,
                increment_ms=0, is_rated=False, result="1-0", pgn=SHORT_PGN)
    db_session.add(game)
    await db_session.commit()
    return game


def _stored_engine(raw: str | None) -> str | None:
    """The engine label of a stored review, or None when nothing is stored."""
    return json.loads(raw)["engine"] if raw else None


def _review_writers() -> list[tuple[str, str, str]]:
    """(file, function, source) of every function under src/ that assigns something other than None to .analysis_json."""
    writers = []
    for path in sorted(Path("src").rglob("*.py")):
        source = path.read_text(encoding="utf-8")
        for node in ast.walk(ast.parse(source)):
            if not isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
                continue
            for inner in ast.walk(node):
                if (isinstance(inner, ast.Assign) and not (isinstance(inner.value, ast.Constant) and inner.value.value is None)
                        and any(isinstance(t, ast.Attribute) and t.attr == "analysis_json" for t in inner.targets)):
                    writers.append((path.as_posix(), node.name, ast.get_source_segment(source, node) or ""))
                    break
    return writers


def test_every_writer_of_a_stored_review_checks_the_fallback_first():
    writers = _review_writers()
    assert {(path, name) for path, name, _ in writers} >= {
        ("src/services/analysis_service.py", "analyze_full_game"), ("src/services/game_import.py", "analyze")}
    unchecked = [f"{path}:{name}" for path, name, body in writers if "is_fallback_review(" not in body]
    assert not unchecked, f"a review written without is_fallback_review (task 39.177): {unchecked}"


def test_the_rule_names_a_static_review_only_where_an_engine_is_installed(monkeypatch):
    engine_review = {"engine": "Stockfish 17.1"}
    static_review = {"engine": STATIC_ENGINE_LABEL}
    _no_engine(monkeypatch)
    assert not is_fallback_review(static_review)       # no binary: the static review is the only one there is
    assert not is_fallback_review(engine_review)
    _installed_engine(monkeypatch, starts=True)
    assert is_fallback_review(static_review)
    assert not is_fallback_review(engine_review)
    assert not is_fallback_review(None) and not is_fallback_review([static_review])


async def test_a_review_the_engine_did_not_start_for_is_answered_but_not_stored(
        db_session, test_user_1, test_user_2, monkeypatch):
    game = await _finished_game(db_session, test_user_1, test_user_2)
    _installed_engine(monkeypatch, starts=False)
    report = await analysis_service.analyze_full_game(db_session, game.id)
    assert report["engine"] == STATIC_ENGINE_LABEL and len(report["moves"]) == 7    # the player still gets a review
    await db_session.refresh(game)
    assert game.analysis_json is None
    # The engine is back: the next request computes with it and stores the engine's review.
    _installed_engine(monkeypatch, starts=True)
    assert (await analysis_service.analyze_full_game(db_session, game.id))["engine"] == ENGINE_NAME
    await db_session.refresh(game)
    assert _stored_engine(game.analysis_json) == ENGINE_NAME


async def test_a_forced_recompute_the_engine_did_not_start_for_keeps_the_stored_engine_review(
        db_session, test_user_1, test_user_2, monkeypatch):
    game = await _finished_game(db_session, test_user_1, test_user_2)
    _installed_engine(monkeypatch, starts=True)
    await analysis_service.analyze_full_game(db_session, game.id)
    _installed_engine(monkeypatch, starts=False)
    report = await analysis_service.analyze_full_game(db_session, game.id, force=True)
    assert report["engine"] == STATIC_ENGINE_LABEL
    await db_session.refresh(game)
    assert _stored_engine(game.analysis_json) == ENGINE_NAME


async def test_a_static_review_is_kept_without_an_engine_and_recomputed_once_one_is_installed(
        db_session, test_user_1, test_user_2, monkeypatch):
    game = await _finished_game(db_session, test_user_1, test_user_2)
    _no_engine(monkeypatch)
    static = await analysis_service.analyze_full_game(db_session, game.id)
    await db_session.refresh(game)
    assert _stored_engine(game.analysis_json) == STATIC_ENGINE_LABEL
    assert is_current_analysis(static, SHORT_PGN)
    # The same stored review where an engine is installed (or one stored before task 39.177): stale, recomputed.
    _installed_engine(monkeypatch, starts=True)
    assert not is_current_analysis(static, SHORT_PGN)
    assert (await analysis_service.analyze_full_game(db_session, game.id))["engine"] == ENGINE_NAME
    await db_session.refresh(game)
    assert _stored_engine(game.analysis_json) == ENGINE_NAME


async def test_the_player_gets_the_static_review_and_the_game_page_offers_a_new_one(
        client, db_session, test_user_1, test_user_2, monkeypatch):
    game = await _finished_game(db_session, test_user_1, test_user_2)
    _installed_engine(monkeypatch, starts=False)
    res = client.post(f"/api/v1/analysis/game/{game.id}")
    assert res.status_code == 200 and res.json()["engine"] == STATIC_ENGINE_LABEL
    assert client.get(f"/api/v1/analysis/game/{game.id}").json() is None    # nothing stored: a new review is offered
    _installed_engine(monkeypatch, starts=True)
    assert client.post(f"/api/v1/analysis/game/{game.id}").json()["engine"] == ENGINE_NAME
    assert client.get(f"/api/v1/analysis/game/{game.id}").json()["engine"] == ENGINE_NAME


async def test_an_imported_game_review_the_engine_did_not_start_for_is_not_stored(db_session, test_user_1, monkeypatch):
    game = ImportedGame(user_id=test_user_1.id, source="lichess", external_id="start39177", color="white",
                        pgn=SHORT_PGN, result="1-0")
    db_session.add(game)
    await db_session.commit()
    _installed_engine(monkeypatch, starts=False)
    report = await game_import.analyze(db_session, game)
    assert report["engine"] == STATIC_ENGINE_LABEL
    await db_session.refresh(game)
    assert game.analysis_json is None
    game.analysis_json = json.dumps(report)          # as one stored before the fix
    await db_session.commit()
    assert game_import.cached_analysis(game) is None
    _installed_engine(monkeypatch, starts=True)
    assert (await game_import.analyze(db_session, game))["engine"] == ENGINE_NAME
    await db_session.refresh(game)
    assert _stored_engine(game.analysis_json) == ENGINE_NAME


# --- The background review: the worker's real path on its own SQLite file -------------------------


async def _worker_db(url: str) -> tuple[int, int]:
    """A file database with one finished site game and one imported game of the same player; returns their ids."""
    engine = create_async_engine(url)
    try:
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        async with async_sessionmaker(engine, expire_on_commit=False)() as db:
            white, black = User(username="start_w", hashed_password="pw"), User(username="start_b", hashed_password="pw")
            db.add_all([white, black])
            await db.commit()
            game = Game(white_player_id=white.id, black_player_id=black.id, status=GameStatus.COMPLETED,
                        base_time_ms=180000, increment_ms=0, is_rated=True, result="1-0", pgn=SHORT_PGN)
            imported = ImportedGame(user_id=white.id, source="lichess", external_id="bg39177", color="white",
                                    pgn=SHORT_PGN, result="1-0")
            db.add_all([game, imported])
            await db.commit()
            return game.id, imported.id
    finally:
        await engine.dispose()


async def _stored(url: str, model: type[Game] | type[ImportedGame], row_id: int) -> str | None:
    engine = create_async_engine(url)
    try:
        async with async_sessionmaker(engine)() as db:
            return (await db.execute(select(model.analysis_json).where(model.id == row_id))).scalar_one()
    finally:
        await engine.dispose()


def _retries_recorded(monkeypatch, task) -> list[tuple[type[BaseException], int]]:
    """Replaces the task's retry with one that records the exception type and countdown, then retries as Celery does."""
    retried: list[tuple[type[BaseException], int]] = []

    def retry(exc, countdown):
        retried.append((type(exc), countdown))
        raise Retry(exc=exc, when=countdown)

    monkeypatch.setattr(task, "retry", retry)
    return retried


def test_a_background_review_the_engine_did_not_start_for_is_retried_and_builds_nothing(tmp_path, monkeypatch):
    url = f"sqlite+aiosqlite:///{(tmp_path / 'worker.db').as_posix()}"
    game_id, _ = asyncio.run(_worker_db(url))
    monkeypatch.setattr(tasks, "_task_database_url", lambda: url)
    monkeypatch.setattr(position_index, "index_by_id", lambda *a, **k: asyncio.sleep(0))
    built: list[str] = []
    monkeypatch.setattr(personal_puzzles, "extract_for_game", lambda *a, **k: built.append("puzzles") or asyncio.sleep(0))
    monkeypatch.setattr(bot_memory, "record_rival_errors",
                        lambda *a, **k: built.append("rival errors") or asyncio.sleep(0))
    retried = _retries_recorded(monkeypatch, tasks.analyze_game_task)
    _installed_engine(monkeypatch, starts=False)

    assert tasks.analyze_game_task.apply(args=(game_id,)).state == "RETRY"
    assert retried == [(EngineFailedError, tasks.ENGINE_BUSY_RETRY_S)]
    assert built == []
    assert asyncio.run(_stored(url, Game, game_id)) is None


def test_a_background_imported_review_the_engine_did_not_start_for_is_retried_and_builds_nothing(tmp_path, monkeypatch):
    url = f"sqlite+aiosqlite:///{(tmp_path / 'worker.db').as_posix()}"
    _, imported_id = asyncio.run(_worker_db(url))
    monkeypatch.setattr(tasks, "_task_database_url", lambda: url)
    built: list[str] = []
    monkeypatch.setattr(personal_puzzles, "extract_for_imported",
                        lambda *a, **k: built.append("puzzles") or asyncio.sleep(0, result=0))
    retried = _retries_recorded(monkeypatch, tasks.analyze_imported_game_task)
    _installed_engine(monkeypatch, starts=False)

    assert tasks.analyze_imported_game_task.apply(args=(imported_id,)).state == "RETRY"
    assert retried == [(EngineFailedError, tasks.ENGINE_BUSY_RETRY_S)]
    assert built == []
    assert asyncio.run(_stored(url, ImportedGame, imported_id)) is None
