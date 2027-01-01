"""
The lifecycle of a game's state in Redis (tasks 43.3 = 39.41 and 43.11 = 39.42, cold audits 07.12 and 08.12), on a real
Redis and PostgreSQL:

- an aborted game left game:{id}:state, :commands and :moves in Redis for ever (abort_game never cleared them) - every
  no-show and abort before two half-moves was a key leak (Redis keeps AOF);
- clearing a finished game deleted user:{id}:current_game unconditionally, so a player already in their next game lost
  the link to it (reconnecting found no game) - the link is removed only while it still names this game;
- restoring a game from the database wrote the whole hash with a plain HSET: when two restorations ran (a reconnect, the
  pinger, the reconcile task after Redis was lost) and a move landed between them, the later one wrote the older
  database row over it and the accepted move was gone. A restoration writes only while there is no hash.
"""

import os

import pytest

from src.models.game import Game, GameStatus
from src.models.user import User
from src.services.game_state import state_manager

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(not (os.getenv("TEST_DATABASE_URL") and os.getenv("TEST_REDIS_URL")),
                       reason="TEST_DATABASE_URL / TEST_REDIS_URL not set (real PostgreSQL and Redis required)"),
]


async def _players_and_game(pg) -> tuple[int, int, int]:
    async with pg() as db:
        white, black = User(username="life_w", hashed_password="pw"), User(username="life_b", hashed_password="pw")
        db.add_all([white, black])
        await db.flush()
        game = Game(white_player_id=white.id, black_player_id=black.id, status=GameStatus.IN_PROGRESS,
                    base_time_ms=180_000, increment_ms=0)
        db.add(game)
        await db.commit()
        return game.id, white.id, black.id


async def test_an_aborted_game_leaves_nothing_in_redis(pg, real_redis, monkeypatch):
    monkeypatch.setattr("src.services.game_state.AsyncSessionLocal", pg)
    game_id, white, black = await _players_and_game(pg)
    await state_manager.initialize_game(game_id, white, black, 180_000, 0)
    async with pg() as db:
        assert (await state_manager.abort_game(db, game_id))["status"] == "aborted"
    keys = [f"game:{game_id}:state", f"game:{game_id}:commands", f"game:{game_id}:moves",
            f"user:{white}:current_game", f"user:{black}:current_game"]
    assert [await real_redis.exists(key) for key in keys] == [0] * len(keys)
    assert not await real_redis.sismember("active_games", str(game_id))


async def test_a_finish_takes_the_state_and_its_reconciliation_entry_together(pg, real_redis, monkeypatch):
    """
    The cleanup after a finish is one MULTI on real Redis (Sentry REGENCE-API-D, 01.01.2027): the state, the logs, the
    deadline and the reconciliation entry all go. Apart, the entry outlived the state and the game was announced again.
    """
    from src.services.game_state import GAME_DEADLINES_KEY, PENDING_FINISH_KEY
    monkeypatch.setattr("src.services.game_state.AsyncSessionLocal", pg)
    game_id, white, black = await _players_and_game(pg)
    await state_manager.initialize_game(game_id, white, black, 180_000, 0)
    await state_manager.claim_game_end(game_id, "1-0", "resignation")
    assert await real_redis.zscore(PENDING_FINISH_KEY, str(game_id)) is not None
    async with pg() as db:
        await state_manager.finish_game(db, game_id, "1-0", termination="resignation")
    keys = [f"game:{game_id}:state", f"game:{game_id}:commands", f"game:{game_id}:moves"]
    assert [await real_redis.exists(key) for key in keys] == [0] * len(keys)
    assert await real_redis.zscore(PENDING_FINISH_KEY, str(game_id)) is None
    assert await real_redis.zscore(GAME_DEADLINES_KEY, str(game_id)) is None
    assert not await real_redis.sismember("active_games", str(game_id))


async def test_clearing_an_old_game_keeps_the_players_next_game(real_redis):
    await state_manager.initialize_game(7401, 71, 72, 180_000, 0)
    await real_redis.set("user:71:current_game", "7402")         # player 71 is already in the next game
    await state_manager.clear_game_state(7401)
    assert await real_redis.get("user:71:current_game") == "7402"
    assert await real_redis.get("user:72:current_game") is None


async def test_a_late_restoration_never_undoes_an_accepted_move(pg, real_redis, monkeypatch):
    monkeypatch.setattr("src.services.game_state.AsyncSessionLocal", pg)
    game_id, white, black = await _players_and_game(pg)
    assert await state_manager._recover_state_from_db(game_id) is not None      # Redis was lost: restored once
    moved = await state_manager.process_atomic_move(game_id, white, "life-1", "e2e4")
    assert moved["status"] == "success"
    # A second restoration that read the database before the move arrives now: the hash exists, it must not be written.
    await state_manager._recover_state_from_db(game_id)
    state = await state_manager.get_game_state(game_id)
    assert (int(state["state_version"]), state["moves_uci"]) == (1, "e2e4")


async def test_an_aborted_game_read_later_comes_back_finished_and_holds_nobody(pg, real_redis, monkeypatch):
    monkeypatch.setattr("src.services.game_state.AsyncSessionLocal", pg)
    game_id, white, black = await _players_and_game(pg)
    await state_manager.initialize_game(game_id, white, black, 180_000, 0)
    async with pg() as db:
        await state_manager.abort_game(db, game_id)
    state = await state_manager.get_game_state(game_id)                    # a rematch offer or the post-game chat
    assert state["status"] == "aborted"
    assert await real_redis.ttl(f"game:{game_id}:state") > 0
    assert not await real_redis.sismember("active_games", str(game_id))
    assert await real_redis.get(f"user:{white}:current_game") is None


async def test_a_restoration_overtaken_by_an_abort_writes_no_ghost_game(pg, real_redis, monkeypatch):
    """
    The review of #805: the restoration read the row while the game ran; the abort committed and cleared Redis before the
    restoration wrote. It reads the row again before writing and restores the final state - no running ghost game
    holding both players until the deadline pinger.
    """
    from sqlalchemy import update

    from src.services import arena

    monkeypatch.setattr("src.services.game_state.AsyncSessionLocal", pg)
    game_id, white, black = await _players_and_game(pg)

    async def aborted_meanwhile(db, wanted):
        async with pg() as other:
            await other.execute(update(Game).where(Game.id == wanted).values(status=GameStatus.ABORTED, result="*"))
            await other.commit()
        return {}

    monkeypatch.setattr(arena, "game_state_fields", aborted_meanwhile)
    state = await state_manager._recover_state_from_db(game_id)
    assert state is not None and state["status"] == "aborted"
    assert not await real_redis.sismember("active_games", str(game_id))
    assert [await real_redis.get(f"user:{uid}:current_game") for uid in (white, black)] == [None, None]
