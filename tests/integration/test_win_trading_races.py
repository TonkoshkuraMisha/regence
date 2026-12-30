"""
The win-trading sweep (task 41.6, src/services/rating_abuse.py) on a real PostgreSQL: its pair grouping (CASE over the
two player columns) runs there, and two sweeps at once - a retried task and a second worker - open one review request.
Both read "not asked lately" before either writes (a gate holds each until the other has reached it), so only the
INSERT ... ON CONFLICT on the unique open review keeps the second from opening another. SQLite does not run the two
sessions at once, so only this test proves it.
"""

import asyncio
import os
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select

from src.models.game import Game, GameStatus
from src.models.moderation import Report
from src.models.move import Move
from src.models.user import User
from src.services import rating_abuse

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(not os.getenv("TEST_DATABASE_URL"), reason="TEST_DATABASE_URL not set (real PostgreSQL required)"),
]

GATE_S = 1.0


async def _poured_pair(pg, now: datetime) -> tuple[int, int]:
    """Eight short rated games of two people, all won by the first, colours alternating. Returns (gainer, giver)."""
    async with pg() as db:
        gainer = User(username="race_gain", hashed_password="pw")
        giver = User(username="race_give", hashed_password="pw")
        db.add_all([gainer, giver])
        await db.commit()
        for i in range(8):
            white, black = (gainer, giver) if i % 2 else (giver, gainer)
            game = Game(white_player_id=white.id, black_player_id=black.id, status=GameStatus.COMPLETED, is_rated=True,
                        result="1-0" if white is gainer else "0-1", winner_id=gainer.id,
                        white_rating_delta=8 if white is gainer else -8, black_rating_delta=8 if black is gainer else -8,
                        finished_at=now - timedelta(hours=i + 1))
            db.add(game)
            await db.commit()
            db.add_all([Move(game_id=game.id, player_id=white.id if ply % 2 == 0 else black.id,
                             move_number=ply // 2 + 1, notation="e2e4", time_taken_ms=2_000) for ply in range(10)])
            await db.commit()
        return gainer.id, giver.id


async def test_two_sweeps_at_once_open_one_request(pg, monkeypatch):
    now = datetime.now(UTC)
    gainer_id, giver_id = await _poured_pair(pg, now)
    reached = asyncio.Event()
    arrivals = 0
    real_asked_lately = rating_abuse._asked_lately

    async def gated(db, user_id, since):
        nonlocal arrivals
        answer = await real_asked_lately(db, user_id, since)
        arrivals += 1
        if arrivals == 2:
            reached.set()
        await asyncio.wait_for(reached.wait(), GATE_S * 5)   # both read "not asked" before either writes
        return answer

    monkeypatch.setattr(rating_abuse, "_asked_lately", gated)

    async def run() -> rating_abuse.SweepResult:
        async with pg() as db:
            return await rating_abuse.sweep(db, now=now)

    results = await asyncio.gather(run(), run())
    assert sorted(result.opened for result in results) == [0, 1]
    async with pg() as db:
        rows = (await db.execute(select(Report.target_id, Report.context).where(Report.kind == "cheat_review"))).all()
    assert [tuple(row) for row in rows] == [(gainer_id, f"win_trading:8:64:{giver_id}")]
