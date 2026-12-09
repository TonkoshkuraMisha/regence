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


# --- spectators who were watching before the child became hidden to them -----------------------------------------

async def _watch(user: User, game_id: int) -> None:
    """A spectator whose socket stays open (the WS test runner closes its socket, and a disconnect ends spectating)."""
    assert await ws_module.manager.add_spectator(game_id, user.id)
    assert user.id in await ws_module.manager.get_spectator_ids(game_id)


async def test_turning_kid_mode_on_mid_game_removes_strangers_watching(client, db_session):
    from src.core.security import get_password_hash

    player, adult, stranger, friend = users = [User(username=name, hashed_password=get_password_hash("secret-pass-1"))
                                               for name in ("soon_kid", "adult_b", "stranger_t", "friend_g")]
    db_session.add_all(users)
    await db_session.commit()
    db_session.add(Follow(follower_id=player.id, followee_id=friend.id))
    await db_session.commit()
    await state_manager.initialize_game(GID + 2, player.id, adult.id, 180000, 0)
    await _watch(stranger, GID + 2)
    await _watch(friend, GID + 2)

    on = client.post("/api/v1/account/kid-mode", headers=auth(create_user_token(player)),
                     json={"enabled": True, "password": "secret-pass-1"})
    assert on.status_code == 200 and on.json()["kid_mode"] is True
    assert await ws_module.manager.get_spectator_ids(GID + 2) == {friend.id}


async def test_a_child_unfollowing_a_watcher_takes_the_view_away(client, kid_game):
    kid, _adult, _stranger, friend = kid_game
    await _watch(friend, GID)
    assert client.delete(f"/api/v1/social/follow/{friend.username}", headers=auth(create_user_token(kid))).status_code == 200
    assert friend.id not in await ws_module.manager.get_spectator_ids(GID)


async def test_drop_hidden_spectators_leaves_adults_and_idle_children_alone(kid_game, db_session):
    from src.services import kid_watchers

    kid, adult, stranger, _friend = kid_game
    assert await kid_watchers.drop_hidden_spectators(db_session, adult) == set()          # not a child
    await state_manager.redis.delete(f"user:{kid.id}:current_game")
    assert await kid_watchers.drop_hidden_spectators(db_session, kid) == set()            # no live game


# --- the game's own endpoints: link, summary, PGN -----------------------------------------------------------------

async def test_a_childs_game_in_progress_is_unknown_to_strangers_by_link_summary_and_pgn(client, kid_game, db_session):
    from src.models.game import Game, GameStatus

    kid, adult, stranger, friend = kid_game
    game = Game(white_player_id=kid.id, black_player_id=adult.id, status=GameStatus.IN_PROGRESS, pgn="1. e4 e5")
    db_session.add(game)
    await db_session.commit()
    paths = [f"/api/v1/profile/games/ref/{game.id}", f"/api/v1/profile/games/{game.id}/summary",
             f"/api/v1/profile/games/{game.id}/pgn"]

    def codes(headers=None) -> list[int]:
        return [client.get(path, headers=headers or {}).status_code for path in paths]

    assert codes() == [404, 404, 404]                                              # a guest
    assert codes(auth(create_user_token(stranger))) == [404, 404, 404]
    assert codes(auth(create_user_token(friend))) == [200, 200, 200]
    assert codes(auth(create_user_token(adult))) == [200, 200, 200]                # the opponent plays in it
    game.status = GameStatus.COMPLETED                                             # finished games: unchanged here
    await db_session.commit()
    assert codes() == [200, 200, 200]


async def test_kid_mode_turned_on_while_a_stranger_joins_still_keeps_the_stranger_out(kid_game, db_session,
                                                                                      monkeypatch):
    """
    Task 45.20 (A-7 of the second cold pass): spectate_game checked the child rule, released the database and only then
    put the viewer on the spectator list. A player who turned kid mode on in that window had their watchers swept
    before this one was on the list - a stranger kept watching the child's whole game. The rule is checked again after
    joining: either the sweep sees the new spectator or the check sees the kid mode.
    """
    kid, _adult, stranger, _friend = kid_game
    kid.kid_mode = False                      # two adults play; the stranger passes the first check
    await db_session.commit()
    real_add = ws_module.manager.add_spectator

    async def add_while_kid_mode_turns_on(game_id, user_id):
        added = await real_add(game_id, user_id)
        kid.kid_mode = True                   # white turns kid mode on now; the sweep of watchers already ran
        await db_session.commit()
        return added

    monkeypatch.setattr(ws_module.manager, "add_spectator", add_while_kid_mode_turns_on)
    socket = await _run(stranger, [{"action": "spectate_game", "game_id": GID}])
    assert socket.codes() == ["spectate_unavailable"] and not socket.events("spectate_started")
    assert stranger.id not in await ws_module.manager.get_spectator_ids(GID)
