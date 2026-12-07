# --- FILE: tests/integration/test_bot_save_races.py ---
"""
Task 41.44 on a real PostgreSQL: two copies of one bot game save at once (a repeat sent while the first is still being
written) - the unique client_save_id lets one game through and the other request answers with that same game.
"""

import asyncio
import os

import pytest
from sqlalchemy import func, select

from src.api import bots
from src.models.game import Game
from src.models.user import User

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(not os.getenv("TEST_DATABASE_URL"), reason="TEST_DATABASE_URL not set (real PostgreSQL required)"),
]


async def test_two_copies_of_one_save_write_one_game(pg, monkeypatch):
    monkeypatch.setattr(bots, "schedule_game_analysis_in_background", lambda game_id: None)
    async with pg() as db:
        user = User(username="race_saver", hashed_password="pw")
        db.add(user)
        await bots._get_or_create_bot_user(db, "morphy")       # the bot's user exists, as after its first game
        await db.commit()
        user_id = user.id
    payload = bots.BotGameSaveRequest(bot_id="morphy", player_color="black", result="0-1",
                                      moves_uci=["f2f3", "e7e5", "g2g4", "d8h4"], save_id="race-save-0001")

    async def save() -> int:
        async with pg() as db:
            return (await bots.save_bot_game(payload, db, await db.get(User, user_id))).game_id

    first, second = await asyncio.gather(save(), save())

    assert first == second
    async with pg() as db:
        assert await db.scalar(select(func.count()).select_from(Game).where(Game.client_save_id == "race-save-0001")) == 1
