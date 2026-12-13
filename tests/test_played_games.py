"""
One definition of a played game (task 46.7, R-9): the profile's totals, the activity calendar, achievements, the weekly
summary and a coach's view of a pupil count the same games - finished at the board, not a tournament simulation, not
one still running or aborted.
"""

from datetime import UTC, datetime, timedelta

from src.models.game import Game, GameStatus
from src.models.user import User
from src.services import achievements, activity, clubs, weekly_summary

NOW = datetime.now(UTC)
PGN = '[Event "Casual"]\n\n1. e4 e5 2. Qh5 Nc6 3. Bc4 Nf6 4. Qxf7# 1-0'


def _game(white: User, black: User, **fields) -> Game:
    values = {"white_player_id": white.id, "black_player_id": black.id, "status": GameStatus.COMPLETED, "result": "1-0",
              "pgn": PGN, "base_time_ms": 180_000, "increment_ms": 0, "finished_at": NOW - timedelta(hours=1)}
    values.update(fields)
    return Game(**values)


async def test_every_counter_counts_the_same_played_games(client, db_session):
    alice = User(username="alice_r9", username_key="alice_r9", hashed_password="pw")
    bob = User(username="bob_r9", username_key="bob_r9", hashed_password="pw")
    db_session.add_all([alice, bob])
    await db_session.flush()
    db_session.add_all([
        _game(alice, bob), _game(bob, alice, result="0-1"), _game(alice, bob, result="1/2-1/2"),   # 3 played
        _game(alice, bob, is_simulation=True),                                                     # simulated
        _game(alice, bob, status=GameStatus.IN_PROGRESS, result=None, finished_at=None),           # running
        _game(alice, bob, status=GameStatus.ABORTED, result="*"),                                  # aborted
    ])
    await db_session.commit()

    assert client.get("/api/v1/profile/alice_r9/stats").json()["total"] == 3
    days = (await activity.calendar(db_session, alice, include_visits=False))["days"]
    assert sum(day["games"] for day in days) == 3
    assert (await achievements._metrics(db_session, alice))["games"] == 3
    assert (await weekly_summary.build(db_session, alice, now=NOW))["games"]["total"] == 3
    assert (await clubs._games_since(db_session, alice.id, NOW - timedelta(days=1)))[0] == 3
