# --- FILE: tests/test_rating_ledger_forfeit.py ---
"""
The ledger row of a tournament forfeit (cold audit 16.12.2026, item 5; migration f1c7a4e2b8d6): exactly one source per
row (a game, or for kind "forfeit" a tournament game) and one forfeit row per tournament game and player.
"""

import pytest
from sqlalchemy.exc import IntegrityError

from src.models.rating_history import RatingHistory
from src.models.tournament import Tournament, TournamentGame
from src.services import rating_ledger


async def _tournament_game(db, owner) -> TournamentGame:
    tournament = Tournament(owner_id=owner.id, format="round_robin", size=4, base_time_ms=300_000, increment_ms=2_000)
    db.add(tournament)
    await db.flush()
    game = TournamentGame(tournament_id=tournament.id, round=1, board=1, white_seat=1, black_seat=2,
                          base_time_ms=300_000, increment_ms=2_000)
    db.add(game)
    await db.commit()
    return game


async def test_one_forfeit_row_per_tournament_game_and_player(db_session, test_user_1):
    game = await _tournament_game(db_session, test_user_1)
    rating_ledger.record_forfeit(db_session, game.id, test_user_1.id, "blitz", 1200, -12)
    await db_session.commit()
    rating_ledger.record_forfeit(db_session, game.id, test_user_1.id, "blitz", 1188, -12)
    with pytest.raises(IntegrityError, match="uq_rating_history_tgame_user_kind|UNIQUE"):
        await db_session.commit()
    await db_session.rollback()


@pytest.mark.parametrize("fields", [
    {"kind": "forfeit"},                       # a forfeit without its tournament game
    {"kind": "game"},                          # a game row without its game
])
async def test_every_row_has_exactly_one_source(db_session, test_user_1, fields):
    db_session.add(RatingHistory(user_id=test_user_1.id, category="blitz", rating_before=1200, rating_after=1190,
                                 delta=-10, **fields))
    with pytest.raises(IntegrityError, match="ck_rating_history_source"):
        await db_session.commit()
    await db_session.rollback()
