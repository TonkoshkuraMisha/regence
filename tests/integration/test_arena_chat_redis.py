"""
The tournament chat on a real Redis (src/services/arena_chat.py): a line's id is its stream entry id, given by XADD as
it lands. Writers at once must get different ids in the order the stream holds them (a page that read up to one id asks
"since" it and must never miss a line that landed before), the stream is cut to KEEP, and it carries the chat's lifetime.
The in-memory mock proves none of this: it runs one call at a time and keeps no TTL.
"""

import asyncio
import os

import pytest

from src.services import arena_chat

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(not os.getenv("TEST_REDIS_URL"), reason="TEST_REDIS_URL not set (real Redis required)"),
]

WRITERS = 20


async def test_writers_at_once_get_numbers_in_list_order(real_redis):
    await asyncio.wait_for(asyncio.gather(*(
        arena_chat.post(5, user_id, f"p{user_id}", f"line from {user_id}") for user_id in range(1, WRITERS + 1))), 20)

    lines = await arena_chat.lines(5)
    ids = [tuple(int(part) for part in line["id"].split("-")) for line in lines]
    assert len(set(ids)) == WRITERS and ids == sorted(ids)            # unique and in the stream's order
    assert {line["from_id"] for line in lines} == set(range(1, WRITERS + 1))
    tenth = lines[9]["id"]
    assert [line["id"] for line in await arena_chat.lines(5, since=tenth)] == [line["id"] for line in lines[10:]]


async def test_the_stream_is_cut_to_keep(real_redis):
    for i in range(arena_chat.KEEP + 3):
        await arena_chat.post(7, 1, "p1", f"line {i}")
    kept = await arena_chat.lines(7)
    assert len(kept) == arena_chat.KEEP and kept[0]["text"] == "line 3"


async def test_the_chat_and_its_counter_expire(real_redis):
    await arena_chat.post(6, 1, "p1", "hello")
    assert 0 < await real_redis.ttl("arena_chat:6") <= arena_chat.TTL_S
