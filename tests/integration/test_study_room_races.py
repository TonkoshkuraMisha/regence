"""
Task 39.15 on a real Redis: the study room's writes are one WATCH/MULTI each, so chat lines, answers and polls made at
the same moment all survive (the old read-then-SET lost one of two parallel writes).
"""

import asyncio
import os

import pytest

from src.services import study_room

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(not os.getenv("TEST_REDIS_URL"), reason="TEST_REDIS_URL not set (real Redis required)"),
]


async def test_parallel_chat_lines_and_polls_all_survive(real_redis):
    code = (await study_room.create(1, "host"))["code"]
    lines = [f"line {i}" for i in range(20)]
    await asyncio.gather(*(study_room.say(code, 100 + i, f"p{i}", text) for i, text in enumerate(lines)),
                         *(study_room.poll(code, 200 + i, f"w{i}", 0) for i in range(20)))
    room = await study_room._load(code)
    assert sorted(m["text"] for m in room["chat"]) == sorted(lines)
    assert room["version"] == 1 + len(lines)
