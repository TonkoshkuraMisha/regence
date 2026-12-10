"""
A double click on the community's toggles and the newcomer's quota, on a real PostgreSQL (task 39.65, cold audit
10.12). Each runs two calls at once:

- block, follow, like and "hide the conversation" were "check, then add" over a unique key, so the second call of a
  double click failed with an IntegrityError - a 500 to the player. They are one INSERT ... ON CONFLICT now;
- a newcomer's hourly quota (civility.check_quota) was a count, then an insert: two posts at once both read the old
  count. The player's row is locked now until the post is committed.

A gate after the checked point holds the first call until the second has reached it too (or GATE_S passed), so the
race is certain; with the lock the second never reaches it in time. SQLite has no such concurrency, so only these
tests prove it.
"""

import asyncio
import os
from datetime import UTC, datetime

import pytest
from sqlalchemy import func, select

from src.core.errors import DomainError
from src.models.social import Block, DirectMessage, Follow, HiddenConversation, Post, PostLike
from src.models.user import User
from src.services import civility, direct_messages, feed
from src.services.direct_messages import pair_key

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(not os.getenv("TEST_DATABASE_URL"), reason="TEST_DATABASE_URL not set (real PostgreSQL required)"),
]

GATE_S = 1.0


async def _players(pg, *names: str, newcomer: bool = False) -> list[int]:
    async with pg() as db:
        users = [User(username=name, hashed_password="pw") for name in names]
        if newcomer:
            for user in users:
                user.created_at = datetime.now(UTC)
        db.add_all(users)
        await db.commit()
        return [u.id for u in users]


async def _twice(pg, call) -> list[str | None]:
    """The same call from two sessions at once; each result is None or the refusal code."""
    async def one() -> str | None:
        async with pg() as db:
            try:
                await call(db)
            except DomainError as error:
                return error.code
        return None
    return list(await asyncio.gather(one(), one()))


async def _count(pg, model) -> int:
    async with pg() as db:
        return int(await db.scalar(select(func.count()).select_from(model)) or 0)


async def test_double_block_follow_and_like_give_one_row_and_no_error(pg):
    me, other = await _players(pg, "dbl_me", "dbl_other")
    async with pg() as db:
        post = Post(author_id=other, body="hello")
        db.add(post)
        await db.commit()
        post_id = post.id

    async def block(db):
        await direct_messages.block(db, await db.get(User, me), await db.get(User, other))

    async def like(db):
        await feed.set_like(db, post_id, await db.get(User, me), True)

    assert await _twice(pg, block) == [None, None]
    assert await _twice(pg, like) == [None, None]
    assert (await _count(pg, Block), await _count(pg, PostLike)) == (1, 1)


async def test_double_follow_gives_one_row_and_no_error(pg):
    # The route itself (src/api/social.py follow) on the real database: two requests at once.
    me, other = await _players(pg, "dbl_follower", "dbl_followee")
    from src.api.social import follow

    async def one(db):
        await follow("dbl_followee", db, await db.get(User, me))

    assert await _twice(pg, one) == [None, None]
    assert await _count(pg, Follow) == 1


async def test_double_hide_of_a_conversation_gives_one_row(pg):
    me, other = await _players(pg, "dbl_hider", "dbl_writer")
    async with pg() as db:
        db.add(DirectMessage(sender_id=other, recipient_id=me, pair_key=pair_key(me, other), body="hi"))
        await db.commit()

    async def hide(db):
        await direct_messages.hide_conversation(db, await db.get(User, me), await db.get(User, other))
        await db.commit()

    assert await _twice(pg, hide) == [None, None]
    assert await _count(pg, HiddenConversation) == 1


async def test_a_newcomers_two_posts_at_once_keep_the_quota(pg, monkeypatch):
    [author] = await _players(pg, "dbl_newcomer", newcomer=True)
    monkeypatch.setitem(civility.QUOTAS, "post", 1)
    arrived: list[int] = []
    both = asyncio.Event()
    real_check = civility.check_quota

    async def checked_then_gated(db, user, scope):
        # Past the quota check, each request waits for the other one: without the lock both pass the old count.
        await real_check(db, user, scope)
        arrived.append(1)
        if len(arrived) >= 2:
            both.set()
        try:
            await asyncio.wait_for(both.wait(), GATE_S)
        except TimeoutError:
            pass

    monkeypatch.setattr(civility, "check_quota", checked_then_gated)

    async def post(db):
        await feed.create(db, await db.get(User, author), "first words", None)

    assert sorted(await _twice(pg, post), key=str) == [None, "posting_limited"]
    assert await _count(pg, Post) == 1
