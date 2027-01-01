"""
The tests' database sessions behave like production's (cold audit 23.12.2026, task 39.140), and a re-read that drops an
unflushed change fails the test that made it (task 39.150).

Production runs with autoflush off (src/db/session.py); the tests ran with it on, so a query flushed what production
silently dropped: a re-read under a lock (populate_existing) overwrote a new password hash, kid mode and a deletion
request, and every test of those flows passed. So every session factory of the tests is production's
make_session_factory - the shared one in conftest, the integration tests' and the ones a test builds for a second
session. Only the tests of the Celery tasks build the worker's own sessions, as src/worker/tasks.py does (autoflush on).
The tests' factory is read from the override conftest installs in the app (importing conftest again would build a second
test database).

The guard (src/db/reread_guard.py) relies on when SQLAlchemy's "refresh" event fires. The tests below pin that on a
model of their own (the conftest guard listens on the project's Base, not on it), so a SQLAlchemy upgrade that changes it
fails here instead of leaving the guard blind. Session.refresh, which the event cannot see past (it expires first), goes
through GuardedSession in every session factory (task 39.152); its tests pin that too.
"""

import contextlib
import inspect
import logging
import re
from datetime import UTC, datetime
from pathlib import Path

import pytest
from sqlalchemy import ForeignKey, String, event, select
from sqlalchemy.exc import InvalidRequestError
from sqlalchemy.ext.asyncio import create_async_engine
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship, selectinload

from src.db.reread_guard import GuardedSession, dropped_changes
from src.db.session import AsyncSessionLocal, get_session_factory, make_session_factory
from src.main import app

# The session options that change what a query flushes or what an object holds after a commit.
BEHAVIOUR_OPTIONS = ("autoflush", "expire_on_commit")
TESTS = Path(__file__).parent
SRC = TESTS.parent / "src"
# The tests of the Celery tasks: they build the worker's own sessions, as the tasks do.
WORKER_TESTS = "test_worker_"
# A session factory or a session built by hand, outside make_session_factory.
HAND_BUILT_SESSION = re.compile(r"\b(async_sessionmaker|AsyncSession)\(")
# A session factory built in the application's code.
SESSION_FACTORY = re.compile(r"\basync_sessionmaker\(")
# A password hash that must never reach the log: the guard names attributes, not their values.
SECRET_HASH = "hash-that-must-not-be-logged"


def test_the_test_sessions_flush_and_expire_like_production():
    tests_factory = app.dependency_overrides[get_session_factory]()
    assert tests_factory is not AsyncSessionLocal
    for option in BEHAVIOUR_OPTIONS:
        assert tests_factory.kw.get(option) == AsyncSessionLocal.kw.get(option), option


def test_every_session_of_the_tests_takes_productions_options():
    hand_built = [
        f"{path.relative_to(TESTS)}:{number}"
        for path in sorted(TESTS.rglob("*.py"))
        if not path.name.startswith(WORKER_TESTS)
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1)
        if HAND_BUILT_SESSION.search(line)
    ]
    assert hand_built == []
    assert "make_session_factory(engine)" in (TESTS / "integration" / "conftest.py").read_text(encoding="utf-8")


def test_the_api_engine_times_its_checkouts_with_productions_pool_settings():
    # Task 40.7 (review): regence_db_pool_get_seconds goes silent if the engine loses its pool class, with every other
    # test still green - this pins the class and the settings the API runs with.
    from src.core.config import settings
    from src.db.session import TimedQueuePool, engine

    pool = engine.sync_engine.pool
    assert isinstance(pool, TimedQueuePool)
    assert pool.size() == settings.DB_POOL_SIZE and pool._max_overflow == settings.DB_MAX_OVERFLOW
    assert pool._pre_ping is True and pool._timeout == settings.DB_POOL_TIMEOUT_S


def test_only_the_session_module_and_the_worker_build_session_factories():
    # A factory or an AsyncSession built anywhere else would miss production's options and GuardedSession (39.152).
    builders = sorted(
        path.relative_to(SRC.parent).as_posix()
        for path in SRC.rglob("*.py")
        if HAND_BUILT_SESSION.search(path.read_text(encoding="utf-8"))
    )
    assert builders == ["src/db/session.py", "src/worker/tasks.py"]


class _ProbeBase(DeclarativeBase):
    """A model base of this module alone."""


class _Row(_ProbeBase):
    __tablename__ = "reread_probe"
    id: Mapped[int] = mapped_column(primary_key=True)
    secret: Mapped[str] = mapped_column(String(40))
    note: Mapped[str | None] = mapped_column(String(40), nullable=True)


class _Child(_ProbeBase):
    __tablename__ = "reread_probe_child"
    id: Mapped[int] = mapped_column(primary_key=True)
    parent_id: Mapped[int] = mapped_column(ForeignKey("reread_probe_parent.id"))
    label: Mapped[str] = mapped_column(String(40))


class _Parent(_ProbeBase):
    """Game.moves's cascade: "all" includes "refresh-expire", and "delete-orphan" makes it reach new children too."""

    __tablename__ = "reread_probe_parent"
    id: Mapped[int] = mapped_column(primary_key=True)
    children: Mapped[list[_Child]] = relationship(cascade="all, delete-orphan", lazy="raise")


@contextlib.asynccontextmanager
async def _probe_db():
    """A session of production's factory over a new in-memory database of the probe models, with rows 1 and 2 stored."""
    engine = create_async_engine("sqlite+aiosqlite://")
    try:
        async with engine.begin() as connection:
            await connection.run_sync(_ProbeBase.metadata.create_all)
        sessions = make_session_factory(engine)
        async with sessions() as db:
            db.add_all([_Row(id=1, secret="old"), _Row(id=2, secret="old")])
            await db.commit()
        async with sessions() as db:
            yield db
    finally:
        await engine.dispose()


@contextlib.contextmanager
def _guarded_refreshes():
    """What GuardedSession hands its listeners: for each probe object a Session.refresh expires, the changes it drops."""
    seen: list[set[str]] = []

    def record(target, context, attrs):
        if isinstance(target, _ProbeBase):
            seen.append(dropped_changes(target, attrs))

    GuardedSession.refresh_listeners.append(record)
    try:
        yield seen
    finally:
        GuardedSession.refresh_listeners.remove(record)


async def _change(db, row):
    row.secret = "new"


async def _change_and_flush(db, row):
    row.secret = "new"
    await db.flush()


async def _get_fresh(db, row):
    await db.get(_Row, 1, populate_existing=True)


async def _select_fresh(db, row):
    await db.execute(select(_Row).where(_Row.id == 1), execution_options={"populate_existing": True})


async def _lock_fresh(db, row):
    await db.execute(select(_Row).where(_Row.id == 1).with_for_update().execution_options(populate_existing=True))


async def _lock_other_row(db, row):
    await db.execute(select(_Row).where(_Row.id == 2).with_for_update().execution_options(populate_existing=True))


async def _select_plain(db, row):
    await db.execute(select(_Row).where(_Row.id == 1))


async def _refresh(db, row):
    await db.refresh(row)


@pytest.mark.parametrize(
    ("change", "reread", "reported"),
    [
        (_change, _get_fresh, [{"secret"}]),
        (_change, _select_fresh, [{"secret"}]),
        (_change, _lock_fresh, [{"secret"}]),
        (_change_and_flush, _lock_fresh, [set()]),  # flushed first: the re-read returns the change itself
        (_change, _lock_other_row, []),  # another row: the changed object is not re-read
        (_change, _select_plain, []),  # no populate_existing: the session keeps the change
        (_change, _refresh, [set()]),  # Session.refresh expires first: the event sees nothing - GuardedSession does
    ],
    ids=["get", "execute options", "statement under lock", "flush first", "other row", "plain select", "refresh"],
)
async def test_the_refresh_event_reports_exactly_the_changes_a_reread_drops(change, reread, reported):
    seen: list[set[str]] = []

    def record(target, context, attrs):
        seen.append(dropped_changes(target, attrs))

    event.listen(_Row, "refresh", record)
    try:
        async with _probe_db() as db:
            row = await db.get(_Row, 1)
            await change(db, row)
            await reread(db, row)
    finally:
        event.remove(_Row, "refresh", record)
    assert seen == reported


async def _refresh_locked(db, row):
    await db.refresh(row, with_for_update=True)


async def _refresh_changed(db, row):
    await db.refresh(row, attribute_names=["secret"])


async def _refresh_other(db, row):
    await db.refresh(row, attribute_names=["note"])


async def _refresh_no_names(db, row):
    await db.refresh(row, attribute_names=[])   # SQLAlchemy reads an empty list as all of them


@pytest.mark.parametrize(
    ("change", "reread", "reported"),
    [
        (_change, _refresh, [{"secret"}]),
        (_change, _refresh_locked, [{"secret"}]),
        (_change, _refresh_changed, [{"secret"}]),
        (_change, _refresh_other, [set()]),  # only "note" is re-read: the change to "secret" survives
        (_change, _refresh_no_names, [{"secret"}]),
        (_change_and_flush, _refresh_locked, [set()]),  # flushed first: the lock re-read returns the change itself
    ],
    ids=["refresh", "refresh under lock", "refresh of the changed attribute", "refresh of another attribute",
         "refresh of no named attribute", "flush first"],
)
async def test_session_refresh_reports_the_changes_it_drops(change, reread, reported):
    # Task 39.152: Session.refresh expires the object before the "refresh" event fires, so the event cannot see what it
    # drops (the case "refresh" of the test above); GuardedSession hands the object to its listeners before the expiry.
    with _guarded_refreshes() as seen:
        async with _probe_db() as db:
            row = await db.get(_Row, 1)
            await change(db, row)
            await reread(db, row)
    assert seen == reported


async def test_a_session_refresh_reads_names_from_a_generator_once():
    # The names are read once: the listeners and the refresh both see them - a generator would serve only the first.
    with _guarded_refreshes() as seen:
        async with _probe_db() as db:
            row = await db.get(_Row, 1)
            row.secret = "new"
            await db.refresh(row, attribute_names=(name for name in ["secret"]))
            assert row.secret == "old"
    assert seen == [{"secret"}]


async def test_a_full_session_refresh_reports_what_its_cascade_drops():
    # With no attribute named, Session.refresh also expires every loaded object a "refresh-expire" cascade reaches, and
    # a new one of those leaves the session: the parent's changed list, the stored child's label, the new child.
    with _guarded_refreshes() as seen:
        async with _probe_db() as db:
            db.add(_Parent(id=1, children=[_Child(id=1, label="old")]))
            await db.commit()
            parent = (await db.execute(select(_Parent).options(selectinload(_Parent.children)))).scalar_one()
            parent.children[0].label = "changed"
            new = _Child(id=2, label="new")
            parent.children.append(new)
            await db.refresh(parent)
            assert [child.label for child in parent.children] == ["old"] and new not in db
    assert seen == [{"children"}, {"label"}, {"id", "label"}]


async def test_a_refresh_the_session_refuses_reports_nothing():
    # Session.refresh refuses an object this session does not hold before it expires anything: nothing is dropped.
    with _guarded_refreshes() as seen:
        async with _probe_db() as db:
            new = _Row(id=3, secret="new")
            db.add(new)
            with pytest.raises(InvalidRequestError):
                await db.refresh(new)
    assert seen == []


async def test_a_session_refresh_that_drops_a_change_fails_the_test(db_session, test_user_1, dropped_rereads):
    test_user_1.blitz_rating = 2999
    await db_session.refresh(test_user_1, with_for_update=True)
    assert test_user_1.blitz_rating == 1200  # the class the guard is for: the change is gone
    assert dropped_rereads == ["User (blitz_rating) at unknown"]  # no line of src/ made this re-read


async def test_a_session_refresh_that_drops_a_change_names_its_line(client, token_user_1, test_user_1, db_session,
                                                                     dropped_rereads):
    # As for a populate_existing read, the report names the src/ line of the refresh: here the withdrawal's lock re-read
    # meeting a mark set before it and never flushed - the loss of task 39.146.
    from src.models.tournament import Tournament
    from src.services import tournaments
    from tests.test_tournament_play import create

    source, first_line = inspect.getsourcelines(tournaments.withdraw)
    refresh_line = first_line + next(n for n, line in enumerate(source) if "refresh(tournament" in line)
    tournament = await db_session.get(Tournament, create(client, token_user_1)["id"])
    tournament.withdrawn_at = datetime.now(UTC)
    await tournaments.withdraw(db_session, test_user_1, tournament)
    assert dropped_rereads == [f"Tournament (withdrawn_at) at src/services/tournaments.py:{refresh_line}"]


async def test_a_failing_guard_never_fails_a_session_refresh(db_session, test_user_1, dropped_rereads, caplog,
                                                              monkeypatch):
    from src.db import reread_guard

    def broken_site():
        raise RuntimeError("the frame walk broke")

    monkeypatch.setattr(reread_guard, "reread_site", broken_site)
    test_user_1.blitz_rating = 2999
    with caplog.at_level(logging.ERROR, logger="src.db.reread_guard"):
        await db_session.refresh(test_user_1, with_for_update=True)
    assert test_user_1.blitz_rating == 1200   # the refresh ran and read the stored row
    assert "The re-read guard could not check a refreshed User" in caplog.text


def test_every_session_factory_hands_session_refresh_to_the_guard():
    from src.worker.tasks import _task_sessions

    factories = [AsyncSessionLocal, app.dependency_overrides[get_session_factory](),
                 _task_sessions(create_async_engine("sqlite+aiosqlite://"))]
    assert [factory.kw.get("sync_session_class") for factory in factories] == [GuardedSession] * 3
    # The worker builds its sessions only through _task_sessions.
    assert len(SESSION_FACTORY.findall((SRC / "worker" / "tasks.py").read_text(encoding="utf-8"))) == 1


async def test_a_dropped_change_names_its_reread_and_production_logs_no_value(
    db_session, test_user_1, dropped_rereads, caplog
):
    from src.api.websockets import _fresh_current_user

    source, first_line = inspect.getsourcelines(_fresh_current_user)
    reread_line = first_line + next(n for n, line in enumerate(source) if "populate_existing" in line)
    test_user_1.hashed_password = SECRET_HASH
    with caplog.at_level(logging.ERROR, logger="src.db.reread_guard"):
        await _fresh_current_user(db_session, test_user_1)
    assert test_user_1.hashed_password != SECRET_HASH  # the class the guard is for: the change is gone
    assert dropped_rereads == [f"User (hashed_password) at src/api/websockets.py:{reread_line}"]
    assert f"User (hashed_password) at src/api/websockets.py:{reread_line}" in caplog.text
    assert SECRET_HASH not in caplog.text


async def test_a_failing_guard_never_fails_the_query(db_session, test_user_1, dropped_rereads, caplog, monkeypatch):
    from src.api.websockets import _fresh_current_user
    from src.db import reread_guard

    def broken_site():
        raise RuntimeError("the frame walk broke")

    monkeypatch.setattr(reread_guard, "reread_site", broken_site)
    test_user_1.blitz_rating = 2999
    with caplog.at_level(logging.ERROR, logger="src.db.reread_guard"):
        fresh = await _fresh_current_user(db_session, test_user_1)
    assert fresh is test_user_1 and fresh.blitz_rating == 1200   # the query answered, with the stored row
    assert "The re-read guard could not check a refreshed User" in caplog.text
