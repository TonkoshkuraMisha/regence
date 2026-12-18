"""
The account erasure covers every table that refers to the player (task 45.14, findings C-2, B-5, B-9, C-6 and F-10 of
the second cold pass of 08.12.2026).

- A guard: every table with a foreign key to users is erased (PERSONAL_TABLES, SOCIAL_TABLES) or kept on purpose with
  its reason (KEPT_TABLES) - a new personal table that is in no list fails here, which the export test could not see
  (it compared only erased with exported tables).
- The real erasure (account.anonymise, run by the daily purge): free-text feedback, correspondence challenges both ways
  and vacations, passed ladder rungs go; the player's open simul is cancelled with its entries and their entry in
  another's open simul goes, while a started simul stays as the record of its boards; a team they own passes to the
  member who joined earliest, and a team where they were alone goes, so its name is free again.
"""

from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select

import src.models  # noqa: F401 - every model registered on the metadata
from src.models.base import Base
from src.models.beta import Feedback
from src.models.correspondence import CorrespondenceChallenge, CorrespondenceVacation, Simul, SimulEntry
from src.models.ladder import LadderBeaten
from src.models.team import Team, TeamMember
from src.models.user import User
from src.services import account


def _tables_referring_to_users() -> set[str]:
    return {table.name for table in Base.metadata.sorted_tables if table.name != "users"
            and any(fk.column.table.name == "users" for column in table.columns for fk in column.foreign_keys)}


def test_every_table_referring_to_a_player_is_erased_or_kept_with_a_reason():
    erased = {model.__table__.name for model, _ in account.PERSONAL_TABLES} | {
        model.__table__.name for model, _ in account.SOCIAL_TABLES}
    referring = _tables_referring_to_users()
    assert referring - erased - set(account.KEPT_TABLES) == set()
    assert set(account.KEPT_TABLES) <= referring                  # no stale name in the list of kept tables
    assert all(reason.strip() for reason in account.KEPT_TABLES.values())


def test_no_restrict_under_the_erasure_cascade_is_left_unhandled():
    """
    Task 39.96: anonymise deletes the PERSONAL_TABLES and SOCIAL_TABLES rows; ON DELETE CASCADE takes more tables with
    them. A foreign key with RESTRICT (or NO ACTION) into any of those, from a table the erasure leaves, makes the delete
    fail - the erasure is then retried every day and never completes. Every such key must be named, with how anonymise
    avoids it, in account.ERASURE_CASCADE_RESTRICTS.
    """
    erased = {model.__table__.name for model, _ in account.PERSONAL_TABLES} | {
        model.__table__.name for model, _ in account.SOCIAL_TABLES}
    reached = set(erased)
    grew = True
    while grew:
        grew = False
        for table in Base.metadata.sorted_tables:
            if table.name not in reached and any(fk.column.table.name in reached and (fk.ondelete or "").upper() == "CASCADE"
                                                 for fk in table.foreign_keys):
                reached.add(table.name)
                grew = True
    blocking = {(table.name, fk.column.table.name) for table in Base.metadata.sorted_tables if table.name not in reached
                for fk in table.foreign_keys
                if fk.column.table.name in reached and (fk.ondelete or "NO ACTION").upper() in ("RESTRICT", "NO ACTION")}
    assert blocking == set(account.ERASURE_CASCADE_RESTRICTS)
    assert all(reason.strip() for reason in account.ERASURE_CASCADE_RESTRICTS.values())


async def _count(db, model, *where) -> int:
    return int(await db.scalar(select(func.count()).select_from(model).where(*where)) or 0)


async def test_the_erasure_leaves_no_personal_row_behind(db_session):
    db = db_session
    leaver, friend, host, member, loner = users = [
        User(username=name, hashed_password="pw")
        for name in ("erase_me", "erase_friend", "erase_host", "erase_member", "erase_loner")]
    db.add_all(users)
    await db.commit()
    now = datetime.now(UTC)
    own_open = Simul(host_id=leaver.id, host_color="white", max_boards=4, status="open")
    own_running = Simul(host_id=leaver.id, host_color="white", max_boards=4, status="running", started_at=now)
    others_open = Simul(host_id=host.id, host_color="white", max_boards=4, status="open")
    shared_team, solo_team = Team(name="erase shared", owner_id=leaver.id), Team(name="erase solo", owner_id=loner.id)
    db.add_all([own_open, own_running, others_open, shared_team, solo_team,
                Feedback(user_id=leaver.id, message="free text about me"),
                CorrespondenceChallenge(from_id=leaver.id, to_id=None, days_per_move=3, color="random"),
                CorrespondenceChallenge(from_id=friend.id, to_id=leaver.id, days_per_move=3, color="random"),
                CorrespondenceVacation(user_id=leaver.id, starts_at=now, days=5),
                LadderBeaten(user_id=leaver.id, rung_key="morphy")])
    await db.commit()
    db.add_all([SimulEntry(simul_id=own_open.id, user_id=friend.id), SimulEntry(simul_id=others_open.id, user_id=leaver.id),
                TeamMember(team_id=shared_team.id, user_id=leaver.id, joined_at=now - timedelta(days=2)),
                TeamMember(team_id=shared_team.id, user_id=member.id, joined_at=now - timedelta(days=1)),
                TeamMember(team_id=solo_team.id, user_id=loner.id, joined_at=now)])
    await db.commit()
    shared_id, solo_id, own_open_id, own_running_id = shared_team.id, solo_team.id, own_open.id, own_running.id

    await account.anonymise(db, leaver)
    await account.anonymise(db, loner)

    assert await _count(db, Feedback, Feedback.user_id == leaver.id) == 0
    assert await _count(db, CorrespondenceChallenge) == 0
    assert await _count(db, CorrespondenceVacation, CorrespondenceVacation.user_id == leaver.id) == 0
    assert await _count(db, LadderBeaten, LadderBeaten.user_id == leaver.id) == 0
    assert await db.get(Simul, own_open_id) is None                       # the open simul is cancelled
    assert await db.get(Simul, own_running_id) is not None                # a started one is the record of its boards
    assert await _count(db, SimulEntry, SimulEntry.user_id == leaver.id) == 0
    assert await _count(db, SimulEntry, SimulEntry.simul_id == own_open_id) == 0
    shared = await db.get(Team, shared_id)
    assert shared is not None and shared.owner_id == member.id            # the earliest other member owns it now
    assert await db.get(Team, solo_id) is None                            # the name "erase solo" is free again


async def test_the_players_own_report_comments_go_while_the_reports_stay(db_session):
    """Independent review of 45.14: the player's words in the reports they filed are personal text; the reports stay."""
    from src.models.moderation import Report

    reporter, target = [User(username=name, hashed_password="pw") for name in ("erase_reporter", "erase_target")]
    db_session.add_all([reporter, target])
    await db_session.commit()
    report = Report(kind="player", reporter_id=reporter.id, target_id=target.id, reason="abuse",
                    comment="what they said to me in my own words")
    db_session.add(report)
    await db_session.commit()
    report_id = report.id

    await account.anonymise(db_session, reporter)

    kept = await db_session.get(Report, report_id, populate_existing=True)
    assert kept is not None and kept.comment is None


async def test_a_tournament_kept_for_its_forfeit_is_closed_and_keeps_no_own_bot_name(db_session):
    """
    Task 39.96 (the RESTRICT itself is proved on PostgreSQL, tests/integration/test_account_erasure_forfeit_pg.py): the
    tournament of a forfeit stays, closed as a withdrawal, and a seat of the player's own personality loses its name and
    setup; a tournament without a ledger row still goes.
    """
    from src.models.rating_history import RatingHistory
    from src.models.tournament import Tournament, TournamentGame, TournamentPlayer
    leaver = User(username="forfeit_quitter", hashed_password="x")
    db_session.add(leaver)
    await db_session.commit()
    kept, plain = (Tournament(owner_id=leaver.id, format="round_robin", size=4, base_time_ms=300_000) for _ in range(2))
    db_session.add_all([kept, plain])
    await db_session.commit()
    game = TournamentGame(tournament_id=kept.id, round=1, board=1, white_seat=1, black_seat=2, base_time_ms=300_000)
    db_session.add_all([game, TournamentPlayer(tournament_id=kept.id, seat=2, kind="personality", rating=1400,
                                               personality_name="My grandpa", config_json="{}")])
    await db_session.commit()
    db_session.add(RatingHistory(tournament_game_id=game.id, user_id=leaver.id, kind="forfeit", category="blitz",
                                 rating_before=1500, rating_after=1490, delta=-10))
    await db_session.commit()
    kept_id, plain_id = kept.id, plain.id
    await account.anonymise(db_session, leaver)
    await db_session.commit()
    db_session.expire_all()
    closed = await db_session.get(Tournament, kept_id)
    assert closed.status == "finished" and closed.withdrawn_at is not None
    assert await db_session.get(Tournament, plain_id) is None
    seat = (await db_session.execute(select(TournamentPlayer))).scalar_one()
    assert seat.personality_name is None and seat.config_json is None
