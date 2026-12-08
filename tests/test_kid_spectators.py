"""
A child's live game and strangers (task 44.4; owner decision 9.1 of 02.12.2026: a stranger learns nothing about a child).
Both channels that open someone else's live game are checked on the client's real path:
- spectate_game over the WebSocket: a stranger, or a guest-like viewer the child does not follow, gets the same
  spectate_unavailable as for a finished game (so the refusal itself does not say "a child plays here") and is not added
  to the spectators; a player the child follows watches as before;
- GET /profile/games/live: a game with such a child is left out for a guest and for a stranger, shown to a player the
  child follows; the games of adults are unchanged.
"""

import pytest

from src.api import websockets as ws_module
from src.core.security import create_user_token
from src.models.social import Follow
from src.models.user import User
from src.services import kid_mode
from src.services.game_state import state_manager
from tests.test_ws_actions import _run

GID = 7101
LIVE = "/api/v1/profile/games/live"


def auth(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture
async def kid_game(db_session):
    """A child (white) playing an adult (black), and two outsiders: a stranger and a player the child follows."""
    kid, adult, stranger, friend = users = [
        User(username=name, hashed_password="pw", kid_mode=name == "kid_k") for name in ("kid_k", "adult_a", "stranger_s",
                                                                                          "friend_f")]
    db_session.add_all(users)
    await db_session.commit()
    db_session.add(Follow(follower_id=kid.id, followee_id=friend.id))
    await db_session.commit()
    await state_manager.initialize_game(GID, kid.id, adult.id, 180000, 0)
    return kid, adult, stranger, friend


async def test_a_stranger_cannot_spectate_a_childs_game(kid_game):
    _kid, _adult, stranger, _friend = kid_game
    socket = await _run(stranger, [{"action": "spectate_game", "game_id": GID}])
    assert socket.codes() == ["spectate_unavailable"]
    assert not socket.events("spectate_started")
    assert stranger.id not in await ws_module.manager.get_spectator_ids(GID)


async def test_a_player_the_child_follows_may_spectate(kid_game):
    kid, _adult, _stranger, friend = kid_game
    socket = await _run(friend, [{"action": "spectate_game", "game_id": GID}])
    started = socket.events("spectate_started")
    assert started and started[0]["white_username"] == kid.username


async def test_the_live_list_leaves_a_childs_game_out_for_guests_and_strangers(client, kid_game, db_session):
    kid, adult, stranger, friend = kid_game
    grown_up = User(username="grown_g", hashed_password="pw")
    db_session.add(grown_up)
    await db_session.commit()
    await state_manager.initialize_game(GID + 1, adult.id, grown_up.id, 180000, 0)

    def listed(headers=None) -> list[int]:
        return sorted(game["game_id"] for game in client.get(LIVE, headers=headers or {}).json())

    assert listed() == [GID + 1]                                                         # a guest
    assert listed(auth(create_user_token(stranger))) == [GID + 1]
    assert listed(auth(create_user_token(friend))) == [GID, GID + 1]
    assert listed(auth(create_user_token(kid))) == [GID, GID + 1]   # the child sees their own game


async def test_hidden_kids_rule(kid_game, db_session):
    kid, adult, stranger, friend = kid_game
    ids = [kid.id, adult.id]
    assert await kid_mode.hidden_kids(db_session, None, ids) == {kid.id}
    assert await kid_mode.hidden_kids(db_session, stranger.id, ids) == {kid.id}
    assert await kid_mode.hidden_kids(db_session, friend.id, ids) == set()
    assert await kid_mode.hidden_kids(db_session, kid.id, ids) == set()
    assert await kid_mode.hidden_kids(db_session, stranger.id, []) == set()
