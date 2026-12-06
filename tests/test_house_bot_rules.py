"""
The rules for bots playing with people (house bots in arenas, task 41.36, owner decision of 06.12.2026): a human's rating
moves against a bot as against anyone while the bot keeps its measured rating; bots are in an arena's table, marked, but
never on its podium or in the season league; a bot's pacing is never a fair-play signal; every payload with a name marks
a bot, so a bot is never taken for a person.
"""

from datetime import UTC, datetime, timedelta

from sqlalchemy import select

from src.models.arena import Arena, ArenaAward, ArenaPlayer
from src.models.game import Game, GameStatus
from src.models.user import User
from src.services import arena, arena_awards, arena_league, player_marks
from src.services.game_state import state_manager

NOW = datetime(2026, 11, 18, 18, 0, tzinfo=UTC)


async def _user(db_session, name: str, **extra) -> User:
    user = User(username=name, hashed_password="pw", bullet_rating=1500, blitz_rating=1500, rapid_rating=1500,
                classical_rating=1500, **extra)
    db_session.add(user)
    await db_session.commit()
    return user


async def test_a_human_rating_moves_against_a_bot_while_the_bot_keeps_its_own(db_session, no_celery_publish):
    human, bot = await _user(db_session, "hb_human"), await _user(db_session, "hb_bot", is_bot=True)
    game = Game(white_player_id=human.id, black_player_id=bot.id, status=GameStatus.IN_PROGRESS,
                base_time_ms=180000, increment_ms=0, is_rated=True)
    db_session.add(game)
    await db_session.commit()

    await state_manager.finish_game(db_session, game.id, "1-0", "resignation")

    await db_session.refresh(human)
    await db_session.refresh(bot)
    assert human.blitz_rating > 1500
    assert bot.blitz_rating == 1500
    await db_session.refresh(game)
    assert game.white_rating_delta > 0 and game.black_rating_delta == 0


async def _finished_arena(db_session, rows: list[tuple[User, int, int]]) -> Arena:
    arena_row = Arena(base_time_ms=180_000, increment_ms=2_000, starts_at=NOW - timedelta(hours=1, minutes=10),
                      ends_at=NOW - timedelta(minutes=10), format="arena")
    db_session.add(arena_row)
    await db_session.flush()
    for user, score, games in rows:
        db_session.add(ArenaPlayer(arena_id=arena_row.id, user_id=user.id, score=score, games=games, wins=score // 2,
                                   rating=1500))
    await db_session.commit()
    return arena_row


async def test_bots_are_in_the_table_marked_but_the_podium_and_the_league_are_for_people(db_session):
    bot1 = await _user(db_session, "hb_top_bot", is_bot=True)
    bot2 = await _user(db_session, "hb_second_bot", is_bot=True)
    people = [await _user(db_session, f"hb_person{i}") for i in range(4)]
    arena_row = await _finished_arena(db_session, [(bot1, 20, 8), (bot2, 18, 8), (people[0], 10, 5), (people[1], 8, 5),
                                                   (people[2], 6, 4), (people[3], 0, 0)])

    table, _ = await arena.results(db_session, arena_row.id, with_summary=False)
    assert [(row["username"], row["bot"]) for row in table[:3]] == [
        ("hb_top_bot", True), ("hb_second_bot", True), ("hb_person0", False)]

    await arena_awards.award_finished(db_session, NOW)
    awards = (await db_session.execute(select(ArenaAward).order_by(ArenaAward.place))).scalars().all()
    assert [a.user_id for a in awards] == [people[0].id, people[1].id, people[2].id]

    league = await arena_league.league(db_session, "blitz", now=NOW)
    names = [row["username"] for row in league["table"]]
    assert "hb_top_bot" not in names and "hb_second_bot" not in names and "hb_person0" in names


async def test_marks_say_who_is_a_bot(db_session):
    bot, person = await _user(db_session, "hb_marked_bot", is_bot=True), await _user(db_session, "hb_marked_person")
    marks = await player_marks.of_users(db_session, [bot, person])
    assert marks[bot.id]["bot"] is True and marks[person.id]["bot"] is False


async def test_a_bots_engine_pacing_is_not_a_fair_play_signal(db_session):
    from src.models.move import Move
    from src.services.anticheat import evaluate_game_telemetry

    bot, person = await _user(db_session, "hb_steady_bot", is_bot=True), await _user(db_session, "hb_opponent")
    game = Game(white_player_id=bot.id, black_player_id=person.id, status=GameStatus.COMPLETED, is_rated=True,
                result="1-0")
    db_session.add(game)
    await db_session.commit()
    # Machine-steady moves with the window "blurred" every time - what a person would be reviewed for.
    db_session.add_all([Move(game_id=game.id, player_id=bot.id, move_number=i, notation="e2e4", san="e4",
                             time_taken_ms=4500, window_blurred_before_move=True, network_lag_ms=10)
                        for i in range(1, 30)])
    await db_session.commit()

    report = await evaluate_game_telemetry(db_session, game.id)
    await db_session.refresh(bot)
    assert bot.id not in report and bot.trust_factor == 100

