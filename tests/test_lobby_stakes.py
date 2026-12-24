"""
What a rated game would give (task 53.13): before accepting a lobby challenge the viewer sees their rating change for a
win, a draw and a loss. The server computes it by the calculation the finished game applies (rating.rating_stakes over
FideEloSystem.calculate_new_ratings), and only where the game would really be rated: a rated challenge of another
player, a viewer without the fair-play flag, a rating the viewer may see (matchmaker.add_lobby_stakes). The pure rule,
then the client's real path, GET /profile/matchmaking/queue.
"""

import pytest

from src.models.game_outcome import GameResult
from src.models.user import User
from src.services.matchmaker import add_lobby_stakes
from src.services.rating import elo_calculator, rating_stakes

API = "/api/v1/profile"
BLITZ = (180_000, 0)


@pytest.mark.parametrize(("rating", "games", "opponent"), [
    (1500, 30, 1500), (1400, 30, 1600), (1600, 5, 1400), (2450, 80, 2300), (1200, 0, 1900), (105, 30, 105),
])
def test_the_stakes_are_the_changes_the_finished_game_applies(rating, games, opponent):
    stakes = rating_stakes(rating, games, opponent)
    as_white = {name: elo_calculator.calculate_new_ratings(rating, opponent, result, white_games=games)[1]
                for name, result in (("win", GameResult.WHITE_WINS), ("draw", GameResult.DRAW),
                                     ("loss", GameResult.BLACK_WINS))}
    as_black = {name: elo_calculator.calculate_new_ratings(opponent, rating, result, black_games=games)[3]
                for name, result in (("win", GameResult.BLACK_WINS), ("draw", GameResult.DRAW),
                                     ("loss", GameResult.WHITE_WINS))}
    assert stakes == as_white == as_black


@pytest.mark.parametrize(("rating", "games", "opponent", "expected"), [
    (1500, 30, 1500, {"win": 10, "draw": 0, "loss": -10}),     # K 20, an even game
    (1500, 3, 1500, {"win": 20, "draw": 0, "loss": -20}),      # a provisional rating: K 40
    (2400, 30, 2400, {"win": 5, "draw": 0, "loss": -5}),       # from 2400: K 10
    (1400, 30, 1600, {"win": 15, "draw": 5, "loss": -5}),      # the weaker side gains from a draw
    (105, 30, 105, {"win": 10, "draw": 0, "loss": -5}),        # the floor of 100 bounds the loss
])
def test_the_stakes_follow_the_k_factor_the_expectation_and_the_floor(rating, games, opponent, expected):
    assert rating_stakes(rating, games, opponent) == expected


def _viewer(**ratings) -> User:
    return User(id=7, username="viewer", is_cheater=False, bullet_rating=1500, bullet_games_played=30,
                blitz_rating=1500, blitz_games_played=30, **ratings)


def _row(user_id=8, rating=1500, rated=True, category="blitz", **extra) -> dict:
    return {"user_id": user_id, "username": "other", "rating": rating, "rated": rated, "category": category, **extra}


def test_a_rated_challenge_of_another_player_gets_the_viewers_stakes_in_its_category():
    viewer = _viewer()
    viewer.bullet_rating, viewer.bullet_games_played = 1300, 4
    blitz, bullet = add_lobby_stakes([_row(category="blitz"), _row(user_id=9, category="bullet")], viewer)
    assert blitz["stakes"] == rating_stakes(1500, 30, 1500)
    assert bullet["stakes"] == rating_stakes(1300, 4, 1500)


@pytest.mark.parametrize("row", [
    _row(user_id=7),                                    # the viewer's own challenge
    _row(rated=False),                                  # a friendly game
    _row(rating=None, username=None, hidden=True),      # a child the viewer may not see
])
def test_no_stakes_where_the_game_would_not_be_rated_or_the_rating_is_not_shown(row):
    (seen,) = add_lobby_stakes([row], _viewer())
    assert "stakes" not in seen


def test_a_flagged_viewer_sees_no_stakes_since_the_game_would_be_casual():
    viewer = _viewer()
    viewer.is_cheater = True
    (seen,) = add_lobby_stakes([_row()], viewer)
    assert "stakes" not in seen


def _join(client, token, rated=True):
    joined = client.post(f"{API}/matchmaking/join",
                         json={"base_time_ms": BLITZ[0], "increment_ms": BLITZ[1], "rated": rated},
                         headers={"Authorization": f"Bearer {token}"})
    assert joined.json() == {"active": False, "queued": True}


async def test_the_lobby_shows_another_player_what_accepting_would_give(client, db_session, test_user_1,
                                                                       token_user_1, test_user_2, token_user_2):
    test_user_1.blitz_rating = 1600
    test_user_2.blitz_rating, test_user_2.blitz_games_played = 1400, 30
    await db_session.commit()
    _join(client, token_user_1)

    (row,) = client.get(f"{API}/matchmaking/queue", headers={"Authorization": f"Bearer {token_user_2}"}).json()
    assert row["stakes"] == {"win": 15, "draw": 5, "loss": -5} == rating_stakes(1400, 30, 1600)
    (own,) = client.get(f"{API}/matchmaking/queue", headers={"Authorization": f"Bearer {token_user_1}"}).json()
    assert "stakes" not in own
    (guest,) = client.get(f"{API}/matchmaking/queue").json()
    assert "stakes" not in guest


async def test_a_friendly_challenge_and_a_flagged_viewer_get_no_stakes(client, db_session, test_user_1, token_user_1,
                                                                       test_user_2, token_user_2):
    viewer = {"Authorization": f"Bearer {token_user_2}"}
    _join(client, token_user_1, rated=False)
    (row,) = client.get(f"{API}/matchmaking/queue", headers=viewer).json()
    assert row["rated"] is False and "stakes" not in row

    _join(client, token_user_1, rated=True)
    test_user_2.is_cheater = True
    await db_session.commit()
    (row,) = client.get(f"{API}/matchmaking/queue", headers=viewer).json()
    assert row["rated"] is True and "stakes" not in row
