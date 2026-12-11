"""
The post-game follow-up runs off the socket's message loop (task 43.13, P2-05): the anti-cheat, the next Swiss round and
the analysis queue used to be awaited inside the connection's serial loop after game_over, so the player's next
messages - pong included - waited behind seconds of work. The follow-up now starts it in the background and returns at
once; the work still runs, and a shutdown waits for it (settle_followups).
"""

import asyncio

from src.services.game_state import state_manager


async def test_the_follow_up_returns_at_once_and_the_work_still_runs(monkeypatch):
    monkeypatch.setattr(state_manager, "followups_inline", False)
    release, done = asyncio.Event(), []

    async def slow_after_finish(game_id, rated):
        await release.wait()
        done.append(game_id)

    async def recorded(db, game_id, result, termination, final_pgn=None):
        return {"_rated": True, "_recorded": True}

    monkeypatch.setattr(state_manager, "_after_finish", slow_after_finish)
    monkeypatch.setattr(state_manager, "_record_finish", recorded)
    _, followup = await state_manager.finish_game_deferred(None, 77, "1-0", "resignation")
    await asyncio.wait_for(followup(), 0.5)           # the socket's loop goes on at once
    assert done == []
    release.set()
    await asyncio.wait_for(state_manager.settle_followups(), 1)
    assert done == [77]
