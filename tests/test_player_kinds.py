"""
Kinds of users rows (task 29.2, src/services/player_kinds.py): live players, bots and archive players are told apart by
flags, not by the password marker; the database itself refuses an archive player that is not a non-playing row.
"""

import pytest
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import aliased

from src.models.game import Game, GameStatus
from src.models.user import User
from src.services import player_kinds


async def test_real_and_ranked_players_and_archive_games(db_session):
    live = User(username="live", hashed_password="x")
    cheater = User(username="cheater", hashed_password="x", is_cheater=True)
    bot = User(username="bot", hashed_password="!historical_bot_no_login!", is_bot=True)
    morphy, anderssen = player_kinds.archive_player("Morphy, Paul", 2690), player_kinds.archive_player("Anderssen")
    db_session.add_all([live, cheater, bot, morphy, anderssen])
    await db_session.flush()
    archive = Game(white_player_id=morphy.id, black_player_id=anderssen.id, status=GameStatus.COMPLETED, result="1-0")
    own = Game(white_player_id=live.id, black_player_id=bot.id, status=GameStatus.COMPLETED, result="0-1")
    db_session.add_all([archive, own])
    await db_session.commit()

    real = set((await db_session.execute(select(User.username).where(*player_kinds.real_players()))).scalars())
    assert real == {"live", "cheater"}
    ranked = set((await db_session.execute(select(User.username).where(*player_kinds.ranked_players()))).scalars())
    assert ranked == {"live"}

    white, black = aliased(User), aliased(User)
    archive_ids = (await db_session.execute(
        select(Game.id).join(white, white.id == Game.white_player_id).join(black, black.id == Game.black_player_id)
        .where(*player_kinds.archive_game(white, black)))).scalars().all()
    assert archive_ids == [archive.id]
    # An archive player keeps no login and one historical rating in every category.
    assert morphy.hashed_password == player_kinds.ARCHIVE_PASSWORD_MARKER
    assert {morphy.bullet_rating, morphy.classical_rating} == {2690}
    assert anderssen.blitz_rating == player_kinds.ARCHIVE_DEFAULT_RATING


async def test_an_archive_player_must_be_a_non_playing_row(db_session):
    db_session.add(User(username="wrong", hashed_password="x", is_archive=True, is_bot=False))
    with pytest.raises(IntegrityError):
        await db_session.commit()
