"""
The retry branches of the WATCH/MULTI loops (task 43.17): the in-memory Redis double now fails the next transactions with
WatchError on request (conflict_next_watched), as a concurrent writer would - a loop must try again and still apply its
change, or give up with its own code after its retry budget, never apply it twice or lose it.
"""

import json

import pytest

from src.core.errors import DomainError
from src.db import redis as redis_module
from src.services import puzzles, study_room
from src.services.game_state import state_manager


async def test_a_conflict_on_the_game_link_is_retried_and_the_link_still_goes():
    await redis_module.redis_client.set("user:5:current_game", "77")
    redis_module.redis_client.conflict_next_watched(2)
    await state_manager.forget_current_game(5, 77)
    assert await redis_module.redis_client.get("user:5:current_game") is None
    assert redis_module.redis_client.watch_conflicts == 0


async def test_a_study_room_change_survives_conflicts_and_gives_up_after_its_budget(monkeypatch):
    room = await study_room.create(1, "host")
    redis_module.redis_client.conflict_next_watched(3)
    said = await study_room.say(room["code"], 2, "guest", "hello")
    assert [line["text"] for line in said["chat"]] == ["hello"]           # applied once, not lost, not doubled

    monkeypatch.setattr(study_room, "MUTATE_BACKOFF_S", 0)
    redis_module.redis_client.conflict_next_watched(study_room.MUTATE_RETRIES + 1)
    with pytest.raises(DomainError) as busy:
        await study_room.say(room["code"], 2, "guest", "again")
    assert busy.value.code == "study_busy"
    stored = json.loads(await redis_module.redis_client.get(study_room._key(room["code"])))
    assert [line["text"] for line in stored["chat"]] == ["hello"]


async def test_a_puzzle_claim_retried_after_a_conflict_still_claims_once():
    key = puzzles._session_key("user:9")
    session = {"puzzle_id": 11}
    await redis_module.redis_client.set(key, json.dumps(session))
    redis_module.redis_client.conflict_next_watched(1)
    assert await puzzles._claim_session("user:9", 11) is not None
    assert await puzzles._claim_session("user:9", 11) is None             # claimed: a second finish gets nothing
