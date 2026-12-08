"""
A child's profile is closed to strangers (task 44.5, step 1; owner decision of 08.12.2026 on top of decision 9.1). On the
client's real path (HTTP), for a guest, a stranger, a player the child follows and the child:
- /profile/<child> and everything under it (stats, rating history, games, activity, achievements) answer user_not_found
  to a guest or a stranger - exactly like an unknown name - and work for the child and the players the child follows;
- the site's leaderboard leaves the child out for a guest or a stranger;
- in the game history of an adult, a game against a hidden child shows no name or rating of the child, unless the viewer
  played that game or the child follows the viewer;
- the PGN of a finished game against a hidden child carries "?" for the child's name and rating.
"""

import pytest

from src.core.security import create_user_token
from src.models.game import Game, GameStatus
from src.models.social import Follow
from src.models.user import User

API = "/api/v1/profile"
CHILD_ROUTES = ["", "/stats", "/rating-history", "/games", "/activity", "/achievements"]


def auth(user: User | None) -> dict:
    return {"Authorization": f"Bearer {create_user_token(user)}"} if user else {}


@pytest.fixture
async def family(db_session):
    """A child, an adult who played the child, a stranger and a friend the child follows; one finished game."""
    kid, adult, stranger, friend = users = [
        User(username=name, hashed_password="pw", kid_mode=name == "kid_p", blitz_rating=rating)
        for name, rating in (("kid_p", 2400), ("adult_p", 1500), ("stranger_p", 1400), ("friend_p", 1300))]
    db_session.add_all(users)
    await db_session.commit()
    db_session.add(Follow(follower_id=kid.id, followee_id=friend.id))
    game = Game(white_player_id=adult.id, black_player_id=kid.id, status=GameStatus.COMPLETED, result="0-1",
                base_time_ms=180000, increment_ms=0,
                pgn='[White "adult_p"]\n[Black "kid_p"]\n[WhiteElo "1500"]\n[BlackElo "2400"]\n[Result "0-1"]\n\n'
                    '1. f3 e5 2. g4 Qh4# 0-1')
    db_session.add(game)
    await db_session.commit()
    return kid, adult, stranger, friend, game


@pytest.mark.parametrize("route", CHILD_ROUTES)
async def test_a_childs_profile_is_unknown_to_guests_and_strangers(client, family, route):
    kid, _adult, stranger, friend, _game = family
    for viewer in (None, stranger):
        answer = client.get(f"{API}/kid_p{route}", headers=auth(viewer))
        assert answer.status_code == 404 and answer.json()["detail"]["code"] == "user_not_found", (route, viewer)
    for viewer in (friend, kid):
        assert client.get(f"{API}/kid_p{route}", headers=auth(viewer)).status_code == 200, (route, viewer)


async def test_the_leaderboard_leaves_a_hidden_child_out(client, family):
    kid, _adult, stranger, friend, _game = family

    def names(viewer) -> list[str]:
        return [row["username"] for row in client.get(f"{API}/leaderboard", params={"category": "blitz"},
                                                      headers=auth(viewer)).json()]

    assert "kid_p" not in names(None)
    assert "kid_p" not in names(stranger)
    assert names(friend)[0] == "kid_p"           # the child follows this player
    assert names(kid)[0] == "kid_p"              # the child sees themselves


async def test_an_adults_history_hides_a_child_opponent_from_strangers(client, family):
    kid, adult, stranger, friend, _game = family

    def row(viewer) -> dict:
        return client.get(f"{API}/adult_p/games", headers=auth(viewer)).json()["items"][0]

    for viewer in (None, stranger):
        seen = row(viewer)
        assert (seen["black_username"], seen["black_rating"], seen["black_hidden"]) == (None, None, True)
        assert seen["white_username"] == "adult_p" and not seen["white_hidden"]
    for viewer in (adult, friend):               # the adult played the game; the child follows the friend
        assert row(viewer)["black_username"] == "kid_p"


async def test_the_pgn_of_a_finished_game_hides_the_childs_name_and_rating(client, family):
    kid, adult, stranger, friend, game = family

    def pgn(viewer) -> str:
        answer = client.get(f"{API}/games/{game.id}/pgn", headers=auth(viewer))
        assert answer.status_code == 200
        return answer.text

    for viewer in (None, stranger):
        text = pgn(viewer)
        assert '[Black "?"]' in text and '[BlackElo "?"]' in text and "kid_p" not in text and "2400" not in text
        assert '[White "adult_p"]' in text
    for viewer in (adult, friend, kid):
        assert '[Black "kid_p"]' in pgn(viewer)


@pytest.mark.parametrize("pgn", [
    '[White "adult_p"]\r\n[Black   "kid_p"]\r\n[BlackElo "2400"]\r\n\r\n1. e4 *',     # CRLF, extra spaces
    '[White "adult_p"]\n  [Black "kid_p" ]\n[BlackElo  "2400"]\n\n1. e4 *',              # indented, spaced
])
def test_hide_in_pgn_survives_odd_spacing(pgn):
    from src.services.kid_mode import hide_in_pgn

    hidden = hide_in_pgn(pgn, {"black"})
    assert "kid_p" not in hidden and "2400" not in hidden and "adult_p" in hidden


def test_hide_in_pgn_by_name_and_with_escaped_quotes():
    from src.services.kid_mode import hide_in_pgn

    swapped = '[White "kid_p"]\n[Black "adult_p"]\n[WhiteElo "2400"]\n\n1. e4 *'   # headers not following the table
    assert "kid_p" not in hide_in_pgn(swapped, {"black"}, ["kid_p"])
    quoted = '[White "a \\"b\\" c"]\n[Black "x"]\n\n1. e4 *'
    assert hide_in_pgn(quoted, {"white"}).startswith('[White "?"]')
    assert hide_in_pgn(quoted, set()) == quoted
