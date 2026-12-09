"""
Competition defects of the second cold pass (task 45.17):
- B-11: the correspondence deadline tasks handled up to 200 games in one transaction; one game that could not be
  processed (a corrupt move line) rolled back the whole batch, and being the oldest it did so every 10 minutes - no game
  expired any more. Each game now runs in its own savepoint; the failing one is logged and skipped.
- B-14: a conference season ended inclusively for the matches and exclusively for the Cup - one boundary.
"""

import datetime as dt

from sqlalchemy import select

from src.models.correspondence import CorrespondenceGame
from src.models.social import Notification
from src.services import correspondence


async def _overdue(db_session, white, black, moves: str, hours_late: int) -> CorrespondenceGame:
    game = CorrespondenceGame(white_id=white.id, black_id=black.id, days_per_move=1, moves=moves,
                              fen="rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1",
                              turn_deadline=dt.datetime.now(dt.UTC) - dt.timedelta(hours=hours_late))
    db_session.add(game)
    await db_session.commit()
    return game


async def test_one_broken_game_does_not_stop_the_expiry_of_the_others(db_session, test_user_1, test_user_2):
    broken = await _overdue(db_session, test_user_1, test_user_2, "e2e4 zz99", hours_late=5)   # oldest, unreadable
    fine = await _overdue(db_session, test_user_1, test_user_2, "e2e4", hours_late=1)
    assert await correspondence.expire_overdue(db_session) == 1
    statuses = dict((await db_session.execute(select(CorrespondenceGame.id, CorrespondenceGame.status))).tuples().all())
    assert statuses == {broken.id: "active", fine.id: "finished"}
    # Only the finished game told its players: nothing recorded for the rolled-back one.
    kinds = (await db_session.execute(select(Notification.payload))).scalars().all()
    assert {payload["game_id"] for payload in kinds} == {fine.id}


async def test_a_match_at_the_first_instant_of_a_month_belongs_to_that_month_only(db_session):
    from src.models.arena import Arena
    from src.services import conferences
    from src.services.league import season_bounds

    _, _, december = season_bounds("2026-11")
    match = Arena(base_time_ms=180_000, increment_ms=2_000, format="match", conference="central",
                  opponent_conference="north", starts_at=december, ends_at=december + dt.timedelta(hours=1))
    db_session.add(match)
    await db_session.commit()
    later = december + dt.timedelta(days=3)       # both seasons are in the past: only the season decides
    assert [m["arena_id"] for m in await conferences.matches(db_session, "2026-11", later)] == []
    assert [m["arena_id"] for m in await conferences.matches(db_session, "2026-12", later)] == [match.id]


async def test_a_team_race_answers_with_a_refusal_not_a_500(db_session, test_user_1, test_user_2, monkeypatch):
    """
    B-10: create and join checked, then wrote; a parallel request that won in between made the write hit a unique key -
    an unhandled IntegrityError (500). The race is replayed by letting the check miss the winner's row.
    """
    import pytest

    from src.core.errors import DomainError
    from src.services import league

    team = await league.create_team(db_session, test_user_1, "Early birds")
    await league.join_team(db_session, test_user_2, team.id)
    real_team_of = league.team_of
    missed: list[int] = []

    async def stale_check(db, user_id):
        if not missed:                  # the first check runs before the winner's commit
            missed.append(user_id)
            return None
        return await real_team_of(db, user_id)

    monkeypatch.setattr(league, "team_of", stale_check)
    with pytest.raises(DomainError) as joined_twice:
        await league.join_team(db_session, test_user_2, team.id)
    assert joined_twice.value.code == "team_already_member"
    await db_session.refresh(test_user_2)   # the refused request rolled the shared test session back
    missed.clear()
    with pytest.raises(DomainError) as created_twice:
        await league.create_team(db_session, test_user_2, "Second nest")
    assert created_twice.value.code == "team_already_member"
