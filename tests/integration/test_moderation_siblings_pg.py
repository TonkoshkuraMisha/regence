"""
A text decision's sibling reports are overturned with it, on a real PostgreSQL (task 39.166). moderation._overturn finds
the reports the decision closed by the same text, action, moderator and time: resolve stamps them all with one value,
and the lookup is an equality of timestamptz values. SQLite keeps timestamps as text, so only this test proves the
equality holds for PostgreSQL's microsecond column, read back in a later transaction as the appeal is.
"""

import os

import pytest
from sqlalchemy import select

from src.models.moderation import Report
from src.models.social import Post
from src.models.user import User
from src.services import moderation
from tests.moderators import ACTING_MODERATOR

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(not os.getenv("TEST_DATABASE_URL"), reason="TEST_DATABASE_URL not set (real PostgreSQL required)"),
]


async def _user(db, username: str) -> User:
    user = await db.scalar(select(User).where(User.username == username))
    assert user is not None
    return user


async def test_overturning_a_text_decision_overturns_its_siblings_on_postgres(pg):
    async with pg() as db:
        db.add_all([User(username="mod_first", hashed_password="x", **ACTING_MODERATOR),
                    User(username="mod_second", hashed_password="x", **ACTING_MODERATOR),
                    User(username="author", hashed_password="x"),
                    User(username="reporter_a", hashed_password="x"), User(username="reporter_b", hashed_password="x")])
        await db.commit()
        author = await _user(db, "author")
        post = Post(author_id=author.id, body="a strong opinion")
        db.add(post)
        await db.commit()
        reports = [Report(kind="content", reporter_id=(await _user(db, name)).id, target_id=author.id, reason="abuse",
                          subject=f"post:{post.id}", message_text="rude words") for name in ("reporter_a", "reporter_b")]
        db.add_all(reports)
        await db.commit()
        decision_id, sibling_id = reports[0].id, reports[1].id
        await moderation.resolve(db, await _user(db, "mod_first"), decision_id, "chat_ban")

    async with pg() as db:
        appeal = await moderation.decision_appeal(db, await _user(db, "author"), decision_id, None)
        await moderation.resolve(db, await _user(db, "mod_second"), appeal.id, "overturn")

    async with pg() as db:
        sibling = await db.get(Report, sibling_id)
        assert sibling is not None and sibling.action == "overturn"
        assert not moderation.chat_banned(await _user(db, "author"))
