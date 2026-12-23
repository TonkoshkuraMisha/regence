"""
Changes a re-read drops (task 39.150; the class of the P0 the cold audit of 23.12.2026 found, task 39.140).

API sessions do not autoflush (src/db/session.py, make_session_factory). A query that re-reads a row the session already
holds with populate_existing - a lock re-read such as db.get(Model, id, populate_existing=True) or
select(...).execution_options(populate_existing=True) - overwrites every attribute changed on that object and not yet
flushed, and the commit then stores nothing for it: a password change answered success and kept the old password.

SQLAlchemy announces each re-read of an object the session already holds with the "refresh" instance event, before it
records the re-read values as the object's new state. The attributes still listed in the object's committed_state at that
moment are the pending changes the re-read has just overwritten; dropped_changes names them. A plain re-select without
populate_existing and a re-read after a flush report none. An assignment of the value an attribute already held is
reported too: once the re-read has overwritten it, the event cannot tell it from a change, and the same cure - a flush
before the re-read - clears both. Code that re-reads a row it may have changed flushes first (email_links._lock_player,
simuls._simul).

Session.refresh is the third form (task 39.152): it expires the object before it re-reads it, which discards the pending
changes before the event fires, so the event reports none - yet a lock re-read such as db.refresh(game,
with_for_update=True) dropped a change that way (the withdrawal's mark, task 39.146). GuardedSession, the synchronous
session behind every AsyncSession the application and the worker build, hands every object such a refresh is about to
expire to the same listeners first, while the changes are still pending: the object itself and, when no attribute is
named, every loaded object a "refresh-expire" cascade reaches (cascade="all"; with "delete-orphan" too, as Game.moves
has, a new one of those even leaves the session).

Two listeners use it: production's, registered in src/db/session.py, logs each drop as an error - the model, the
attribute names and the src/ line of the re-read, never the values (a password hash is one) - so a path no test covers
still reaches Sentry; the tests' listener (tests/conftest.py) fails the test. Celery tasks open their sessions with
autoflush on (src/worker/tasks.py): a populate_existing re-read there flushes first and drops nothing, but their
Session.refresh does not flush, so their sessions are GuardedSession too.
"""

import inspect
import logging
from collections.abc import Callable, Iterable, Iterator
from types import FrameType
from typing import Any, ClassVar

import greenlet
from sqlalchemy import inspect as inspect_instance
from sqlalchemy.orm import InstanceState, Session
from sqlalchemy.orm.attributes import instance_state
from sqlalchemy.sql.selectable import ForUpdateParameter

logger = logging.getLogger(__name__)

# A re-read listener: the re-read object, the query context (None for Session.refresh) and the attributes the re-read
# loads (None - all of them) - the signature of SQLAlchemy's "refresh" instance event.
RereadListener = Callable[[object, object, Iterable[str] | None], None]

# Parts of a source path that are not the re-read itself: the database layer and the models, where the listeners live.
SKIPPED_PATHS = ("/src/db/", "/src/models/")
# How many lines of the project's own code a report names: the re-read and its caller.
SITE_DEPTH = 2


def dropped_changes(target: object, attrs: Iterable[str] | None) -> set[str]:
    """
    The attributes of target whose unflushed values the re-read just reported by a "refresh" event overwrote.
    attrs - the attributes that re-read loaded; None - all of them, as a populate_existing query loads.
    """
    pending = set(instance_state(target).committed_state)
    return pending if attrs is None else pending & set(attrs)


def _frames() -> Iterator[FrameType]:
    """
    The frames from the innermost out, across greenlets. SQLAlchemy's asyncio layer runs the ORM - and so the "refresh"
    event - in a greenlet of its own; the code that awaited the query waits in its parent greenlet, where the walk goes on.
    """
    frame = inspect.currentframe()
    runner: greenlet.greenlet | None = greenlet.getcurrent()
    while runner is not None:
        while frame is not None:
            yield frame
            frame = frame.f_back
        runner = runner.parent
        frame = runner.gr_frame if runner is not None else None


def reread_site() -> str:
    """
    Where the re-read ran: the innermost line of the project's own code on the stack (src/, outside SKIPPED_PATHS) and
    the line that called it - a lock helper such as _lock_player has many callers.
    """
    lines = []
    for frame in _frames():
        path = frame.f_code.co_filename.replace("\\", "/")
        if "/src/" in path and not any(part in path for part in SKIPPED_PATHS):
            lines.append(f"src/{path.rsplit('/src/', 1)[1]}:{frame.f_lineno}")
            if len(lines) == SITE_DEPTH:
                break
    return " from ".join(lines) or "unknown"


class GuardedSession(Session):
    """
    The synchronous session behind every AsyncSession (src/db/session.py make_session_factory, src/worker/tasks.py):
    Session.refresh hands every object it is about to expire to refresh_listeners while its unflushed changes can still
    be seen - the "refresh" event fires only after the expiry has discarded them (task 39.152). The refresh itself is
    unchanged; the listeners report, they never stop it.
    """

    refresh_listeners: ClassVar[list[RereadListener]] = []

    def refresh(self, instance: object, attribute_names: Iterable[str] | None = None,
                with_for_update: ForUpdateParameter = None) -> None:
        # Read once: the listeners and the refresh both need the names, and a generator would serve only the first.
        names = None if attribute_names is None else list(attribute_names)
        state = inspect_instance(instance, raiseerr=False)
        # Session.refresh refuses an object this session does not hold before it expires anything (_validate_persistent):
        # nothing is dropped then, and the listeners are not told.
        if isinstance(state, InstanceState) and self.identity_map.contains_state(state):
            for target, attrs in _expired_by_refresh(instance, state, names):
                for listener in self.refresh_listeners:
                    listener(target, None, attrs)
        super().refresh(instance, attribute_names=names, with_for_update=with_for_update)


def _expired_by_refresh(instance: object, state: InstanceState[Any],
                        names: list[str] | None) -> list[tuple[object, list[str] | None]]:
    """
    What Session.refresh expires (Session._expire_state), each with the attributes it loses - None, all of them: the
    named attributes of the object; with none named (None or an empty list, which SQLAlchemy reads alike), the whole
    object and every loaded object a "refresh-expire" cascade reaches - the cascade loads nothing.
    """
    if names:
        return [(instance, names)]
    cascaded = state.manager.mapper.cascade_iterator("refresh-expire", state)
    return [(instance, None), *((obj, None) for obj, _mapper, _state, _dict in cascaded)]


def log_dropped_changes(target: object, context: object, attrs: Iterable[str] | None) -> None:
    """
    Production's re-read listener, of the "refresh" event and of GuardedSession.refresh: a re-read that dropped changes
    is an error in the log, and so in Sentry. It names
    the model, the attributes and the line - never the values. The data is already lost by then; the log is how a path
    without a test is found and fixed (a flush before its re-read). It runs inside every query that refreshes an object,
    so a failure of this diagnostic itself is logged and the query goes on: a report must never fail a player's request.
    """
    try:
        dropped = dropped_changes(target, attrs)
        if dropped:
            logger.error("A re-read dropped unflushed changes of %s (%s) at %s: flush before re-reading a changed row",
                         type(target).__name__, ", ".join(sorted(dropped)), reread_site())
    except Exception:
        logger.exception("The re-read guard could not check a refreshed %s; the query goes on", type(target).__name__)
