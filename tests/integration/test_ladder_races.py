"""
The ladder forfeit on a real Redis and PostgreSQL (task 45.6, finding B-4 of the second cold pass of 08.12.2026): two
"start the next ladder game" at once (two tabs) forfeit an abandoned game once - the session is taken from Redis in one
step (GETDEL) before the loss is written, so the second start finds none. The in-memory Redis of the unit tests cannot
prove that two clients never both read the same session. A gate holds each forfeit at apply_result until the other has
arrived (up to GATE_S): before the fix both arrived and both wrote a loss.
"""

import asyncio
import os

import pytest

from src.models.user import User
from src.services import ladder
from src.services.bots import calibration

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(not os.getenv("TEST_DATABASE_URL") or not os.getenv("TEST_REDIS_URL"),
                       reason="TEST_DATABASE_URL / TEST_REDIS_URL not set (real PostgreSQL and Redis required)"),
]

GATE_S = 1.0
CALIBRATION = {"meta": {"date": "2026-11-12", "games": 10},
               "players": {"archetype:rusher": {"rating": 650, "games": 40, "ci95": 90}}}


@pytest.fixture
def gate(monkeypatch):
    """Holds each caller of ladder.apply_result until two have arrived (or GATE_S passed)."""
    arrived: list[int] = []
    both = asyncio.Event()
    original = ladder.apply_result

    async def gated(*args, **kwargs):
        arrived.append(1)
        if len(arrived) >= 2:
            both.set()
        try:
            await asyncio.wait_for(both.wait(), GATE_S)
        except TimeoutError:
            pass
        return await original(*args, **kwargs)

    monkeypatch.setattr(ladder, "apply_result", gated)


async def test_two_starts_at_once_forfeit_the_abandoned_game_once(pg, real_redis, gate, monkeypatch):
    calibration.load_calibration.cache_clear()
    monkeypatch.setattr(calibration, "load_calibration", lambda: CALIBRATION)
    async with pg() as db:
        player = User(username="ladder_racer", hashed_password="pw")
        db.add(player)
        await db.commit()
        _index, rung = await ladder.current_rung(db, player)
    session = await ladder.open_session(player.id, rung, "white")
    session.max_ply = 2  # the player made a move and abandoned the game
    await ladder._store(player.id, session)

    async def start() -> bool:
        async with pg() as db:
            return await ladder.forfeit_abandoned(db, await db.get(User, player.id)) is not None

    assert sorted(await asyncio.gather(start(), start())) == [False, True]
    async with pg() as db:
        assert (await db.get(User, player.id)).ladder_games == 1
