# --- FILE: tests/test_one_active_game.py ---
"""
Task 35.6: a player can be in only one live game between people, and the database itself enforces it
(active_game_players, primary key user_id) - even when the Redis guard is gone (a flushed Redis, an expired
reservation). Finishing or aborting a game frees its players; a row left by a game that is no longer in progress never
locks a player out.
"""

import pytest
from sqlalchemy import select

from src.models.active_game import ActiveGamePlayer
from src.models.game import Game, GameStatus
from src.models.user import User
from src.services.game_state import state_manager
from src.services.matchmaker import MatchmakingError, matchmaker

TC = (180000, 0)


async def _users(db_session, n: int) -> list[User]:
    users = [User(username=f"one_live_{i}", hashed_password="pw", bullet_rating=1500, blitz_rating=1500,
                  rapid_rating=1500, classical_rating=1500) for i in range(n)]
    db_session.add_all(users)
    await db_session.commit()
    return users


async def _slots(db_session) -> dict[int, int]:
    rows = (await db_session.execute(select(ActiveGamePlayer))).scalars().all()
    return {row.user_id: row.game_id for row in rows}


async def test_a_new_game_takes_both_players_slots(db_session):
    a, b = await _users(db_session, 2)
    started = await matchmaker.start_pvp_game(a.id, b.id, *TC, db=db_session)
    assert await _slots(db_session) == {a.id: started["game_id"], b.id: started["game_id"]}


async def test_the_database_refuses_a_second_live_game_even_without_the_redis_guard(db_session):
    a, b, c = await _users(db_session, 3)
    await matchmaker.start_pvp_game(a.id, b.id, *TC, db=db_session)

    # Bypass the Redis checks (as if Redis had lost the "in a game" marks): the database still says no.
    with pytest.raises(MatchmakingError) as refused:
        await matchmaker._create_game_record(db_session, a.id, c.id, *TC, now_ms=0)
    assert refused.value.payload["code"] == "players_busy"
    live = (await db_session.execute(select(Game).where(Game.status == GameStatus.IN_PROGRESS))).scalars().all()
    assert len(live) == 1


async def test_finishing_a_game_frees_its_players(db_session, no_celery_publish):
    a, b = await _users(db_session, 2)
    started = await matchmaker.start_pvp_game(a.id, b.id, *TC, db=db_session)
    await state_manager.finish_game(db_session, started["game_id"], "1-0", "resignation")
    assert await _slots(db_session) == {}


async def test_aborting_a_game_frees_its_players(db_session):
    a, b = await _users(db_session, 2)
    started = await matchmaker.start_pvp_game(a.id, b.id, *TC, db=db_session)
    await state_manager.abort_game(db_session, started["game_id"])
    assert await _slots(db_session) == {}


async def test_a_leftover_row_of_a_finished_game_does_not_lock_a_player_out(db_session):
    a, b, c = await _users(db_session, 3)
    finished = Game(white_player_id=a.id, black_player_id=b.id, status=GameStatus.COMPLETED, result="1-0",
                    termination="resignation", base_time_ms=180000, increment_ms=0)
    db_session.add(finished)
    await db_session.commit()
    db_session.add(ActiveGamePlayer(user_id=a.id, game_id=finished.id))  # a crash left it behind
    await db_session.commit()

    created = await matchmaker._create_game_record(db_session, a.id, c.id, *TC, now_ms=0)
    assert (await _slots(db_session))[a.id] == created["game_id"]
