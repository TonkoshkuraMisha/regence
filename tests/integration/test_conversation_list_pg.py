"""
The conversation list on a real PostgreSQL (task 39.172): direct_messages.conversations skips hidden conversations,
closed accounts and children the viewer may not see in SQL, before the limit - a grouped subquery with the correspondent
as an aggregate, an outer join on hidden_conversations and the kid clause's subquery. The SQLite suite
(tests/test_direct_messages.py) proves the behaviour; this proves the same SQL on the production database.
"""

import os
from datetime import UTC, datetime

import pytest
from sqlalchemy import func, select

from src.models.social import DirectMessage, Follow, HiddenConversation
from src.models.user import User
from src.services import direct_messages as dm

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(not os.getenv("TEST_DATABASE_URL"), reason="TEST_DATABASE_URL not set (real PostgreSQL required)"),
]


async def test_the_list_skips_before_the_limit_on_postgres(pg, monkeypatch):
    monkeypatch.setattr(dm, "CONVERSATIONS", 3)
    # Oldest conversation first. "mine": the viewer wrote last, so the correspondent is the recipient.
    names = ["older", "mine", "newer", "follower_kid", "closed", "kid", "hidden"]
    async with pg() as db:
        me = User(username="list_me", hashed_password="pw")
        people = {name: User(username=f"list_{name}", hashed_password="pw") for name in names}
        db.add_all([me, *people.values()])
        await db.commit()
        for name in names:
            sender, recipient = (me, people[name]) if name == "mine" else (people[name], me)
            db.add(DirectMessage(pair_key=dm.pair_key(me.id, people[name].id), sender_id=sender.id,
                                 recipient_id=recipient.id, body=name))
            await db.flush()
        people["closed"].deletion_requested_at = datetime.now(UTC)
        people["kid"].kid_mode = True
        people["follower_kid"].kid_mode = True
        db.add(Follow(follower_id=people["follower_kid"].id, followee_id=me.id))
        db.add(HiddenConversation(user_id=me.id, other_id=people["hidden"].id,
                                  up_to_id=await db.scalar(select(func.max(DirectMessage.id)))))
        await db.commit()

        listed = await dm.conversations(db, me)

    # A child who follows the viewer stays; the closed, the hidden child and the hidden conversation take no place.
    assert [c["username"] for c in listed] == ["list_follower_kid", "list_newer", "list_mine"]
