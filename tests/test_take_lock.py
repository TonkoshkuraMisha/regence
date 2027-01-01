"""
Locks go through dialect.take_lock (task 39.247, SQLAlchemy 2.1): it runs the lock without an autoflush, so a Celery
task's pending writes are not flushed in front of the lock (tests/integration/test_lock_before_flush_pg.py proves the
deadlock that follows on PostgreSQL). A lock statement written anywhere else would bring that back unseen - SQLite runs
no advisory locks - so the guard below finds every one in src/. And take_lock turns autoflush back on after the lock:
left off, a task's populate_existing re-read would drop its changes (src/db/reread_guard.py).
"""

import re
from pathlib import Path

from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import create_async_engine
from sqlalchemy.pool import StaticPool

from src.db.dialect import take_lock
from src.models.user import User
from src.worker.tasks import _task_sessions

SRC = Path(__file__).resolve().parent.parent / "src"
LOCK_STATEMENT = re.compile(r"pg_advisory\w*\(|LOCK TABLE")  # SQL as the project writes it
# Each file allowed to spell a lock statement, with the reason. The SQL must sit inside a take_lock(...) call there.
ALLOWED = {
    "db/dialect.py": "take_lock itself and xact_lock / xact_lock_shared",
    "services/puzzle_stats.py": "LOCK TABLE puzzle_theme_stats through take_lock",
}


def test_every_lock_statement_goes_through_take_lock():
    found = {str(path.relative_to(SRC)).replace("\\", "/"): path.read_text(encoding="utf-8")
             for path in SRC.rglob("*.py")}
    spelling = {name for name, source in found.items()
                if any(LOCK_STATEMENT.search(line) and not line.lstrip().startswith("#")
                       and '"""' not in line for line in source.splitlines())}
    assert spelling <= set(ALLOWED), f"a lock statement outside take_lock: {sorted(spelling - set(ALLOWED))}"
    for name in ALLOWED:
        calls = [line for line in found[name].splitlines() if LOCK_STATEMENT.search(line) and "text(" in line]
        assert calls and all("take_lock(" in line for line in calls), (name, calls)


async def test_autoflush_is_back_on_after_the_lock():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:", poolclass=StaticPool)
    try:
        async with engine.begin() as conn:
            await conn.run_sync(User.__table__.create)
        async with _task_sessions(engine)() as db:
            db.add(User(username="pending_one", hashed_password="pw"))
            await take_lock(db, text("SELECT 1"))
            assert len(db.new) == 1                          # not flushed by the lock
            assert db.sync_session.autoflush is True
            assert await db.scalar(select(func.count()).select_from(User)) == 1   # the next statement flushes it
    finally:
        await engine.dispose()
