"""
Games against bots for spectators (owner's report of 11.12.2026: they could not be seen anywhere). The pure row rule
and the real path: a signed-in player's bot move (POST /bots/move) puts the game on GET /watch/bot-games, the save
(POST /bots/save-game) takes it off, a game without a bot move for LIVE_TTL_S drops off (injected clock). Viewing
rules: a guest's game is not listed, a child's game only for the players the child follows, nothing across a block. A
Redis failure never costs the player their bot's move.
"""

import chess
from redis.exceptions import ConnectionError as RedisConnectionError

from src.core.security import create_user_token
from src.models.social import Block, Follow
from src.models.user import User
from src.services import live_bot_games as live_module
from src.services.live_bot_games import LIVE_TTL_S, live_bot_games, row_for
from tests import bot_script

AFTER_E4 = "rnbqkbnr/pppppppp/8/8/4P3/8/PPPP1PPP/RNBQKBNR b KQkq e3 0 1"
AFTER_E5 = "rnbqkbnr/pppp1ppp/8/4p3/4P3/8/PPPP1PPP/RNBQKBNR w KQkq - 0 2"


def _auth(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def _bot_replies_e5(client, token: str | None = None):
    bot_script.SCRIPT[chess.Board(AFTER_E4).fen()] = "e7e5"
    return client.post("/api/v1/bots/move", json={"bot_id": "morphy", "fen": AFTER_E4},
                       headers=_auth(token) if token else {})


def test_the_row_gives_the_player_the_colour_the_bot_did_not_move():
    row = row_for(7, "morphy", AFTER_E4, "e7e5", AFTER_E5, now=100.0)
    assert row == {"user_id": 7, "bot_id": "morphy", "player_color": "white", "fen": AFTER_E5, "last_move": "e7e5",
                   "move_number": 2, "updated_at": 100.0}


def test_a_bot_move_puts_the_game_on_the_list_and_the_save_takes_it_off(client, test_user_1, token_user_1):
    assert _bot_replies_e5(client, token_user_1).status_code == 200

    listed = client.get("/api/v1/watch/bot-games").json()
    assert listed == [{"username": test_user_1.username, "bot_id": "morphy", "player_color": "white", "fen": AFTER_E5,
                       "last_move": "e7e5", "move_number": 2}]

    # Any save ends the game on screen - even one the server refuses.
    client.post("/api/v1/bots/save-game", headers=_auth(token_user_1),
                json={"bot_id": "no_such_bot", "moves": [], "result": "0-1", "player_color": "white"})
    assert client.get("/api/v1/watch/bot-games").json() == []


def test_a_guest_game_is_not_listed(client):
    assert _bot_replies_e5(client).status_code == 200
    assert client.get("/api/v1/watch/bot-games").json() == []


def test_a_game_with_no_bot_move_for_the_ttl_drops_off(client, token_user_1, monkeypatch):
    now = [1_000_000.0]
    monkeypatch.setattr(live_bot_games, "clock", lambda: now[0])
    _bot_replies_e5(client, token_user_1)
    now[0] += LIVE_TTL_S - 1
    assert len(client.get("/api/v1/watch/bot-games").json()) == 1
    now[0] += 2
    assert client.get("/api/v1/watch/bot-games").json() == []


async def test_a_childs_game_only_for_those_the_child_follows(client, db_session, test_user_2, token_user_2):
    child = User(username="livekid", hashed_password="x", kid_mode=True, blitz_rating=1000)
    stranger = User(username="livestranger", hashed_password="x", blitz_rating=1000)
    db_session.add_all([child, stranger])
    await db_session.commit()
    db_session.add(Follow(follower_id=child.id, followee_id=test_user_2.id))
    await db_session.commit()
    _bot_replies_e5(client, create_user_token(child))

    assert client.get("/api/v1/watch/bot-games").json() == []  # a guest
    assert client.get("/api/v1/watch/bot-games",
                      headers=_auth(create_user_token(stranger))).json() == []
    assert [g["username"] for g in client.get("/api/v1/watch/bot-games", headers=_auth(token_user_2)).json()] == ["livekid"]


async def test_nothing_across_a_block(client, db_session, test_user_1, test_user_2, token_user_1, token_user_2):
    db_session.add(Block(blocker_id=test_user_2.id, blocked_id=test_user_1.id))
    await db_session.commit()
    _bot_replies_e5(client, token_user_1)
    assert client.get("/api/v1/watch/bot-games", headers=_auth(token_user_2)).json() == []
    assert len(client.get("/api/v1/watch/bot-games").json()) == 1


async def test_a_ladder_or_tournament_game_is_never_listed(client, test_user_1, token_user_1):
    """Fair play (review of #849): a rated game against a bot is not followed live by someone who could advise."""
    from src.services import ladder

    for scope in ladder.SCOPES:
        await ladder.open_session(test_user_1.id, "morphy", "white", scope=scope)
        assert _bot_replies_e5(client, token_user_1).status_code == 200
        assert client.get("/api/v1/watch/bot-games").json() == []
        await ladder.clear_session(test_user_1.id, scope)


def test_redis_down_does_not_cost_the_move(client, token_user_1, monkeypatch):
    class Down:
        def pipeline(self, transaction=True):
            raise RedisConnectionError("down")

    monkeypatch.setattr(live_module.LiveBotGames, "redis", property(lambda self: Down()))
    response = _bot_replies_e5(client, token_user_1)
    assert response.status_code == 200 and response.json()["uci"] == "e7e5"
