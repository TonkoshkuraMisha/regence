# --- FILE: tests/test_rating_ledger.py ---
"""
Task 35.4: the rating ledger. A finished rated game writes one rating_history row per player in the same transaction;
a repeated finish adds nothing, and the database refuses a second row for the same game and player. An unrated game
writes nothing. When a moderator marks a player as a cheater, every opponent who lost rating to them gets it back - a
compensation row and the same change of the current rating - exactly once.
"""


import pytest
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from src.models.game import Game, GameStatus
from src.models.moderation import Report
from src.models.rating_history import RatingHistory
from src.models.user import User
from src.services import moderation, notifications, rating_ledger
from src.services.game_state import state_manager
from tests.moderators import ACTING_MODERATOR


async def _user(db_session, name: str, **extra) -> User:
    user = User(username=name, hashed_password="pw", bullet_rating=1500, blitz_rating=1500, rapid_rating=1500,
                classical_rating=1500, **extra)
    db_session.add(user)
    await db_session.commit()
    return user


async def _game(db_session, white: User, black: User, rated: bool = True) -> Game:
    game = Game(white_player_id=white.id, black_player_id=black.id, status=GameStatus.IN_PROGRESS,
                base_time_ms=180000, increment_ms=0, is_rated=rated)
    db_session.add(game)
    await db_session.commit()
    return game


async def _rows(db_session, game_id: int, kind: str = "game") -> list[RatingHistory]:
    return list((await db_session.execute(select(RatingHistory).where(
        RatingHistory.game_id == game_id, RatingHistory.kind == kind).order_by(RatingHistory.user_id))).scalars())


async def test_a_rated_game_writes_one_row_per_player_and_only_once(db_session, no_celery_publish):
    white, black = await _user(db_session, "led_w"), await _user(db_session, "led_b")
    game = await _game(db_session, white, black)

    await state_manager.finish_game(db_session, game.id, "1-0", "resignation")
    await state_manager.finish_game(db_session, game.id, "1-0", "resignation")  # a repeated finish

    rows = await _rows(db_session, game.id)
    assert [(r.user_id, r.category, r.rating_before) for r in rows] == [(white.id, "blitz", 1500), (black.id, "blitz", 1500)]
    await db_session.refresh(white)
    assert rows[0].rating_after == white.blitz_rating and rows[0].delta > 0 and rows[1].delta < 0


async def test_the_database_refuses_a_second_row_for_the_same_game_and_player(db_session, no_celery_publish):
    white, black = await _user(db_session, "led_w2"), await _user(db_session, "led_b2")
    game = await _game(db_session, white, black)
    await state_manager.finish_game(db_session, game.id, "1/2-1/2", "draw_agreement")

    db_session.add(RatingHistory(game_id=game.id, user_id=white.id, kind="game", category="blitz",
                                 rating_before=1500, rating_after=1520, delta=20))
    with pytest.raises(IntegrityError):
        await db_session.commit()
    await db_session.rollback()


async def test_an_unrated_game_writes_nothing(db_session, no_celery_publish):
    white, black = await _user(db_session, "led_w3"), await _user(db_session, "led_b3")
    game = await _game(db_session, white, black, rated=False)
    await state_manager.finish_game(db_session, game.id, "0-1", "resignation")
    assert await _rows(db_session, game.id) == []


async def test_marking_a_cheater_gives_the_victims_their_rating_back_once(db_session, no_celery_publish):
    cheater, victim = await _user(db_session, "led_cheat"), await _user(db_session, "led_victim")
    moderator = await _user(db_session, "led_mod", **ACTING_MODERATOR)
    game = await _game(db_session, cheater, victim)
    await state_manager.finish_game(db_session, game.id, "1-0", "checkmate")
    await db_session.refresh(victim)
    lost = 1500 - victim.blitz_rating
    assert lost > 0

    report = Report(reporter_id=None, target_id=cheater.id, kind="cheat_review", reason="cheating", status="open")
    db_session.add(report)
    await db_session.commit()
    await moderation.resolve(db_session, moderator, report.id, "mark_cheater", "engine moves in game")

    await db_session.refresh(victim)
    assert victim.blitz_rating == 1500
    (refund,) = await _rows(db_session, game.id, kind="compensation")
    assert (refund.user_id, refund.delta, refund.rating_after) == (victim.id, lost, 1500)

    # The victim is told (task 46.6): the category, the points and their own name for the link to the chart.
    notices = (await notifications.latest(db_session, victim.id))["items"]
    assert [(n["kind"], n["payload"]) for n in notices] == [
        ("rating_returned", {"category": "blitz", "points": lost, "username": "led_victim"})]

    # A second marking (another report, an appeal decided again) does not pay twice, and so tells no one again.
    assert await rating_ledger.compensate_cheater_victims(db_session, cheater.id) == []
    await db_session.commit()
    await db_session.refresh(victim)
    assert victim.blitz_rating == 1500


def test_the_delta_at_the_rating_floor_is_the_change_actually_applied():
    """Review 2, C-07: at the floor of 100 the ledger's rating_after must equal the stored rating."""
    from src.services.rating import RATING_FLOOR, elo_calculator

    new_white, delta_white, new_black, delta_black = elo_calculator.calculate_new_ratings(105, 100, "0-1")
    assert new_white == RATING_FLOOR and delta_white == RATING_FLOOR - 105  # -5, not the formula's larger loss
    assert new_black == 100 + delta_black


async def test_the_refund_reads_and_locks_in_chunks_and_still_pays_each_game_once(db_session, monkeypatch,
                                                                                    no_celery_publish):
    """Task 39.212: one IN list of every game and opponent passes asyncpg's 32767 bind parameters for a cheater with
    that many rated games. In chunks of IN_CHUNK (here 1), every victim is still found and paid once."""
    monkeypatch.setattr(rating_ledger, "IN_CHUNK", 1)
    cheater = await _user(db_session, "chunk_cheat")
    victims = [await _user(db_session, f"chunk_victim{i}") for i in range(3)]
    for victim in victims:
        await state_manager.finish_game(db_session, (await _game(db_session, cheater, victim)).id, "1-0", "checkmate")
    lost = {v.id: 1500 - (await db_session.get(User, v.id, populate_existing=True)).blitz_rating for v in victims}
    assert all(points > 0 for points in lost.values())

    refunds = await rating_ledger.compensate_cheater_victims(db_session, cheater.id)
    await db_session.commit()

    assert sorted((r.user_id, r.points) for r in refunds) == sorted(lost.items())
    assert await rating_ledger.compensate_cheater_victims(db_session, cheater.id) == []
