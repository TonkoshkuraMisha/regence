"""
The marks next to a player's name (src/services/player_marks.py, owner request 01.12.2026): the sponsor badge and the
cup of today's best tournament place. Rules: arenas/Swiss podiums and places in tournaments against the masters both
count; only places 1-3 of the last 24 hours; a withdrawn or unfinished tournament does not count; the best place wins.
The real path: the leaderboard and the public profile carry the marks.
"""

from datetime import UTC, datetime, timedelta

from src.models.arena import Arena, ArenaAward
from src.models.tournament import Tournament, TournamentPlayer
from src.models.user import User
from src.services import player_marks

NOW = datetime(2026, 12, 1, 18, 0, tzinfo=UTC)


async def _player(db, name: str) -> User:
    user = User(username=name, hashed_password="x")
    db.add(user)
    await db.flush()
    return user


async def _arena_place(db, user: User, place: int, ago: timedelta, now: datetime = NOW) -> None:
    arena = Arena(base_time_ms=180_000, increment_ms=2_000, starts_at=now - ago - timedelta(hours=1), ends_at=now - ago,
                  format="arena", rounds=0)
    db.add(arena)
    await db.flush()
    db.add(ArenaAward(arena_id=arena.id, user_id=user.id, place=str(place), category="blitz", created_at=now - ago))


async def _masters_place(db, user: User, place: int | None, ago: timedelta, *, withdrawn: bool = False,
                         finished: bool = True) -> None:
    tournament = Tournament(owner_id=user.id, format="round_robin", size=4, base_time_ms=180_000, increment_ms=0,
                            status="finished" if finished else "active", finished_at=NOW - ago if finished else None,
                            withdrawn_at=NOW - ago if withdrawn else None)
    db.add(tournament)
    await db.flush()
    db.add(TournamentPlayer(tournament_id=tournament.id, seat=1, kind="user", user_id=user.id, rating=1500, place=place))


async def test_the_best_prize_place_of_the_last_day_from_both_kinds_of_tournaments(db_session):
    both = await _player(db_session, "both")
    await _arena_place(db_session, both, 3, timedelta(hours=2))
    await _masters_place(db_session, both, 2, timedelta(hours=5))
    arena_winner = await _player(db_session, "arenawin")
    await _arena_place(db_session, arena_winner, 1, timedelta(hours=23))
    await _masters_place(db_session, arena_winner, 3, timedelta(hours=1))
    await db_session.commit()
    assert await player_marks.best_places(db_session, [both.id, arena_winner.id], now=NOW) == {both.id: 2, arena_winner.id: 1}


async def test_old_unprized_withdrawn_or_unfinished_tournaments_give_no_cup(db_session):
    user = await _player(db_session, "nocup")
    await _arena_place(db_session, user, 1, timedelta(hours=25))                      # yesterday
    await _masters_place(db_session, user, 4, timedelta(hours=1))                     # no prize place
    await _masters_place(db_session, user, 1, timedelta(hours=1), withdrawn=True)     # withdrew
    await _masters_place(db_session, user, 1, timedelta(hours=1), finished=False)     # still running
    await db_session.commit()
    assert await player_marks.best_places(db_session, [user.id], now=NOW) == {}


async def test_both_players_marks_for_the_game_payloads(db_session):
    white = await _player(db_session, "whitep")
    black = await _player(db_session, "blackp")
    white.sponsor_since = datetime.now(UTC)
    await _arena_place(db_session, black, 2, timedelta(minutes=30), now=datetime.now(UTC))  # pair reads the real clock
    await db_session.commit()
    black.blitz_games_played = 30                                  # black's blitz rating has settled (task 46.6)
    assert await player_marks.pair(db_session, white, black, "blitz") == {
        "white_sponsor": True, "white_podium": None, "white_bot": False, "white_provisional": True,
        "black_sponsor": False, "black_podium": 2, "black_bot": False, "black_provisional": False}
    assert (await player_marks.pair(db_session, None, white, "blitz"))["white_podium"] is None
    assert (await player_marks.pair(db_session, white, black, "rapid"))["black_provisional"] is True
    black.is_bot = True                                            # a house bot never carries "?" (review of 17.12)
    marks = await player_marks.pair(db_session, white, black, "rapid")
    assert (marks["black_bot"], marks["black_provisional"]) == (True, False)


async def test_the_leaderboard_and_the_profile_carry_the_marks(client, db_session):
    winner = await _player(db_session, "cupwinner")
    winner.blitz_rating = 2900
    winner.sponsor_since = datetime.now(UTC)
    # The routes read the real clock: the award is placed relative to it.
    await _arena_place(db_session, winner, 1, timedelta(minutes=10), now=datetime.now(UTC))
    await db_session.commit()
    profile = client.get("/api/v1/profile/cupwinner").json()
    assert (profile["sponsor"], profile["podium"]) == (True, 1)
    board = client.get("/api/v1/profile/leaderboard", params={"category": "blitz"}).json()
    row = next(r for r in board if r["username"] == "cupwinner")
    assert (row["sponsor"], row["podium"]) == (True, 1)
