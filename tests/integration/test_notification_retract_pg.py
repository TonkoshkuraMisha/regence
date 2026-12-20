"""
A withdrawn challenge's notification is found by its code on PostgreSQL (task 48.6): notifications.retract filters on a
JSON payload key, which SQLite (the unit tests) and PostgreSQL spell differently, so the real database runs it too.
"""

import os

import pytest
from sqlalchemy import select

from src.models.social import Notification
from src.models.user import User
from src.services import notifications

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(not os.getenv("TEST_DATABASE_URL"), reason="TEST_DATABASE_URL not set (real PostgreSQL required)"),
]


async def test_retract_removes_only_that_codes_challenge_of_those_players(pg):
    async with pg() as db:
        me, other = User(username="retract_me", hashed_password="pw"), User(username="retract_other", hashed_password="pw")
        db.add_all([me, other])
        await db.flush()
        db.add_all([
            Notification(user_id=me.id, kind="challenge", payload={"from": "a", "code": "GONE1234"}),
            Notification(user_id=me.id, kind="challenge", payload={"from": "b", "code": "KEEP1234"}),
            Notification(user_id=me.id, kind="rematch", payload={"from": "a", "code": "GONE1234"}),
            Notification(user_id=other.id, kind="challenge", payload={"from": "a", "code": "GONE1234"}),
        ])
        await db.commit()

        assert await notifications.retract(db, [me.id], "challenge", "GONE1234") == 1

        left = (await db.execute(select(Notification.user_id, Notification.kind, Notification.payload)
                                 .where(Notification.user_id.in_([me.id, other.id])))).all()
        assert sorted((uid == me.id, kind, payload["code"]) for uid, kind, payload in left) == [
            (False, "challenge", "GONE1234"), (True, "challenge", "KEEP1234"), (True, "rematch", "GONE1234")]
