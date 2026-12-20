"""
A Celery task's soft time limit reaches its own handler (task 39.98, cold audit 18.12). The review task catches
SoftTimeLimitExceeded at its top and answers "timed_out", but the optional steps inside it (position index, personal
puzzles, a bot's rival errors) caught every Exception - and SoftTimeLimitExceeded is one - so the limit was logged as a
step failure, the task went on with the engine in hand and ran into the hard limit (SIGKILL).

Two checks: the task's real path with each step hitting the limit, and a guard over src/worker/tasks.py and every
service module it imports (the remainder of 39.98: a periodic task's loop over arenas, accounts or correspondence games
swallowed the limit the same way and ran on to the hard kill) - every `except Exception` in an async function is
preceded by a handler that lets SoftTimeLimitExceeded through. The guard reads the task module's imports, so a service a
new task calls is checked without being listed here; a module it reaches only through another is not.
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


ROOT = Path(__file__).resolve().parent.parent


def _task_modules() -> list[Path]:
    """src/worker/tasks.py and every src.services module it imports (at the top or inside a task)."""
    tasks_file = Path(inspect.getfile(tasks))
    found = {tasks_file}
    for node in ast.walk(ast.parse(tasks_file.read_text(encoding="utf-8"))):
        if not isinstance(node, ast.ImportFrom) or not (node.module or "").startswith("src.services"):
            continue
        for alias in node.names:
            for candidate in (f"{node.module}.{alias.name}", node.module):
                path = ROOT / (candidate.replace(".", "/") + ".py")
                if path.is_file():
                    found.add(path)
                    break
    return sorted(found)


def _swallowing(path: Path) -> list[str]:
    swallowing: list[str] = []
    tree = ast.parse(path.read_text(encoding="utf-8"))
    for function in (node for node in ast.walk(tree) if isinstance(node, ast.AsyncFunctionDef)):
        for block in (node for node in ast.walk(function) if isinstance(node, ast.Try)):
            for position, handler in enumerate(block.handlers):
                if (
                    handler.type is not None
                    and _catches(handler, "Exception")
                    and not any(_catches(earlier, "SoftTimeLimitExceeded") for earlier in block.handlers[:position])
                ):
                    swallowing.append(f"{path.relative_to(ROOT).as_posix()}:{handler.lineno} ({function.name})")
    return swallowing


def test_the_guard_reads_the_services_the_tasks_call():
    names = {path.relative_to(ROOT).as_posix() for path in _task_modules()}
    assert {"src/worker/tasks.py", "src/services/arena.py", "src/services/account.py",
            "src/services/correspondence.py", "src/services/bots/memory.py"} <= names


def test_every_broad_except_in_a_worker_helper_lets_the_soft_limit_through():
    """A guard for the class: a new optional step written with a bare `except Exception` fails here."""
    swallowing = [site for path in _task_modules() for site in _swallowing(path)]
    assert swallowing == [], f"except Exception swallows SoftTimeLimitExceeded in: {swallowing}"


async def test_a_periodic_loop_stops_at_the_soft_limit_instead_of_running_to_the_hard_kill(db_session, test_user_1,
                                                                                          test_user_2, monkeypatch):
    """The daily erasure skips one broken account and goes on; the time limit is not a broken account (39.98)."""
    from datetime import UTC, datetime, timedelta

    from src.services import account

    for user in (test_user_1, test_user_2):
        user.deletion_requested_at = datetime.now(UTC) - timedelta(days=365)
    await db_session.commit()
    erased: list[int] = []

    async def anonymise(db, user, now=None):
        erased.append(user.id)
        raise SoftTimeLimitExceeded()

    monkeypatch.setattr(account, "anonymise", anonymise)
    with pytest.raises(SoftTimeLimitExceeded):
        await account.purge_due(db_session)
    assert len(erased) == 1  # the loop stopped at the first account, it did not carry on to the next
