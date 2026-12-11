"""
Swiss and tournament hygiene from the cold audit of 09.12 (task 39.56):
(a) a Swiss game closed without a result ("*", arena.on_game_aborted with an unknown side) does not feed the pairing as
    a win of Black - it scored 0-0 in the table;
(b) the beat task arena_rounds (arena.advance_running_rounds) moves a running Swiss or match on with nobody on the page,
    also after a restart held the round back (drain);
(c) a tournament game whose fair-play session could not be opened (Redis down) is not left started without one: the
    claim is undone and the next "Play" starts it afresh.
"""

from datetime import UTC, datetime, timedelta

from redis.exceptions import ConnectionError as RedisConnectionError
from sqlalchemy import select

from src.models.arena import Arena, ArenaGame
from src.models.tournament import TournamentGame
from src.models.user import User
from src.services import arena, drain, ladder
from src.worker.celery_app import celery_app

TOURNAMENTS = "/api/v1/tournaments"


def auth(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


async def _swiss(db_session, players: list[User], rounds: int = 3) -> Arena:
    now = datetime.now(UTC)
    item = Arena(base_time_ms=600_000, increment_ms=5_000, format="swiss", rounds=rounds,
                 starts_at=now + timedelta(minutes=5), ends_at=now + timedelta(hours=3))
    db_session.add(item)
    await db_session.commit()
    for user in players:
        await arena.join(db_session, item, user)
    item.starts_at = now - timedelta(minutes=1)
    await db_session.commit()
    return item


async def test_an_unfinished_game_is_not_a_win_for_black_in_the_pairing(db_session, test_user_1, test_user_2):
    item = await _swiss(db_session, [test_user_1, test_user_2])
    await arena.advance_swiss(db_session, item)
    await db_session.commit()
    [game] = (await db_session.execute(select(ArenaGame).where(ArenaGame.arena_id == item.id))).scalars().all()
    assert await arena.on_game_aborted(db_session, game.game_id, no_show=None)
    await db_session.commit()
    played = arena.pairing_records([game], {game.white_id: 1, game.black_id: 2}, [1, 2])
    assert played == []                      # "*" is not a result of the pairing
    game.result = "0-1"
    assert [r.result for r in arena.pairing_records([game], {game.white_id: 1, game.black_id: 2}, [1, 2])] == ["0-1"]


async def test_the_beat_task_moves_a_round_held_back_by_a_restart(db_session, test_user_1, test_user_2, monkeypatch):
    assert celery_app.conf.beat_schedule["arena-rounds"]["task"] == "arena_rounds"
    item = await _swiss(db_session, [test_user_1, test_user_2])

    async def draining() -> bool:
        return True

    monkeypatch.setattr(drain, "is_draining", draining)
    assert await arena.advance_running_rounds(db_session) == 1
    assert item.current_round == 0           # held back during the restart

    async def running() -> bool:
        return False

    monkeypatch.setattr(drain, "is_draining", running)
    await arena.advance_running_rounds(db_session)
    await db_session.refresh(item)
    assert item.current_round == 1           # nobody opened the page, the beat task started the round
    assert await db_session.scalar(select(ArenaGame.id).where(ArenaGame.arena_id == item.id)) is not None


async def test_one_broken_arena_does_not_stop_the_others(db_session, test_user_1, test_user_2, monkeypatch):
    broken = await _swiss(db_session, [test_user_1, test_user_2])
    healthy = await _swiss(db_session, [test_user_1, test_user_2])
    broken_id, healthy_id = broken.id, healthy.id   # plain values: the rollback expires the rows
    original = arena.advance_swiss

    async def fails_for_the_first(db, item, now=None):
        if item.id == broken_id:
            raise RuntimeError("a broken lineup")
        return await original(db, item, now)

    monkeypatch.setattr(arena, "advance_swiss", fails_for_the_first)
    assert await arena.advance_running_rounds(db_session) == 2
    fresh = await db_session.get(Arena, healthy_id, populate_existing=True)
    assert fresh is not None and fresh.current_round == 1


async def test_finished_arenas_are_left_alone(db_session, test_user_1, test_user_2):
    item = await _swiss(db_session, [test_user_1, test_user_2])
    item.finished_at = datetime.now(UTC)
    await db_session.commit()
    assert await arena.advance_running_rounds(db_session) == 0


async def test_a_start_without_a_fair_play_session_is_undone(client, db_session, test_user_1, token_user_1,
                                                              monkeypatch):
    participants = [{"kind": "bot", "id": b} for b in ("morphy", "philidor", "staunton")]
    t = client.post(TOURNAMENTS, headers=auth(token_user_1), json={
        "format": "round_robin", "size": 4, "participants": participants,
        "base_time_ms": 300_000, "increment_ms": 2_000}).json()
    me = t["my_seat"]
    game = next(g for g in t["games"] if g["round"] == t["current_round"] and me in (g["white_seat"], g["black_seat"]))
    original = ladder.open_session

    async def redis_down(*args, **kwargs):
        raise RedisConnectionError("down")

    monkeypatch.setattr(ladder, "open_session", redis_down)
    failed = client.post(f"{TOURNAMENTS}/{t['id']}/games/{game['id']}/start", headers=auth(token_user_1))
    assert failed.status_code == 500         # the shared handler answers internal_error; the claim is rolled back
    row = await db_session.scalar(select(TournamentGame).where(TournamentGame.id == game["id"])
                                  .execution_options(populate_existing=True))
    assert row.started_at is None            # not "started" without the session that guards it

    monkeypatch.setattr(ladder, "open_session", original)
    started = client.post(f"{TOURNAMENTS}/{t['id']}/games/{game['id']}/start", headers=auth(token_user_1)).json()
    assert started["already_started"] is False
    assert await ladder.get_session(test_user_1.id, "tournament") is not None
