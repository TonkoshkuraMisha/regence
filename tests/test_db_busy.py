"""
A refusal by the database session limits (task 43.6: a lock waited for too long, a statement over its time) reaches the
player as "busy, retry" - 503 db_busy with Retry-After - not a 500; any other database error is still the 500 of the
logging middleware.
"""

from sqlalchemy.exc import DBAPIError

from src.api import arenas


class _Driver(Exception):
    def __init__(self, sqlstate: str):
        super().__init__(sqlstate)
        self.sqlstate = sqlstate


def _refuse(sqlstate: str):
    async def ensure_schedule(*args, **kwargs):
        raise DBAPIError("SELECT ...", {}, _Driver(sqlstate))
    return ensure_schedule


def test_a_lock_timeout_is_a_busy_refusal(client, monkeypatch):
    monkeypatch.setattr(arenas.service, "ensure_schedule", _refuse("55P03"))
    refused = client.get("/api/v1/arenas")
    assert (refused.status_code, refused.json()["detail"]["code"], refused.headers["Retry-After"]) == (503, "db_busy", "2")


def test_another_database_error_stays_a_500(client, monkeypatch):
    monkeypatch.setattr(arenas.service, "ensure_schedule", _refuse("23505"))
    failed = client.get("/api/v1/arenas")
    assert (failed.status_code, failed.json()["detail"]["code"]) == (500, "internal_error")
