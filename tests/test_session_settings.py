"""
The tests' database sessions behave like production's (cold audit 23.12.2026, task 39.140). Production runs with
autoflush off (src/db/session.py); the tests ran with it on, so a query flushed what production silently dropped: a
re-read under a lock (populate_existing) overwrote a new password hash, kid mode and a deletion request, and every
test of those flows passed. The settings that change what a query sees must match. The tests' factory is read from the
override conftest installs in the app (importing conftest again would build a second test database).
"""

from src.db.session import AsyncSessionLocal, get_session_factory
from src.main import app

# The session options that change what a query flushes or what an object holds after a commit.
BEHAVIOUR_OPTIONS = ("autoflush", "expire_on_commit")


def test_the_test_sessions_flush_and_expire_like_production():
    tests_factory = app.dependency_overrides[get_session_factory]()
    assert tests_factory is not AsyncSessionLocal
    for option in BEHAVIOUR_OPTIONS:
        assert tests_factory.kw.get(option) == AsyncSessionLocal.kw.get(option), option
