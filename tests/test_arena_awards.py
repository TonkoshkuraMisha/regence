# --- FILE: tests/test_arena_awards.py ---
"""
Arena awards (task 33.5, src/services/arena_awards.py): the top three of a finished arena's results table get places,
a notification and achievements; no games means no place; an unfinished arena and a Swiss before the last round get none;
a repeated run adds nothing; cups are visible in the profile through a real request; the arena page gives
the prizewinner their place (the prizewinner's celebration). Time is pinned.
"""

import itertools
from datetime import UTC, datetime, timedelta

from sqlalchemy import select

from src.models.arena import Arena, ArenaAward, ArenaGame, ArenaPlayer
from src.models.game import Game, GameStatus
from src.models.social import Notification
from src.models.user import User
from src.services import achievements, arena_awards
from src.services import arena as arena_service
from src.worker.celery_app import celery_app

NOW = datetime(2026, 11, 18, 18, 0, tzinfo=UTC)
_NAMES = itertools.count()  # player names without repeats across all arenas of the test


async def _arena(db, scores: list[tuple[int, int]], *, ends_ago: timedelta = timedelta(minutes=10),
                 open_game: bool = False, fmt: str = "arena") -> tuple[Arena, list[User]]:
    """A blitz arena with participants (points, games); open_game — one game is still running."""
    users = [User(username=f"aw{next(_NAMES)}", hashed_password="pw") for _ in scores]
    arena = Arena(base_time_ms=180_000, increment_ms=2_000, starts_at=NOW - timedelta(hours=1) - ends_ago,
                  ends_at=NOW - ends_ago, format=fmt, rounds=3 if fmt == "swiss" else 0)
    db.add_all([*users, arena])
    await db.flush()
    for i, (user, (score, games)) in enumerate(zip(users, scores, strict=True)):
        db.add(ArenaPlayer(arena_id=arena.id, user_id=user.id, score=score, games=games, wins=score // 2,
                           rating=1500 + i))
    if open_game:
        game = Game(white_player_id=users[0].id, black_player_id=users[1].id, status=GameStatus.IN_PROGRESS)
        db.add(game)
        await db.flush()
        db.add(ArenaGame(arena_id=arena.id, game_id=game.id, white_id=users[0].id, black_id=users[1].id))
    await db.commit()
    return arena, users


async def test_podium_of_a_finished_arena(client, db_session):
    arena, users = await _arena(db_session, [(4, 3), (9, 5), (0, 0), (6, 4), (1, 2)])

    assert await arena_awards.award_finished(db_session, NOW) == 3
    awards = (await db_session.execute(select(ArenaAward).order_by(ArenaAward.place))).scalars().all()
    assert [(a.place, a.user_id, a.category) for a in awards] == [
        ("1", users[1].id, "blitz"), ("2", users[3].id, "blitz"), ("3", users[0].id, "blitz")]
    notes = (await db_session.execute(select(Notification).where(Notification.kind == "arena_podium"))).scalars().all()
    assert sorted(n.payload["place"] for n in notes) == [1, 2, 3]
    assert await arena_awards.award_finished(db_session, NOW) == 0  # awarded only once

    profile = client.get(f"/api/v1/profile/{users[1].username}").json()
    assert profile["arena_trophies"] == {"gold": 1, "silver": 0, "bronze": 0}
    unlocked = {a["code"] for a in (await achievements.evaluate(db_session, users[1]))["achievements"] if a["earned_at"]}
    assert {"arena_podium", "arena_win"} <= unlocked


async def test_no_place_without_games_and_no_awards_before_the_end(db_session):
    _, users = await _arena(db_session, [(3, 2), (0, 0)])
    await _arena(db_session, [(5, 3), (2, 2)], open_game=True)  # the game is still running — results are not final
    await _arena(db_session, [(5, 3), (2, 2)], ends_ago=-timedelta(minutes=30))  # has not ended yet
    await _arena(db_session, [(5, 3), (2, 2)], fmt="swiss")  # a Swiss without a recorded tournament end
    await _arena(db_session, [(5, 3), (2, 2)], ends_ago=arena_awards.LOOKBACK + timedelta(hours=1))  # long ago

    assert await arena_awards.award_finished(db_session, NOW) == 1
    only = (await db_session.execute(select(ArenaAward))).scalar_one()
    assert (only.place, only.user_id) == ("1", users[0].id)


def test_awards_task_is_scheduled():
    assert "arena_awards" in {entry["task"] for entry in celery_app.conf.beat_schedule.values()}


async def test_arena_page_tells_the_winner_its_place(client, db_session, test_user_1, token_user_1, monkeypatch):
    from src.services import arena as arena_service

    monkeypatch.setattr(arena_service, "_now", lambda: NOW)
    arena, _ = await _arena(db_session, [(2, 2), (1, 2)])
    db_session.add(ArenaPlayer(arena_id=arena.id, user_id=test_user_1.id, score=8, games=4, wins=4, rating=1600))
    await db_session.commit()
    headers = {"Authorization": f"Bearer {token_user_1}"}

    # Results are not tallied yet — no place.
    assert client.get(f"/api/v1/arenas/{arena.id}", headers=headers).json()["me"]["podium_place"] is None
    await arena_awards.award_finished(db_session, NOW)
    page = client.get(f"/api/v1/arenas/{arena.id}", headers=headers).json()
    assert (page["status"], page["me"]["podium_place"]) == ("finished", 1)
    assert client.get(f"/api/v1/arenas/{arena.id}").json()["me"] is None


async def test_marking_a_cheater_moves_the_others_up_and_clearing_restores_them(db_session):
    """
    Task 41.5: a moderator marks the arena winner for unfair play - the podium is written again without them (the
    others move up, only the moved players are told), the table leaves them out; clearing the mark restores it.
    """
    from src.services import arena as arena_service

    arena, users = await _arena(db_session, [(9, 5), (6, 4), (4, 3), (1, 2)])
    cheater, second, third, fourth = users
    await arena_awards.award_finished(db_session, NOW)
    await db_session.execute(Notification.__table__.delete())
    await db_session.commit()

    async def podium() -> list[int]:
        rows = (await db_session.execute(select(ArenaAward).where(ArenaAward.arena_id == arena.id)
                                         .order_by(ArenaAward.place))).scalars().all()
        return [a.user_id for a in rows]

    cheater.is_cheater = True
    await db_session.flush()
    assert await arena_awards.revise_for_player(db_session, cheater.id) == 1
    await db_session.commit()
    assert await podium() == [second.id, third.id, fourth.id]
    assert cheater.id not in [p.user_id for p, _, _ in await arena_service.ranked(db_session, arena.id)]
    told = (await db_session.execute(select(Notification.user_id).where(Notification.kind == "arena_podium"))).scalars()
    assert sorted(told) == sorted([second.id, third.id, fourth.id])

    cheater.is_cheater = False
    await db_session.flush()
    await arena_awards.revise_for_player(db_session, cheater.id)
    await db_session.commit()
    assert await podium() == [cheater.id, second.id, third.id]


async def test_the_moderators_mark_revises_the_awards(client, db_session):
    """The moderator's mark_cheater decision runs the revision (src/services/moderation.py)."""
    from src.models.moderation import Report
    from src.services import moderation
    from tests.moderators import ACTING_MODERATOR

    arena, users = await _arena(db_session, [(9, 5), (6, 4)])
    await arena_awards.award_finished(db_session, NOW)
    mod = User(username="awmod", hashed_password="x", **ACTING_MODERATOR)
    db_session.add(mod)
    report = Report(kind="player", reporter_id=None, target_id=users[0].id, reason="cheating")
    db_session.add(report)
    await db_session.commit()
    await moderation.resolve(db_session, mod, report.id, "mark_cheater", note="engine moves in the arena")
    winners = (await db_session.execute(select(ArenaAward.user_id).where(ArenaAward.arena_id == arena.id))).scalars()
    assert list(winners) == [users[1].id]


def test_places_count_people_only():
    # Task 39.48: bots keep their order in the table but take no place; the people are numbered 1, 2, ... around them.
    assert arena_service.human_places([7, 3, 9, 4], bots={7, 9}) == {7: None, 3: 1, 9: None, 4: 2}
    assert arena_service.human_places([], bots=set()) == {}


async def test_the_tables_place_and_the_cup_agree_when_bots_lead(client, db_session):
    # Two house bots above a person (task 39.48): the person is first in the table, on the podium and in the awards.
    arena, users = await _arena(db_session, [(12, 6), (10, 6), (8, 5), (2, 3)])
    for bot in users[:2]:
        bot.is_bot = True
    await db_session.commit()
    page = client.get(f"/api/v1/arenas/{arena.id}").json()
    assert [(row["place"], row["bot"]) for row in page["standings"]] == [(None, True), (None, True), (1, False), (2, False)]
    await arena_awards.award_finished(db_session, NOW)
    awards = (await db_session.execute(select(ArenaAward).order_by(ArenaAward.place))).scalars().all()
    assert [(a.place, a.user_id) for a in awards] == [("1", users[2].id), ("2", users[3].id)]
