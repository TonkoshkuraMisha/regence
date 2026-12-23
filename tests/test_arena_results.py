"""
The finished arena at a glance (task 33.7): score lines, berserk counts and the tournament summary - the pure rules of
src/services/arena_results.py and the arena page over HTTP after real game finishes (half-moves recorded).
"""

from datetime import UTC, datetime, timedelta

from sqlalchemy import event

from src.models.arena import Arena, ArenaGame, ArenaPlayer
from src.models.game import Game, GameStatus
from src.services import arena
from src.services.arena_results import PlayedGame, berserks, doubled, fire_sheets, score_sheets, summary

API = "/api/v1/arenas"


def _game(white, black, result, wp, bp, wb=False, bb=False, plies=40) -> PlayedGame:
    return PlayedGame(white, black, result, wp, bp, wb, bb, plies)


GAMES = [
    _game(1, 2, "1-0", 2, 0, wb=True, plies=30),
    _game(2, 3, "1/2-1/2", 1, 1, plies=80),
    _game(1, 3, "0-1", 0, 3, bb=True, plies=None),   # a game finished before half-moves were recorded
    _game(1, 2, "*", None, None),                      # closed without a result: not counted
]


def test_score_lines_follow_the_order_of_play():
    assert score_sheets(GAMES) == {1: [2, 0], 2: [0, 1], 3: [1, 3]}


def test_fire_marks_show_a_doubled_draw_the_points_cannot_show():
    """Task 39.19: a draw on "fire" is 2 points, the same as a plain win; the mark tells them apart."""
    assert doubled(0.5, 2) and not doubled(1.0, 2) and doubled(1.0, 4) and doubled(1.0, 5)
    assert not doubled(1.0, 3)       # a berserk win off fire: 2 + 1
    assert not doubled(0.0, 0)       # a loss is never doubled
    fire = [_game(1, 2, "1/2-1/2", 2, 1), _game(1, 2, "1-0", 4, 0), _game(2, 1, "1-0", 2, 0)]
    assert fire_sheets(fire) == {1: [True, True, False], 2: [False, False, False]}
    assert fire_sheets(GAMES) == {1: [False, False], 2: [False, False], 3: [False, False]}


def test_berserks_are_counted_per_player():
    assert berserks(GAMES) == {1: 1, 2: 0, 3: 1}


def test_the_summary_counts_finished_games_only():
    assert summary(GAMES, [1500, 1700, 1800]) == {
        "players": 3, "average_rating": 1667, "games": 3, "moves": 110,
        "white_wins": 33, "black_wins": 33, "draws": 33, "berserk_rate": 33,
    }


def test_an_empty_arena_has_no_shares():
    assert summary([], []) == {"players": 0, "average_rating": None, "games": 0, "moves": 0,
                               "white_wins": None, "black_wins": None, "draws": None, "berserk_rate": None}


async def test_the_arena_page_shows_score_lines_and_the_summary(client, db_session, test_user_1, test_user_2):
    now = datetime.now(UTC)
    item = Arena(base_time_ms=180_000, increment_ms=2_000, starts_at=now - timedelta(minutes=50),
                 ends_at=now + timedelta(minutes=10))
    db_session.add(item)
    await db_session.flush()
    for user, rating in ((test_user_1, 1600), (test_user_2, 1400)):
        db_session.add(ArenaPlayer(arena_id=item.id, user_id=user.id, rating=rating))
    game_ids = []
    for white, black, berserk in ((test_user_1, test_user_2, True), (test_user_2, test_user_1, False)):
        game = Game(white_player_id=white.id, black_player_id=black.id, status=GameStatus.COMPLETED, result="1-0")
        db_session.add(game)
        await db_session.flush()
        db_session.add(ArenaGame(arena_id=item.id, game_id=game.id, white_id=white.id, black_id=black.id,
                                 white_berserk=berserk))
        game_ids.append(game.id)
    await db_session.flush()
    # Each result is its own transaction, as in production (task 39.150): one transaction re-reading the players
    # under the lock dropped the first result's totals.
    await arena.on_game_finished(db_session, game_ids[0], "1-0", plies=51)      # player1 wins with berserk: 2 + 1
    await db_session.commit()
    await arena.on_game_finished(db_session, game_ids[1], "1/2-1/2", plies=90)
    await db_session.commit()

    statements: list[str] = []

    def count(conn, cursor, statement, *args):
        statements.append(statement)

    engine = db_session.bind.sync_engine  # the test database the API uses too
    event.listen(engine, "before_cursor_execute", count)
    try:
        page = client.get(f"{API}/{item.id}").json()
    finally:
        event.remove(engine, "before_cursor_execute", count)
    rows = {r["username"]: r for r in page["standings"]}
    assert rows["player1"]["sheet"] == [3, 1] and rows["player1"]["berserks"] == 1
    assert rows["player2"]["sheet"] == [0, 1] and rows["player2"]["berserks"] == 0
    assert (rows["player1"]["score"], rows["player1"]["games"]) == (4, 2)
    assert (rows["player2"]["score"], rows["player2"]["games"]) == (1, 2)
    assert rows["player1"]["fire_sheet"] == [False, False] and rows["player1"]["bye_points"] == []
    # Task 39.13: the polled page reads the arena's games once, and a running arena gets no summary.
    assert sum("FROM arena_games" in s and "white_berserk" in s for s in statements) == 1
    assert page["status"] != "finished" and page["summary"] is None

    item.ends_at = now - timedelta(minutes=1)  # the arena is over: the numbers under the podium appear
    await db_session.commit()
    page = client.get(f"{API}/{item.id}").json()
    assert page["status"] == "finished"
    assert page["summary"] == {"players": 2, "average_rating": 1500, "games": 2, "moves": 141,
                               "white_wins": 50, "black_wins": 0, "draws": 50, "berserk_rate": 25}


async def test_a_swiss_bye_is_listed_apart_from_the_games(client, db_session, test_user_1, test_user_2):
    """Task 39.19: a bye has no game row; its points come in bye_points, so the score line adds up to the score."""
    now = datetime.now(UTC)
    item = Arena(base_time_ms=180_000, increment_ms=0, starts_at=now - timedelta(minutes=50),
                 ends_at=now + timedelta(minutes=10), format="swiss", rounds=3, current_round=1)
    db_session.add(item)
    await db_session.flush()
    db_session.add(ArenaPlayer(arena_id=item.id, user_id=test_user_1.id, rating=1500, byes=1,
                               score=arena.points(1.0, 0), games=1))
    db_session.add(ArenaPlayer(arena_id=item.id, user_id=test_user_2.id, rating=1500))
    await db_session.commit()
    rows = {r["username"]: r for r in client.get(f"{API}/{item.id}").json()["standings"]}
    assert rows["player1"]["sheet"] == [] and rows["player1"]["bye_points"] == [arena.points(1.0, 0)]
    assert sum(rows["player1"]["sheet"]) + sum(rows["player1"]["bye_points"]) == rows["player1"]["score"]
    assert rows["player2"]["bye_points"] == []


async def test_a_requested_bye_adds_its_half_point_to_the_score_line(client, db_session, test_user_1, test_user_2):
    """
    Task 51.6: a round a player asked to sit out in a custom Swiss (task 47.4b) adds half a point to the score but had
    no place in bye_points, so the score line no longer added up to the score. Both kinds of bye are listed now.
    """
    now = datetime.now(UTC)
    item = Arena(base_time_ms=180_000, increment_ms=0, starts_at=now - timedelta(minutes=50),
                 ends_at=now + timedelta(minutes=10), format="swiss", rounds=5, current_round=4)
    db_session.add(item)
    await db_session.flush()
    game = Game(white_player_id=test_user_1.id, black_player_id=test_user_2.id, status=GameStatus.COMPLETED, result="1-0")
    db_session.add(game)
    await db_session.flush()
    db_session.add(ArenaGame(arena_id=item.id, game_id=game.id, white_id=test_user_1.id, black_id=test_user_2.id,
                             result="1-0", white_points=arena.points(1.0, 0), black_points=0, plies=40))
    full, half = arena.points(1.0, 0), arena.points(0.5, 0)
    db_session.add(ArenaPlayer(arena_id=item.id, user_id=test_user_1.id, rating=1500, byes=1, requested_byes=2,
                               score=full + full + 2 * half, games=4))
    db_session.add(ArenaPlayer(arena_id=item.id, user_id=test_user_2.id, rating=1500, requested_byes=1,
                               score=half, games=2))
    await db_session.commit()
    rows = {r["username"]: r for r in client.get(f"{API}/{item.id}").json()["standings"]}
    assert rows["player1"]["sheet"] == [full] and sorted(rows["player1"]["bye_points"]) == [half, half, full]
    assert rows["player2"]["sheet"] == [0] and rows["player2"]["bye_points"] == [half]
    for row in rows.values():
        assert sum(row["sheet"]) + sum(row["bye_points"]) == row["score"]
