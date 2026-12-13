# --- FILE: tests/integration/test_berserk_copy_races.py ---
"""
Task 42.17 on a real PostgreSQL: arena berserk copies the halved clock into the games row under the row lock that every
move copy takes, and never over a newer copy. A first move whose copy holds the row (locked, not yet committed) makes the
berserk copy wait; once the move commits its newer state_version, the berserk copy leaves the row as it is.
"""

import asyncio
import os
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select

from src.models.arena import Arena, ArenaGame
from src.models.game import Game, GameStatus
from src.models.user import User
from src.services import arena as arena_service
from src.services.game_state import state_manager

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(not os.getenv("TEST_DATABASE_URL"), reason="TEST_DATABASE_URL not set (real PostgreSQL required)"),
]

# Long enough for a blocked statement to show that it waits, short enough for the suite.
BLOCKED_PROBE_S = 0.5
BASE_MS = 180_000
HALF_MS = BASE_MS // 2
AFTER_MOVE_MS = HALF_MS - 1_500


async def _arena_game(pg) -> tuple[int, int]:
    now = datetime.now(UTC)
    async with pg() as db:
        white, black = User(username="berserker", hashed_password="pw"), User(username="opponent", hashed_password="pw")
        item = Arena(schedule_key="berserk-race", base_time_ms=BASE_MS, increment_ms=2_000,
                     starts_at=now - timedelta(minutes=5), ends_at=now + timedelta(minutes=40), format="arena")
        db.add_all([white, black, item])
        await db.flush()
        game = Game(white_player_id=white.id, black_player_id=black.id, status=GameStatus.IN_PROGRESS,
                    base_time_ms=BASE_MS, increment_ms=2_000, state_version=0, white_time_ms=BASE_MS)
        db.add(game)
        await db.flush()
        db.add(ArenaGame(arena_id=item.id, game_id=game.id, white_id=white.id, black_id=black.id))
        await db.commit()
        return game.id, white.id


async def test_a_move_copy_in_progress_wins_over_the_berserk_copy(pg, monkeypatch):
    game_id, white_id = await _arena_game(pg)

    async def applied(gid, user_id):
        # Redis took the berserk before the first move: version 0, the halved clock.
        return {"status": "ok", "color": "white", "state": {"state_version": 0, "white_time_ms": HALF_MS}}

    monkeypatch.setattr(state_manager, "apply_berserk", applied)
    async with pg() as moving:
        # What a first move's copy does under its lock: the row locked, version 1 with the clock after the move.
        row = (await moving.execute(select(Game).where(Game.id == game_id).with_for_update())).scalar_one()
        row.state_version, row.white_time_ms = 1, AFTER_MOVE_MS
        await moving.flush()

        async def berserk() -> None:
            async with pg() as db:
                await arena_service.berserk(db, game_id, white_id)

        pass_ = asyncio.create_task(berserk())
        await asyncio.sleep(BLOCKED_PROBE_S)
        assert not pass_.done()                 # the berserk copy waits for the move's copy instead of racing it
        await moving.commit()
        await pass_

    async with pg() as db:
        game = await db.get(Game, game_id)
        mark = (await db.execute(select(ArenaGame.white_berserk).where(ArenaGame.game_id == game_id))).scalar_one()
    assert (game.state_version, game.white_time_ms) == (1, AFTER_MOVE_MS)
    assert mark is True
