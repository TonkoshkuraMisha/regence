# --- FILE: tests/test_arena_edges.py ---
"""Arena: edge cases of helper functions — a foreign or unknown game, stale pairing-wait records."""

import time

import pytest

from src.core.errors import DomainError
from src.db import redis as redis_module
from src.services import arena


async def test_waiting_ids_drops_stale_entries():
    key = arena._wait_key(77)
    now = time.time()
    await redis_module.redis_client.hset(key, mapping={"1": str(now), "2": str(now - arena.WAIT_TTL_S - 5)})
    assert await arena.waiting_ids(77) == {1}
    assert set(await redis_module.redis_client.hgetall(key)) == {"1"}


async def test_waiting_ids_within_a_shorter_window_keeps_the_older_marks():
    # The house bots (task 41.36) ask only for those whose page is still asking; the others stay for people.
    key = arena._wait_key(79)
    now = time.time()
    await redis_module.redis_client.hset(key, mapping={"1": str(now), "2": str(now - 10)})
    assert await arena.waiting_ids(79, within_s=3.5) == {1}
    assert await arena.waiting_ids(79) == {1, 2}


async def test_leave_waiting_removes_the_player():
    await redis_module.redis_client.hset(arena._wait_key(78), mapping={"5": str(time.time())})
    await arena.leave_waiting(78, 5)
    assert await arena.waiting_ids(78) == set()


async def test_unknown_game_is_not_an_arena_game(db_session):
    assert await arena.is_arena_game(db_session, 999_999) is False
    assert await arena.game_state_fields(db_session, 999_999) == {}
    assert await arena.on_game_aborted(db_session, 999_999, None) is False


async def test_berserk_refused_outside_arena_games(db_session):
    with pytest.raises(DomainError) as error:
        await arena.berserk(db_session, 999_999, 1)
    assert error.value.code == "berserk_unavailable"


async def test_last_opponent_without_games_is_none(db_session):
    assert await arena._last_opponent(db_session, 1, 1) is None


# Task 42.17: berserk copies the halved clock into the games row - never over a fresher copy a move already wrote.
async def _arena_game_with_copy(db_session, test_user_1, test_user_2, *, version: int, white_ms: int):
    from datetime import UTC, datetime, timedelta

    from src.models.arena import Arena, ArenaGame
    from src.models.game import Game, GameStatus

    now = datetime.now(UTC)
    item = Arena(base_time_ms=180_000, increment_ms=2_000, starts_at=now - timedelta(minutes=5),
                 ends_at=now + timedelta(minutes=40))
    game = Game(white_player_id=test_user_1.id, black_player_id=test_user_2.id, status=GameStatus.IN_PROGRESS,
                base_time_ms=180_000, increment_ms=2_000, state_version=version, white_time_ms=white_ms)
    db_session.add_all([item, game])
    await db_session.flush()
    db_session.add(ArenaGame(arena_id=item.id, game_id=game.id, white_id=test_user_1.id, black_id=test_user_2.id))
    await db_session.commit()
    return game.id


def _berserk_applied(monkeypatch, white_ms: int):
    from src.services.game_state import state_manager

    async def applied(game_id, user_id):
        return {"status": "ok", "color": "white", "state": {"state_version": 0, "white_time_ms": white_ms}}

    monkeypatch.setattr(state_manager, "apply_berserk", applied)


async def test_berserk_copies_the_halved_clock_before_the_first_move(db_session, test_user_1, test_user_2, monkeypatch):
    from src.models.arena import ArenaGame
    from src.models.game import Game

    game_id = await _arena_game_with_copy(db_session, test_user_1, test_user_2, version=0, white_ms=180_000)
    _berserk_applied(monkeypatch, 90_000)
    assert (await arena.berserk(db_session, game_id, test_user_1.id))["color"] == "white"
    db_session.expire_all()
    assert (await db_session.get(Game, game_id)).white_time_ms == 90_000
    assert (await db_session.get(ArenaGame, game_id)).white_berserk is True


async def test_berserk_never_overwrites_a_move_already_copied(db_session, test_user_1, test_user_2, monkeypatch):
    from src.models.arena import ArenaGame
    from src.models.game import Game

    # Redis applied the berserk (version 0), then the first move landed and its copy reached the row first (version 1,
    # the clock after the move). The berserk copy that commits later is the older state and must not replace it.
    game_id = await _arena_game_with_copy(db_session, test_user_1, test_user_2, version=1, white_ms=88_500)
    _berserk_applied(monkeypatch, 90_000)
    await arena.berserk(db_session, game_id, test_user_1.id)
    db_session.expire_all()
    assert (await db_session.get(Game, game_id)).white_time_ms == 88_500
    assert (await db_session.get(ArenaGame, game_id)).white_berserk is True


async def test_a_failed_berserk_clock_copy_is_queued_and_the_berserk_still_holds(
        db_session, test_user_1, test_user_2, monkeypatch):
    from src.models.arena import ArenaGame
    from src.services.game_state import state_manager

    game_id = await _arena_game_with_copy(db_session, test_user_1, test_user_2, version=0, white_ms=180_000)
    _berserk_applied(monkeypatch, 90_000)
    queued: list[int] = []

    async def broken(db, gid, state):
        raise RuntimeError("database hiccup")

    async def pending(gid, now_ms=None):
        queued.append(gid)

    monkeypatch.setattr(state_manager, "copy_clock_to_db", broken)
    monkeypatch.setattr(state_manager, "mark_db_sync_pending", pending)
    # The player still gets the berserk (the caller broadcasts it), the mark stays, the copy waits for the catch-up.
    assert (await arena.berserk(db_session, game_id, test_user_1.id))["color"] == "white"
    db_session.expire_all()
    assert (await db_session.get(ArenaGame, game_id)).white_berserk is True
    assert queued == [game_id]


async def test_a_berserk_whose_mark_failed_to_commit_gets_it_on_the_repeat(db_session, test_user_1, test_user_2,
                                                                           monkeypatch):
    """External review 27.12 (task 39.207): the clock was cut in Redis, then the arena row's commit failed; the repeat
    saw "already" and returned None - the row never got its mark, and the +1 for a win is read from it."""
    from src.models.arena import ArenaGame
    from src.services.game_state import state_manager

    game_id = await _arena_game_with_copy(db_session, test_user_1, test_user_2, version=0, white_ms=180_000)
    white_id = test_user_1.id                       # plain values: the rollback below expires the loaded rows
    _berserk_applied(monkeypatch, 90_000)
    real_commit, failed = db_session.commit, []

    async def commit_fails_once():
        if not failed:
            failed.append(True)
            raise RuntimeError("database hiccup")
        await real_commit()

    monkeypatch.setattr(db_session, "commit", commit_fails_once)
    with pytest.raises(RuntimeError):
        await arena.berserk(db_session, game_id, white_id)
    await db_session.rollback()

    async def already(game_id, user_id):            # Redis holds the berserk from the first call
        return {"status": "ignored", "color": "white", "state": {"state_version": 0, "white_time_ms": 90_000}}

    monkeypatch.setattr(state_manager, "apply_berserk", already)
    assert (await arena.berserk(db_session, game_id, white_id))["color"] == "white"   # announced this time
    db_session.expire_all()
    assert (await db_session.get(ArenaGame, game_id)).white_berserk is True
    assert await arena.berserk(db_session, game_id, white_id) is None                 # a true repeat: nothing


async def test_the_win_bonus_follows_the_game_state_s_berserk_mark(db_session, test_user_1, test_user_2):
    """Task 39.207: the finish passes the game state's berserk marks, so a row whose own mark is missing still pays."""
    from src.models.arena import ArenaGame, ArenaPlayer

    game_id = await _arena_game_with_copy(db_session, test_user_1, test_user_2, version=3, white_ms=60_000)
    arena_id = (await db_session.get(ArenaGame, game_id)).arena_id
    db_session.add_all([ArenaPlayer(arena_id=arena_id, user_id=uid, rating=1500) for uid in (test_user_1.id, test_user_2.id)])
    await db_session.commit()
    await arena.on_game_finished(db_session, game_id, "1-0", termination="resignation", plies=40,
                                 berserked=("white",))
    await db_session.commit()
    record = await db_session.get(ArenaGame, game_id)
    assert record.white_berserk is True
    assert record.white_points == arena.points(1.0, 0) + arena.BERSERK_BONUS
