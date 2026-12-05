"""
Random public game ids (task 35.14b, owner decision 7.7): every new game gets a random short id that never looks like
a number, the link resolver answers both the old numeric id and the new one, and a message attachment accepts a link with
the new id.
"""

from src.core.public_ids import PUBLIC_ID_LENGTH, PUBLIC_ID_RE, new_public_id
from src.models.game import Game, GameStatus
from src.services import attachments


def test_a_public_id_starts_with_a_letter_and_has_no_look_alikes():
    ids = {new_public_id() for _ in range(500)}
    assert len(ids) == 500
    for value in ids:
        assert len(value) == PUBLIC_ID_LENGTH and value[0].isalpha() and PUBLIC_ID_RE.match(value)
        assert not set(value) & set("01ilo")


async def _game(db_session, test_user_1, test_user_2) -> Game:
    game = Game(white_player_id=test_user_1.id, black_player_id=test_user_2.id, status=GameStatus.COMPLETED,
                result="1-0", pgn='[Result "1-0"]\n\n1. e4 e5 1-0\n')
    db_session.add(game)
    await db_session.commit()
    return game


async def test_every_new_game_gets_one_and_both_links_resolve(client, db_session, test_user_1, test_user_2):
    game = await _game(db_session, test_user_1, test_user_2)
    assert game.public_id and PUBLIC_ID_RE.match(game.public_id)
    expected = {"id": game.id, "public_id": game.public_id}
    assert client.get(f"/api/v1/profile/games/ref/{game.id}").json() == expected
    assert client.get(f"/api/v1/profile/games/ref/{game.public_id}").json() == expected
    missing = client.get("/api/v1/profile/games/ref/kzzzzzzzzz")
    assert missing.status_code == 404 and missing.json()["detail"]["code"] == "game_not_found"
    assert client.get("/api/v1/profile/games/ref/Not-An-Id").status_code == 422


async def test_an_old_game_without_a_public_id_keeps_its_numeric_link(client, db_session, test_user_1, test_user_2):
    game = await _game(db_session, test_user_1, test_user_2)
    game.public_id = None
    await db_session.commit()
    assert client.get(f"/api/v1/profile/games/ref/{game.id}").json() == {"id": game.id, "public_id": None}


async def test_an_attachment_takes_the_public_id(db_session, test_user_1, test_user_2):
    game = await _game(db_session, test_user_1, test_user_2)
    card = await attachments.build_attachment(db_session, "game", game.public_id, author=test_user_1)
    assert card["ref"] == str(game.id) and card["public_id"] == game.public_id and card["white"] == "player1"


def test_a_numeric_link_beyond_the_id_range_is_404_not_500(client):
    """Task 39.18: games.id is a 32-bit integer - a 20-digit link is simply no game."""
    for ref in ("99999999999999999999", str(2**31)):
        refused = client.get(f"/api/v1/profile/games/ref/{ref}")
        assert refused.status_code == 404 and refused.json()["detail"]["code"] == "game_not_found"
