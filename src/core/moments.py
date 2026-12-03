"""
Moments in time read back from the database. PostgreSQL returns timezone-aware values for DateTime(timezone=True); the
test database (SQLite) returns them naive, in UTC. as_utc makes both comparable with datetime.now(UTC). One helper for
every service instead of a private copy in each.
"""

from datetime import UTC, datetime


def as_utc(moment: datetime) -> datetime:
    """The same moment with its timezone: a naive value is taken as UTC (how this project stores every moment)."""
    return moment if moment.tzinfo is not None else moment.replace(tzinfo=UTC)
