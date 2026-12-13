"""
The three Elo systems of src/services/elo.py (task 46.7, R-7): the coefficients each rating had before they moved into
one module, and the update the rating modules build on them - so a change to one number is a visible, tested decision.
"""

import pytest

from src.models.user import User

from src.services import elo, ladder, puzzles
from src.services.ladder import Rung
from src.services.rating import PROVISIONAL_GAMES, RATING_FLOOR, FideEloSystem


@pytest.mark.parametrize(("system", "rating", "games", "k"), [
    (elo.GAMES, 1500, 0, 40), (elo.GAMES, 2500, 29, 40), (elo.GAMES, 1500, 30, 20), (elo.GAMES, 2399, 30, 20),
    (elo.GAMES, 2400, 30, 10),
    (elo.PUZZLES, 1500, 29, 40), (elo.PUZZLES, 2600, 30, 20),
    (elo.LADDER, 1500, 9, 40), (elo.LADDER, 2600, 10, 24),
])
def test_k_factor_of_each_system(system, rating, games, k):
    assert system.k_factor(rating, games) == k


def test_floors_and_the_names_the_modules_keep():
    assert (elo.GAMES.floor, elo.PUZZLES.floor, elo.LADDER.floor) == (100, 400, 100)
    assert elo.GAMES.bounded(60) == 100 and elo.PUZZLES.bounded(390) == 400 and elo.LADDER.bounded(101) == 101
    assert (RATING_FLOOR, PROVISIONAL_GAMES) == (100, 30)
    assert (puzzles.MIN_RATING, puzzles.PROVISIONAL_GAMES) == (400, 30)


def test_one_expected_score_everywhere():
    assert elo.expected_score(1500, 1500) == pytest.approx(0.5)
    assert elo.expected_score(1900, 1500) == pytest.approx(10 / 11)
    assert FideEloSystem.expected_score(1700, 1300) == elo.expected_score(1700, 1300)
    assert ladder.expected_score(1300, 1700) == elo.expected_score(1300, 1700)


def test_the_updates_are_unchanged():
    # A provisional win of equal ratings: +20 (K 40 x 0.5); an established one: +10; a master's: +5.
    assert FideEloSystem.calculate_new_ratings(1500, 1500, "1-0", 0, 0)[1] == 20
    assert FideEloSystem.calculate_new_ratings(1500, 1500, "1-0")[1] == 10
    assert FideEloSystem.calculate_new_ratings(2400, 2400, "1-0")[1] == 5
    assert puzzles.rating_delta(1500, 1500, 0, True, 0) == 20
    assert puzzles.rating_delta(1500, 1500, 30, False, 0) == -10


def test_a_half_set_top_step_is_refused():
    with pytest.raises(ValueError):
        elo.EloSystem(k_provisional=40, k_established=20, provisional_games=30, floor=100, k_top=10)


def test_a_puzzle_loss_at_the_floor_stops_at_400():
    delta = puzzles.rating_delta(405, 405, 30, False, 0)
    assert delta == -10
    assert elo.PUZZLES.bounded(405 + delta) == 400


@pytest.mark.parametrize(("rating", "games", "score", "after"), [
    (1500, 9, 1.0, 1520),     # the tenth game is still provisional: K 40
    (1500, 10, 1.0, 1512),    # from the eleventh: K 24
    (105, 30, 0.0, 100),      # a loss at the floor takes only what is above 100
])
async def test_the_ladder_update_through_apply_result(db_session, rating, games, score, after):
    user = User(username=f"elo{rating}{games}", hashed_password="pw", ladder_rating=rating, ladder_games=games)
    db_session.add(user)
    await db_session.flush()
    rung = Rung(key="archetype:elo-test", kind="archetype", id="elo-test", rating=rating, measured=True)
    outcome = await ladder.apply_result(db_session, user, rung, score, None)
    assert user.ladder_rating == after
    assert outcome is not None
