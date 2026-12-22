"""
Guard (task 39.127): the integration race tests look for a session queued on a lock only through tests/lock_probe.py.
The copies each test file had polled pg_stat_activity in one transaction, which PostgreSQL answers from one snapshot, so
a waiter that queued after the first look was never seen. A new copy would bring that back.
"""

from pathlib import Path

TESTS = Path(__file__).resolve().parent
PROBE = TESTS / "lock_probe.py"


def test_only_the_shared_probe_reads_lock_waits():
    copies = [path.relative_to(TESTS.parent).as_posix() for path in sorted(TESTS.rglob("*.py"))
              if path not in (PROBE, Path(__file__).resolve()) and "wait_event_type" in path.read_text(encoding="utf-8")]
    assert copies == [], "use tests.lock_probe.another_waits_on_a_lock instead of a copy in: " + ", ".join(copies)
