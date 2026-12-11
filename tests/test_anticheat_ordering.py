"""
Owner's review of 11.12.2026, item 1 (the parts that were true): the evaluation of a game read Redis while holding a
player's row lock, locked the two players in colour order (white then black - two games of the same pair with colours
swapped lock in opposite orders), and a failed commit left the game marked as evaluated for 90 days, losing its penalty.
The lock itself was right: with_for_update(key_share=True) is FOR NO KEY UPDATE (test_the_lock_is_exclusive_for_updates).
The race on a real PostgreSQL: tests/integration/test_trust_factor_races.py.
"""

import pytest
from sqlalchemy import select
from sqlalchemy.dialects import postgresql

from src.models.game import Game, GameStatus
from src.models.move import Move
from src.models.user import User
from src.services import anticheat

PENALTY = 10


def _penalise_everyone(moves):
    return {"penalty": PENALTY, "blur_ratio": 0.0, "timing_cv": 0.0}


async def _game(db_session, white: User, black: User) -> int:
    game = Game(white_player_id=white.id, black_player_id=black.id, status=GameStatus.COMPLETED, result="1-0")
    db_session.add(game)
    await db_session.flush()
    db_session.add_all([Move(game_id=game.id, player_id=white.id, move_number=1, notation="e2e4", time_taken_ms=900),
                        Move(game_id=game.id, player_id=black.id, move_number=2, notation="e7e5", time_taken_ms=900)])
    await db_session.commit()
    return game.id


async def _pair(db_session) -> tuple[User, User]:
    low, high = User(username="ac_low", hashed_password="pw"), User(username="ac_high", hashed_password="pw")
    db_session.add_all([low, high])
    await db_session.commit()
    assert low.id < high.id
    return low, high


def test_the_lock_is_exclusive_for_updates():
    """The review read key_share=True as the shared FOR KEY SHARE; on PostgreSQL it is FOR NO KEY UPDATE."""
    query = select(User.id).with_for_update(key_share=True)
    assert str(query.compile(dialect=postgresql.dialect())).endswith("FOR NO KEY UPDATE")


async def test_redis_is_read_before_any_lock_and_rows_lock_in_id_order(db_session, monkeypatch):
    low, high = await _pair(db_session)
    gid = await _game(db_session, high, low)          # white has the higher id: colour order would lock high first
    monkeypatch.setattr(anticheat, "compute_telemetry_penalty", _penalise_everyone)
    events: list[tuple[str, int]] = []

    import src.api.fair_play as fair_play

    async def requesters(game_id, user_id):
        events.append(("redis", user_id))
        return {}

    monkeypatch.setattr(fair_play, "engine_requesters_during_game", requesters)
    real_execute = db_session.execute

    async def spying_execute(statement, *args, **kwargs):
        if getattr(statement, "_for_update_arg", None) is not None:
            events.append(("lock", statement.whereclause.right.value))
        return await real_execute(statement, *args, **kwargs)

    monkeypatch.setattr(db_session, "execute", spying_execute)
    await anticheat.evaluate_game_telemetry(db_session, gid)

    locks = [uid for kind, uid in events if kind == "lock"]
    assert locks == [low.id, high.id]
    first_lock = next(i for i, (kind, _) in enumerate(events) if kind == "lock")
    assert all(kind == "redis" for kind, _ in events[:first_lock]) and len(events[:first_lock]) == 2


async def test_a_failed_commit_gives_the_marker_back_so_the_penalty_is_not_lost(db_session, monkeypatch):
    low, high = await _pair(db_session)
    gid = await _game(db_session, low, high)
    monkeypatch.setattr(anticheat, "compute_telemetry_penalty", _penalise_everyone)
    real_commit = db_session.commit
    failures = [RuntimeError("deadlock detected")]

    async def failing_once():
        if failures:
            raise failures.pop()
        await real_commit()

    monkeypatch.setattr(db_session, "commit", failing_once)
    with pytest.raises(RuntimeError):
        await anticheat.evaluate_game_telemetry(db_session, gid)
    await db_session.rollback()

    await anticheat.evaluate_game_telemetry(db_session, gid)          # the retry applies the penalty
    for user in (low, high):
        await db_session.refresh(user)
        assert user.trust_factor == 100 - PENALTY

    await anticheat.evaluate_game_telemetry(db_session, gid)          # and a third call does not apply it again
    await db_session.refresh(low)
    assert low.trust_factor == 100 - PENALTY


async def test_a_failure_before_the_commit_also_gives_the_marker_back(db_session, monkeypatch):
    """Independent review of #853: not only a failed commit - an error while flagging must not lose the penalty either."""
    low, high = await _pair(db_session)
    gid = await _game(db_session, low, high)
    monkeypatch.setattr(anticheat, "compute_telemetry_penalty", _penalise_everyone)
    import src.api.fair_play as fair_play

    async def broken(game_id, user_id):
        raise RuntimeError("redis gone mid-evaluation")

    real = fair_play.engine_requesters_during_game
    monkeypatch.setattr(fair_play, "engine_requesters_during_game", broken)
    with pytest.raises(RuntimeError):
        await anticheat.evaluate_game_telemetry(db_session, gid)
    await db_session.rollback()

    monkeypatch.setattr(fair_play, "engine_requesters_during_game", real)
    await anticheat.evaluate_game_telemetry(db_session, gid)
    await db_session.refresh(low)
    assert low.trust_factor == 100 - PENALTY
