"""
A rating change outside PvP is never lost (task 43.14, P2-15), on a real PostgreSQL: a tournament result, a forfeit or a
withdrawal reads the player's rating, changes it and commits; two of them at once (or one racing a PvP finish, which
locks the players' rows) both read the same value and one change was lost. tournaments.locked_rated_user reads the row
under its lock, so the second waits for the first's commit. A gate holds the first change before its commit.
"""

import asyncio
import os
from types import SimpleNamespace

import pytest

from src.models.user import User
from src.services import tournaments

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(not os.getenv("TEST_DATABASE_URL"), reason="TEST_DATABASE_URL not set (real PostgreSQL required)"),
]


def _played() -> SimpleNamespace:
    """A tournament game against a 1500 opponent at 3+2 (blitz) - all apply_rating reads."""
    return SimpleNamespace(tournament=SimpleNamespace(base_time_ms=180_000, increment_ms=2_000), color="white",
                           opponent=SimpleNamespace(rating=1500))


async def test_two_rating_changes_at_once_are_both_kept(pg):
    async with pg() as db:
        player = User(username="rated_racer", hashed_password="pw")
        db.add(player)
        await db.commit()
        player_id = player.id
    first_read = asyncio.Event()

    async def change(hold: bool) -> None:
        async with pg() as db:
            if not hold:
                await first_read.wait()                 # the second starts once the first holds the row
            user = await tournaments.locked_rated_user(db, player_id)
            if hold:
                first_read.set()
                await asyncio.sleep(0.4)                # the second, if not blocked, reads the old count meanwhile
            tournaments.apply_rating(user, _played(), "0-1")
            await db.commit()

    await asyncio.gather(change(True), change(False))
    async with pg() as db:
        assert (await db.get(User, player_id)).blitz_games_played == 2
