"""
The timed drill run on a real Redis (task 45.7, finding D-6 of the second cold pass of 08.12.2026): two answers to the
same exercise at once (a double click, two tabs, a script) score it once. The run is read and written under WATCH, so
the second answer finds the exercise already scored and is refused (timed_run_not_active), as a late repeat always was.
The in-memory Redis of the unit tests ignores WATCH, so only this test proves it. A gate holds each answer after it has
read the run until the other has read it too (up to GATE_S): before the fix both added a point.
"""

import asyncio
import json
import os

import pytest

from src.models.user import User
from src.services import generated_drills as drills
from src.services.puzzles import PuzzleError

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(not os.getenv("TEST_REDIS_URL"), reason="TEST_REDIS_URL not set (real Redis required)"),
]

GATE_S = 1.0


def _gate(monkeypatch) -> None:
    """Hold each reader of the run (generated_drills._load_run) until two have read it (or GATE_S passed)."""
    arrived: list[int] = []
    both = asyncio.Event()
    original = drills._load_run

    async def gated(*args, **kwargs):
        run = await original(*args, **kwargs)
        arrived.append(1)
        if len(arrived) >= 2:
            both.set()
        try:
            await asyncio.wait_for(both.wait(), GATE_S)
        except TimeoutError:
            pass
        return run

    monkeypatch.setattr(drills, "_load_run", gated)


async def test_two_answers_to_one_exercise_score_it_once(real_redis, monkeypatch):
    player = User(id=4501, username="drill_racer", hashed_password="pw")
    kind, piece, level = next(iter(drills.seeds())).split(".")
    await drills.start_run(player, kind, piece, int(level))
    drill, _view = await drills.next_in_run(player)
    moves = drills.full_line(drill)
    _gate(monkeypatch)

    async def submit() -> str:
        try:
            await drills.answer(player, drill.key, moves, in_run=True)
            return "scored"
        except PuzzleError as refused:
            return refused.code

    assert sorted(await asyncio.gather(submit(), submit())) == ["scored", "timed_run_not_active"]
    run = json.loads(await real_redis.get(drills._run_key(player.id)))
    assert (run["solved"], run["mistakes"], run["current"]) == (1, 0, None)
