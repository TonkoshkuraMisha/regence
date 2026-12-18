"""
Account erasure with a forfeit in the player's own bot tournament, on a real PostgreSQL (cold audit 18.12, task 39.96).
anonymise deleted the player's tournaments, ON DELETE CASCADE took their tournament games, and the forfeit row of the
rating ledger refers to such a game with RESTRICT: the erasure failed with an IntegrityError, purge_due rolled it back
and retried every day, and the e-mail and the rest stayed for ever. A tournament whose game the ledger refers to is now
kept (it holds nothing personal: no name, no text) with the anonymised owner, so the rating history stays complete;
every other tournament of the player still goes. SQLite does not enforce the RESTRICT here, so only this test proves it.
"""

import os

import pytest
from sqlalchemy import func, select

from src.models.rating_history import RatingHistory
from src.models.tournament import Tournament, TournamentGame
from src.models.user import User
from src.services import account

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(not os.getenv("TEST_DATABASE_URL"), reason="TEST_DATABASE_URL not set (real PostgreSQL required)"),
]


async def test_a_forfeit_in_an_own_bot_tournament_does_not_block_the_erasure(pg, real_redis):
    async with pg() as db:
        leaver = User(username="forfeit_leaver", hashed_password="pw", email="leaver@example.org", country="UA")
        db.add(leaver)
        await db.commit()
        with_forfeit = Tournament(owner_id=leaver.id, format="round_robin", size=4, base_time_ms=300_000, status="finished")
        plain = Tournament(owner_id=leaver.id, format="round_robin", size=4, base_time_ms=300_000)
        db.add_all([with_forfeit, plain])
        await db.commit()
        forfeited = TournamentGame(tournament_id=with_forfeit.id, round=1, board=1, white_seat=1, black_seat=2,
                                   base_time_ms=300_000, result="0-1")
        db.add_all([forfeited, TournamentGame(tournament_id=plain.id, round=1, board=1, white_seat=1, black_seat=2,
                                              base_time_ms=300_000)])
        await db.commit()
        db.add(RatingHistory(tournament_game_id=forfeited.id, user_id=leaver.id, kind="forfeit", category="blitz",
                             rating_before=1500, rating_after=1490, delta=-10))
        await db.commit()
        leaver_id, kept_id, plain_id = leaver.id, with_forfeit.id, plain.id

        await account.anonymise(db, leaver)
        await db.commit()

    async with pg() as db:
        erased = await db.get(User, leaver_id)
        assert erased.username == f"deleted_{leaver_id}" and erased.email is None and erased.country is None
        assert await db.get(Tournament, plain_id) is None
        assert (await db.get(Tournament, kept_id)).owner_id == leaver_id
        assert await db.scalar(select(func.count()).select_from(RatingHistory).where(
            RatingHistory.user_id == leaver_id, RatingHistory.kind == "forfeit")) == 1
