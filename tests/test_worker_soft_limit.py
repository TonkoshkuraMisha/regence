"""
A Celery task's soft time limit reaches its own handler (task 39.98, cold audit 18.12). The review task catches
SoftTimeLimitExceeded at its top and answers "timed_out", but the optional steps inside it (position index, personal
puzzles, a bot's rival errors) caught every Exception - and SoftTimeLimitExceeded is one - so the limit was logged as a
step failure, the task went on with the engine in hand and ran into the hard limit (SIGKILL).

Two checks: the task's real path with each step hitting the limit, and a guard over src/worker/tasks.py - every
`except Exception` in an async helper is preceded by a handler that lets SoftTimeLimitExceeded through.
"""

import ast
import asyncio
import inspect
from pathlib import Path

import pytest
from celery.exceptions import SoftTimeLimitExceeded
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from src.models.base import Base
from src.models.game import Game, GameStatus
from src.models.user import User
from src.services import personal_puzzles, position_index
from src.services.analysis_service import analysis_service
from src.services.bots import memory as bot_memory
from src.worker import tasks

PGN = '[Event "t"]\n[Result "1-0"]\n\n1. e4 e5 2. Qh5 Nc6 3. Bc4 Nf6 4. Qxf7# 1-0'


async def _one_game(url: str) -> int:
    engine = create_async_engine(url)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    async with async_sessionmaker(engine, expire_on_commit=False)() as db:
        white, black = User(username="limit_w", hashed_password="pw"), User(username="limit_b", hashed_password="pw")
        db.add_all([white, black])
        await db.commit()
        game = Game(
            white_player_id=white.id,
            black_player_id=black.id,
            status=GameStatus.COMPLETED,
            result="1-0",
            base_time_ms=180000,
            increment_ms=0,
            is_rated=True,
            pgn=PGN,
        )
        db.add(game)
        await db.commit()
        game_id = game.id
    await engine.dispose()
    return game_id


@pytest.mark.parametrize(
    "module, step",
    [
        (position_index, "index_by_id"),
        (personal_puzzles, "extract_for_game"),
        (bot_memory, "record_rival_errors"),
    ],
)
def test_the_soft_limit_in_any_review_step_ends_the_task_as_timed_out(tmp_path, monkeypatch, module, step):
    url = f"sqlite+aiosqlite:///{(tmp_path / 'worker.db').as_posix()}"
    game_id = asyncio.run(_one_game(url))
    monkeypatch.setattr(tasks, "_task_database_url", lambda: url)

    async def review(db, gid, force=False):
        return {"game_id": gid, "moves": []}

    async def over_the_limit(*args, **kwargs):
        raise SoftTimeLimitExceeded()

    monkeypatch.setattr(analysis_service, "analyze_full_game", review)
    for other_module, other_step in (
        (position_index, "index_by_id"),
        (personal_puzzles, "extract_for_game"),
        (bot_memory, "record_rival_errors"),
    ):
        if (other_module, other_step) != (module, step):
            monkeypatch.setattr(other_module, other_step, lambda *a, **k: asyncio.sleep(0))
    monkeypatch.setattr(module, step, over_the_limit)

    assert tasks.analyze_game_task(game_id) == {"game_id": game_id, "status": "timed_out"}


def _catches(handler: ast.ExceptHandler, name: str) -> bool:
    kinds = handler.type.elts if isinstance(handler.type, ast.Tuple) else [handler.type]
    return any(isinstance(kind, ast.Name) and kind.id == name for kind in kinds)


def test_every_broad_except_in_a_worker_helper_lets_the_soft_limit_through():
    """A guard for the class: a new optional step written with a bare `except Exception` fails here."""
    tree = ast.parse(Path(inspect.getfile(tasks)).read_text(encoding="utf-8"))
    swallowing: list[str] = []
    for function in (node for node in ast.walk(tree) if isinstance(node, ast.AsyncFunctionDef)):
        for block in (node for node in ast.walk(function) if isinstance(node, ast.Try)):
            for position, handler in enumerate(block.handlers):
                if (
                    handler.type is not None
                    and _catches(handler, "Exception")
                    and not any(_catches(earlier, "SoftTimeLimitExceeded") for earlier in block.handlers[:position])
                ):
                    swallowing.append(f"{function.name}:{handler.lineno}")
    assert swallowing == [], f"except Exception swallows SoftTimeLimitExceeded in: {swallowing}"
