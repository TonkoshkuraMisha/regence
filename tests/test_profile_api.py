"""
Profile REST API: player search by name, leaderboard, game history with pagination and
sorting, PGN, active and live games, HTTP duplicates of lobby actions; an arena no-show in the history and the
statistics as the arena counted it (task 42.17).
"""

from datetime import UTC, datetime, timedelta

import pytest

from src.models.arena import Arena, ArenaGame
from src.models.game import Game, GameStatus
from src.models.user import User
from src.services.game_state import state_manager
from tests.state_setup import set_state_fields

API = "/api/v1/profile"


def _user(username: str, *, key: bool = True, blitz: int = 1500, bullet: int = 1400, **extra) -> User:
    return User(
        username=username,
        username_key=username.casefold() if key else None,
        hashed_password="fakehash",
        bullet_rating=bullet, blitz_rating=blitz, rapid_rating=1600, classical_rating=1700,
        **extra,
    )


async def _add(db, *objs):
    db.add_all(objs)
    await db.commit()
    for obj in objs:
        await db.refresh(obj)
    return objs


def _game(white: User, black: User, **fields) -> Game:
    values = {
        "white_player_id": white.id, "black_player_id": black.id,
        "status": GameStatus.COMPLETED, "result": "1-0",
        "pgn": '[Event "Casual"]\n\n1. e4 e5 2. Qh5 Nc6 3. Bc4 Nf6 4. Qxf7# 1-0',
        "base_time_ms": 180000, "increment_ms": 0,
        "finished_at": datetime(2026, 11, 1, tzinfo=UTC),
    }
    values.update(fields)
    return Game(**values)


def _auth(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


# --- Player search by name ----------------------------------------------------------------------

async def test_profile_by_exact_name_returns_all_category_ratings(client, db_session):
    await _add(db_session, _user("Alice"))

    res = client.get(f"{API}/Alice")

    assert res.status_code == 200
    body = res.json()
    assert body["username"] == "Alice"
    assert (body["bullet_rating"], body["blitz_rating"], body["rapid_rating"], body["classical_rating"]) == (
        1400, 1500, 1600, 1700,
    )
    assert "trust_factor" not in body and "hashed_password" not in body


async def test_profile_names_the_club_title_by_the_rule_of_the_achievements(client, db_session):
    # Task 44.2: the profile header shows the club title, so the profile answer names it - by the same rule as
    # /achievements (achievements.title), without asking that route, which also records unlocked achievements.
    await _add(db_session, _user("Fresh"), _user("Seasoned", blitz=1750, blitz_games_played=10))

    assert client.get(f"{API}/Fresh").json()["title"] == "newcomer"
    assert client.get(f"{API}/Seasoned").json()["title"] == "candidate"


async def test_profile_lookup_ignores_case(client, db_session):
    await _add(db_session, _user("Alice"), _user("Steinitz, William", key=False, is_bot=True))

    assert client.get(f"{API}/alice").json()["username"] == "Alice"
    # An archive player without username_key is found by name, case-insensitively.
    assert client.get(f"{API}/steinitz, william").json()["username"] == "Steinitz, William"


@pytest.mark.parametrize("query", ["Ali", "lic", "%", "_____", "A%"])
async def test_partial_or_wildcard_name_is_not_found(client, db_session, query):
    """Substring search used to open a stranger's profile by part of the name."""
    await _add(db_session, _user("Alice"))

    assert client.get(f"{API}/{query}").status_code == 404
    assert client.get(f"{API}/{query}/games").status_code == 404


# --- Leaderboard --------------------------------------------------------------------------------

async def test_leaderboard_ranks_by_category_and_hides_bots_and_cheaters(client, db_session):
    await _add(
        db_session,
        _user("fast", bullet=2100, blitz=1300),
        _user("solid", bullet=1300, blitz=2000),
        _user("engine_bot", bullet=2900, blitz=2900, is_bot=True),
        _user("caught", bullet=2800, blitz=2800, is_cheater=True),
    )

    bullet = client.get(f"{API}/leaderboard", params={"category": "bullet"}).json()
    blitz = client.get(f"{API}/leaderboard").json()  # blitz by default

    assert [(p["rank"], p["username"], p["rating"]) for p in bullet] == [(1, "fast", 2100), (2, "solid", 1300)]
    assert [p["username"] for p in blitz] == ["solid", "fast"]


async def test_leaderboard_says_whose_rating_is_provisional(client, db_session):
    # Task 46.6: per category - 30 bullet games settle the bullet rating only.
    veteran = _user("veteran", bullet=2000, blitz=2000)
    veteran.bullet_games_played = 30
    await _add(db_session, veteran, _user("newcomer", bullet=1500, blitz=1500))

    bullet = client.get(f"{API}/leaderboard", params={"category": "bullet"}).json()
    blitz = client.get(f"{API}/leaderboard").json()

    assert [(p["username"], p["provisional"]) for p in bullet] == [("veteran", False), ("newcomer", True)]
    assert [p["provisional"] for p in blitz] == [True, True]


async def test_leaderboard_respects_limit_and_validates_params(client, db_session):
    await _add(db_session, *[_user(f"p{i}", blitz=1500 + i) for i in range(5)])

    assert [p["username"] for p in client.get(f"{API}/leaderboard", params={"limit": 2}).json()] == ["p4", "p3"]
    assert client.get(f"{API}/leaderboard", params={"limit": 0}).status_code == 422
    assert client.get(f"{API}/leaderboard", params={"limit": 101}).status_code == 422
    assert client.get(f"{API}/leaderboard", params={"category": "hyperbullet"}).status_code == 422


# --- Game history ------------------------------------------------------------------------------

async def test_user_games_lists_only_completed_games_with_pgn(client, db_session):
    alice, bob = await _add(db_session, _user("alice"), _user("bob"))
    await _add(
        db_session,
        _game(alice, bob, pgn_date="2026.10.01"),
        _game(bob, alice, result="0-1", pgn_date="2026.10.02"),
        _game(alice, bob, status=GameStatus.IN_PROGRESS, result=None),
        _game(alice, bob, status=GameStatus.ABORTED, result=None),
        _game(alice, bob, pgn=None),
        _game(alice, bob, pgn=""),
    )

    body = client.get(f"{API}/alice/games").json()

    assert body["total"] == 2
    assert [item["pgn_date"] for item in body["items"]] == ["2026.10.02", "2026.10.01"]
    assert all(item["status"] == "COMPLETED" for item in body["items"])


async def test_user_games_rating_is_taken_from_the_game_category(client, db_session):
    alice, bob = await _add(db_session, _user("alice", bullet=1111, blitz=2222), _user("bob"))
    await _add(db_session, _game(alice, bob, base_time_ms=60000, pgn_date="2026.10.01"))  # bullet 1+0

    item = client.get(f"{API}/alice/games").json()["items"][0]

    assert item["white_username"] == "alice" and item["white_rating"] == 1111


async def test_user_games_pagination_and_sorting(client, db_session):
    alice, bob = await _add(db_session, _user("alice"), _user("bob"))
    dates = ["2026.01.05", "2026.03.01", "2026.02.10", "????.??.??"]
    await _add(db_session, *[_game(alice, bob, pgn_date=date) for date in dates])

    desc = client.get(f"{API}/alice/games", params={"limit": 2}).json()
    rest = client.get(f"{API}/alice/games", params={"limit": 2, "offset": 2}).json()
    asc = client.get(f"{API}/alice/games", params={"sort": "asc"}).json()

    assert desc["total"] == rest["total"] == 4
    # Games with an unknown date are always last, in both directions.
    assert [i["pgn_date"] for i in desc["items"] + rest["items"]] == [
        "2026.03.01", "2026.02.10", "2026.01.05", "????.??.??",
    ]
    assert [i["pgn_date"] for i in asc["items"]] == ["2026.01.05", "2026.02.10", "2026.03.01", "????.??.??"]
    assert client.get(f"{API}/alice/games", params={"limit": 0}).status_code == 422
    assert client.get(f"{API}/alice/games", params={"offset": -1}).status_code == 422


async def test_user_games_fill_missing_metadata_from_pgn(client, db_session):
    alice, bob = await _add(db_session, _user("alice"), _user("bob"))
    pgn = (
        '[Event "Club"]\n[Site "Riga"]\n[Date "1960.04.12"]\n[Result "1/2-1/2"]\n[ECO "C42"]\n\n'
        "1. e4 e5 2. Nf3 Nf6 1/2-1/2"
    )
    await _add(db_session, _game(alice, bob, pgn=pgn, result="*", pgn_date=None, site=None, eco=None))

    item = client.get(f"{API}/alice/games").json()["items"][0]

    assert (item["result"], item["pgn_date"], item["site"], item["eco"]) == ("1/2-1/2", "1960.04.12", "Riga", "C42")


# --- PGN ----------------------------------------------------------------------------------------

async def test_download_pgn(client, db_session):
    alice, bob = await _add(db_session, _user("alice"), _user("bob"))
    (game,) = await _add(db_session, _game(alice, bob))

    res = client.get(f"{API}/games/{game.id}/pgn")

    assert res.status_code == 200
    assert res.headers["content-type"].startswith("application/x-chess-pgn")
    assert f"regence_game_{game.id}.pgn" in res.headers["content-disposition"]
    assert "Qxf7#" in res.text
    assert client.get(f"{API}/games/999999/pgn").status_code == 404


# --- Active and live games ----------------------------------------------------------------------

async def test_my_profile_requires_auth_and_hides_trust_factor(client, test_user_1, token_user_1):
    assert client.get(f"{API}/me").status_code == 401

    body = client.get(f"{API}/me", headers=_auth(token_user_1)).json()

    assert body["username"] == "player1"
    assert body["is_cheater"] is False
    assert "trust_factor" not in body


async def test_my_active_game_snapshot(client, test_user_1, test_user_2, token_user_1, token_user_2):
    assert client.get(f"{API}/games/my-active", headers=_auth(token_user_1)).json() == {"active": False}

    await state_manager.initialize_game(
        game_id=501, white_id=test_user_1.id, black_id=test_user_2.id, base_time_ms=300000, increment_ms=3000,
    )
    await state_manager.redis.set(f"user:{test_user_1.id}:current_game", "501")
    await state_manager.redis.set(f"user:{test_user_2.id}:current_game", "501")

    white = client.get(f"{API}/games/my-active", headers=_auth(token_user_1)).json()
    black = client.get(f"{API}/games/my-active", headers=_auth(token_user_2)).json()

    assert white["active"] is True and white["game_id"] == 501
    assert (white["color"], black["color"]) == ("white", "black")
    assert white["opponent_id"] == test_user_2.id
    assert white["white_username"] == "player1" and white["black_username"] == "player2"
    assert white["base_time_ms"] == 300000 and white["increment_ms"] == 3000
    assert 0 < white["white_time_ms"] <= 300000 and white["black_time_ms"] == 300000
    assert "opponent_gone_ms" not in white       # both are here: no claim panel
    # Task 46.6: 5+3 is blitz; neither test account has 30 blitz games, so both bars show "?".
    assert (white["white_provisional"], white["black_provisional"]) == (True, True)


async def test_my_active_game_tells_that_the_opponent_is_gone(client, test_user_1, test_user_2, token_user_1):
    """Task 51.3: a client that took the game by polling gets the claim window too, as the WebSocket snapshot gives it."""
    await state_manager.initialize_game(
        game_id=503, white_id=test_user_1.id, black_id=test_user_2.id, base_time_ms=300000, increment_ms=0,
    )
    await state_manager.redis.set(f"user:{test_user_1.id}:current_game", "503")
    gone_since = state_manager.clock.now_ms() - 40_000
    await set_state_fields(503, {"black_disconnected": "true", "black_disconnect_started_at": gone_since})

    white = client.get(f"{API}/games/my-active", headers=_auth(token_user_1)).json()
    assert white["opponent_gone_ms"] >= 40_000
    assert white["claim_after_ms"] > 0 and white["max_wait_ms"] >= 0


async def test_my_active_game_ignores_foreign_or_finished_game(client, test_user_1, token_user_1):
    await state_manager.initialize_game(game_id=502, white_id=7001, black_id=7002, base_time_ms=60000, increment_ms=0)
    await state_manager.redis.set(f"user:{test_user_1.id}:current_game", "502")

    assert client.get(f"{API}/games/my-active", headers=_auth(token_user_1)).json() == {"active": False}


async def test_live_games_list(client, db_session):
    alice, bob = await _add(db_session, _user("alice", bullet=1900), _user("bob", bullet=1800))
    assert client.get(f"{API}/games/live").json() == []

    await state_manager.initialize_game(game_id=601, white_id=alice.id, black_id=bob.id, base_time_ms=60000, increment_ms=0)
    await state_manager.initialize_game(game_id=602, white_id=bob.id, black_id=alice.id, base_time_ms=60000, increment_ms=0)
    await state_manager.redis.hset("game:602:state", mapping={"status": "completed"})
    await state_manager.redis.sadd("active_games", "not-a-number")

    live = client.get(f"{API}/games/live").json()

    assert [g["game_id"] for g in live] == [601]
    assert (live[0]["white_username"], live[0]["white_rating"]) == ("alice", 1900)  # bullet 1+0
    assert (live[0]["black_username"], live[0]["black_rating"]) == ("bob", 1800)
    assert live[0]["spectators_count"] == 0


# --- HTTP duplicates of lobby actions -----------------------------------------------------------

async def test_http_queue_join_list_and_leave(client, test_user_1, token_user_1):
    joined = client.post(
        f"{API}/matchmaking/join", headers=_auth(token_user_1), json={"base_time_ms": 300000, "increment_ms": 0},
    ).json()
    assert joined == {"active": False, "queued": True}

    queue = client.get(f"{API}/matchmaking/queue").json()
    assert [(p["username"], p["base_time_ms"]) for p in queue] == [("player1", 300000)]

    assert client.post(f"{API}/matchmaking/leave", headers=_auth(token_user_1)).json() == {"status": "left"}
    assert client.get(f"{API}/matchmaking/queue").json() == []


async def test_http_accept_own_or_missing_challenge(client, test_user_1, token_user_1):
    own = client.post(f"{API}/matchmaking/accept/{test_user_1.id}", headers=_auth(token_user_1))
    missing = client.post(f"{API}/matchmaking/accept/987654", headers=_auth(token_user_1))

    assert own.status_code == 400
    assert missing.status_code in (404, 409)


# --- Totals and rating history ------------------------------------------------------------


def _rated(white: User, black: User, result: str, day: int, deltas: tuple[int, int], **fields) -> Game:
    """A rated blitz game with stored pre-game ratings and changes."""
    values = {
        "result": result, "is_rated": True, "finished_at": datetime(2026, 11, day, tzinfo=UTC),
        "white_initial_rating": 1500, "black_initial_rating": 1500,
        "white_rating_delta": deltas[0], "black_rating_delta": deltas[1],
    }
    values.update(fields)
    return _game(white, black, **values)


async def test_stats_count_all_games_from_the_owner_side(client, db_session):
    alice, bob = await _add(db_session, _user("Alice"), _user("Bob"))
    await _add(
        db_session,
        _game(alice, bob, result="1-0"),          # win as White
        _game(bob, alice, result="0-1"),          # win as Black
        _game(bob, alice, result="1-0"),          # loss
        _game(alice, bob, result="1/2-1/2"),      # draw
        _game(alice, bob, result="*", status=GameStatus.ABORTED),     # not in the history
        _game(alice, bob, result="1-0", pgn=None),                     # no move record
    )

    body = client.get(f"{API}/Alice/stats").json()

    assert (body["total"], body["wins"], body["draws"], body["losses"]) == (4, 2, 1, 1)
    assert set(body["rated_games"]) == {"bullet", "blitz", "rapid", "classical"}
    bob_stats = client.get(f"{API}/Bob/stats").json()
    assert (bob_stats["wins"], bob_stats["losses"]) == (1, 2)
    assert client.get(f"{API}/nobody/stats").status_code == 404


async def test_stats_of_a_player_without_games(client, db_session):
    await _add(db_session, _user("Newbie"))
    body = client.get(f"{API}/Newbie/stats").json()
    assert (body["total"], body["wins"], body["draws"], body["losses"]) == (0, 0, 0, 0)


async def test_rating_history_uses_stored_ratings_in_chronological_order(client, db_session):
    alice, bob = await _add(db_session, _user("Alice"), _user("Bob"))
    await _add(
        db_session,
        _rated(alice, bob, "1-0", day=3, deltas=(8, -8), white_initial_rating=1512, black_initial_rating=1488),
        _rated(alice, bob, "1-0", day=1, deltas=(12, -12)),
        _rated(bob, alice, "1-0", day=2, deltas=(10, -10), white_initial_rating=1488, black_initial_rating=1512),
    )

    body = client.get(f"{API}/Alice/rating-history?category=blitz").json()

    assert body["category"] == "blitz" and body["current_rating"] == 1500
    assert [(p["rating"], p["delta"], p["color"]) for p in body["points"]] == [
        (1512, 12, "white"), (1502, -10, "black"), (1520, 8, "white"),
    ]
    assert body["points"][0]["finished_at"].startswith("2026-11-01")


async def test_rating_history_is_split_by_category_and_skips_unrated(client, db_session):
    alice, bob = await _add(db_session, _user("Alice"), _user("Bob"))
    await _add(
        db_session,
        _rated(alice, bob, "1-0", day=1, deltas=(9, -9)),                                       # blitz 3+0
        _rated(alice, bob, "1-0", day=2, deltas=(7, -7), base_time_ms=60000),                    # bullet 1+0
        _rated(alice, bob, "1-0", day=3, deltas=(5, -5), base_time_ms=120000, increment_ms=2000),  # 2+2 = blitz
        _rated(alice, bob, "1-0", day=4, deltas=(0, 0), is_rated=False),                          # casual
        _rated(alice, bob, "1-0", day=5, deltas=(4, -4), base_time_ms=600000),                   # rapid 10+0
    )

    def deltas(category: str) -> list[int]:
        return [p["delta"] for p in client.get(f"{API}/Alice/rating-history?category={category}").json()["points"]]

    assert deltas("blitz") == [9, 5]
    assert deltas("bullet") == [7]
    assert deltas("rapid") == [4]
    assert deltas("classical") == []


async def test_rating_history_limit_keeps_the_latest_games(client, db_session):
    alice, bob = await _add(db_session, _user("Alice"), _user("Bob"))
    await _add(db_session, *[_rated(alice, bob, "1-0", day=day, deltas=(day, -day)) for day in range(1, 6)])

    points = client.get(f"{API}/Alice/rating-history?limit=2").json()["points"]

    assert [p["delta"] for p in points] == [4, 5]
    assert client.get(f"{API}/Alice/rating-history?category=chess960").status_code == 422
    assert client.get(f"{API}/nobody/rating-history").status_code == 404


@pytest.mark.parametrize(("base_ms", "inc_ms"), [
    (60000, 0), (179000, 0), (180000, 0), (120000, 2000), (479000, 0), (480000, 0), (300000, 5000),
    (1499000, 0), (1500000, 0), (900000, 15000),
])
def test_sql_category_bounds_match_classification(base_ms, inc_ms):
    """Boundaries for the SQL selection and classify_time_control: one rule, not two similar ones."""
    from src.services.rating import ESTIMATED_MOVES, category_duration_bounds_ms, classify_time_control

    estimated = base_ms + ESTIMATED_MOVES * inc_ms
    matching = [
        category for category in ("bullet", "blitz", "rapid", "classical")
        if (category_duration_bounds_ms(category)[0] or 0) <= estimated
        and (category_duration_bounds_ms(category)[1] is None or estimated < category_duration_bounds_ms(category)[1])
    ]
    assert matching == [classify_time_control(base_ms, inc_ms)]


async def test_rating_history_shows_tournament_bot_games_and_refunds(client, db_session):
    """
    Task 46.7 (R-4 of the consistency review of 09.12): a tournament game against a bot changes the player's rating but
    stores only the player's side (the bot has no rating change), so the chart, which required both sides, never showed
    it; a refund after a cheater (a "compensation" row of the rating ledger) never appeared either. The chart takes a
    game where the player's own side is stored, and the refunds of the ledger, in time order.
    """
    from src.models.rating_history import RatingHistory

    alice, bob = await _add(db_session, _user("Alice"), _user("Bob"))
    bot_game, cheat_game = await _add(
        db_session,
        _rated(alice, bob, "1-0", day=2, deltas=(9, -9), black_initial_rating=None, black_rating_delta=None),
        _rated(bob, alice, "1-0", day=1, deltas=(6, -6), white_initial_rating=1506, black_initial_rating=1494),
    )
    db_session.add(RatingHistory(game_id=cheat_game.id, user_id=alice.id, kind="compensation", category="blitz",
                                 rating_before=1509, rating_after=1515, delta=6,
                                 created_at=datetime(2026, 11, 3, tzinfo=UTC)))
    await db_session.commit()

    points = client.get(f"{API}/Alice/rating-history?category=blitz").json()["points"]
    assert [(p["game_id"], p["rating"], p["delta"], p.get("kind")) for p in points] == [
        (cheat_game.id, 1488, -6, "game"), (bot_game.id, 1509, 9, "game"), (cheat_game.id, 1515, 6, "compensation"),
    ]


async def test_the_rating_chart_keeps_the_newest_points_within_the_limit(client, db_session):
    """
    Review of 17.12: the ledger points were read oldest first under the limit, so past the limit the newest were dropped
    and the line no longer ended at the current rating; games and ledger points together also reached twice the limit.
    """
    from src.models.rating_history import RatingHistory

    alice, bob = await _add(db_session, _user("Alice"), _user("Bob"))
    games = await _add(db_session, *(_rated(bob, alice, "1-0", day=1, deltas=(6, -6)) for _ in range(3)))
    for game, (day, rating) in zip(games, ((3, 1512), (4, 1518), (5, 1524)), strict=True):
        db_session.add(RatingHistory(game_id=game.id, user_id=alice.id, kind="compensation", category="blitz",
                                     rating_before=rating - 6, rating_after=rating, delta=6,
                                     created_at=datetime(2026, 11, day, tzinfo=UTC)))
    await db_session.commit()

    points = client.get(f"{API}/Alice/rating-history?category=blitz&limit=2").json()["points"]
    assert [p["rating"] for p in points] == [1518, 1524]


async def test_equal_ratings_are_ordered_by_games_then_by_the_earlier_account(client, db_session):
    """Task 46.6 (R-11): the leaderboard had no second key - equal ratings could swap places between two requests."""
    first, second, third = await _add(db_session, _user("Early", blitz=1600), _user("Busy", blitz=1600),
                                      _user("Late", blitz=1600))
    second.blitz_games_played = 40
    await db_session.commit()
    ranks = [(row["rank"], row["username"]) for row in client.get(f"{API}/leaderboard?category=blitz").json()
             if row["username"] in ("Early", "Busy", "Late")]
    assert ranks == [(1, "Busy"), (2, "Early"), (3, "Late")]


# --- An arena no-show in the history and the statistics (task 42.17) --------------------------------------------

async def _no_show(db, white: User, black: User, arena_result: str | None) -> Game:
    """A first-move no-show of an arena: games keeps ABORTED and "*", the arena row holds what the arena counted."""
    start = datetime(2026, 11, 1, 18, tzinfo=UTC)
    arena = Arena(base_time_ms=180_000, increment_ms=0, starts_at=start, ends_at=start + timedelta(hours=1))
    game = _game(white, black, status=GameStatus.ABORTED, result="*", pgn=None)
    db.add_all([arena, game])
    await db.flush()
    db.add(ArenaGame(arena_id=arena.id, game_id=game.id, white_id=white.id, black_id=black.id, result=arena_result,
                     white_points=2 if arena_result == "1-0" else 0, black_points=2 if arena_result == "0-1" else 0))
    await db.commit()
    return game


async def test_an_arena_no_show_is_a_win_or_a_loss_in_the_history_and_the_statistics(client, db_session):
    alice, bob = await _add(db_session, _user("alice"), _user("bob"))
    await _add(db_session, _game(alice, bob, result="1/2-1/2", pgn_date="2026.10.01"))
    no_show = await _no_show(db_session, alice, bob, "1-0")      # Black did not move: White wins by no-show
    await _no_show(db_session, alice, bob, "*")                  # an abort with no known side: not a result
    await _add(db_session, _game(alice, bob, status=GameStatus.ABORTED, result=None, pgn=None))   # no arena

    history = client.get(f"{API}/alice/games").json()
    assert history["total"] == 2
    row = next(item for item in history["items"] if item["game_id"] == no_show.id)
    assert (row["result"], row["no_show"], row["status"]) == ("1-0", True, "ABORTED")
    assert all(item["no_show"] is False for item in history["items"] if item["game_id"] != no_show.id)

    alice_stats = client.get(f"{API}/alice/stats").json()
    assert (alice_stats["total"], alice_stats["wins"], alice_stats["draws"], alice_stats["losses"]) == (2, 1, 1, 0)
    bob_stats = client.get(f"{API}/bob/stats").json()
    assert (bob_stats["total"], bob_stats["wins"], bob_stats["losses"]) == (2, 0, 1)


async def test_the_open_api_still_lists_only_games_with_a_move_record(client, db_session):
    alice, bob = await _add(db_session, _user("alice"), _user("bob"))
    await _add(db_session, _game(alice, bob))
    await _no_show(db_session, alice, bob, "1-0")

    assert client.get("/api/v1/public/players/alice").json()["games"] == 1
    assert client.get("/api/v1/public/players/alice/games").json()["total"] == 1


async def test_http_accept_lost_to_a_busy_player_answers_409(client, test_user_1, token_user_1, monkeypatch):
    """players_busy is refused after the matchmaker rolled the request's session back, which expires the current user:
    the route reads the player's id as a plain value, not a lazy load (MissingGreenlet - a 500)."""
    from sqlalchemy import text

    from src.services.matchmaker import MatchmakingError, matchmaker

    async def busy(*, db, **kwargs):
        await db.execute(text("SELECT 1"))     # the matchmaker's own reads: the rollback below ends a real transaction
        await db.rollback()
        raise MatchmakingError("players_busy")

    monkeypatch.setattr(matchmaker, "accept_challenge", busy)
    response = client.post(f"{API}/matchmaking/accept/987654", headers=_auth(token_user_1))
    assert response.status_code == 409, response.text


async def test_http_join_refused_after_a_rollback_answers_409(client, test_user_1, token_user_1, monkeypatch):
    """Cold audit 16.12, #1: join_queue can refuse self_in_game after it rolled the request's session back (a lost
    players_busy race), which expires the current user: the route reads the player's id as a plain value."""
    from sqlalchemy import text

    from src.services.matchmaker import MatchmakingError, matchmaker

    async def refused(*, db, **kwargs):
        await db.execute(text("SELECT 1"))     # the matchmaker's own reads: the rollback below ends a real transaction
        await db.rollback()
        raise MatchmakingError("self_in_game")

    monkeypatch.setattr(matchmaker, "join_queue", refused)
    response = client.post(f"{API}/matchmaking/join", headers=_auth(token_user_1),
                           json={"base_time_ms": 300000, "increment_ms": 0})
    assert response.status_code == 409, response.text
