"""
Test-only ways to put a game's Redis state in a shape (task 39.216, Redis key audit 27.12): plain writes that skip every
rule of src/services/game_state.py. They used to be StateManager methods with no caller in src/, and a plain write there
could recreate a game hash without its lifetime; production writes go through a move, a claim or _update_if_in_progress.
"""

import json

from src.core.types import JsonObject
from src.services.game_state import state_manager


async def set_state_fields(game_id: int, updates: JsonObject) -> None:
    """Writes fields into the game's hash as they are given (stringified), without checking the game's status."""
    await state_manager.redis.hset(state_manager._get_key(game_id), mapping={k: str(v) for k, v in updates.items()})


async def add_move_row(game_id: int, move_data: JsonObject) -> None:
    """Appends a telemetry row to game:{id}:moves, as a move does in its own transaction; finish_game moves it to the db."""
    await state_manager.redis.rpush(f"game:{game_id}:moves", json.dumps(move_data))
