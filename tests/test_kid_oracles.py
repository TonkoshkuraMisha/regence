"""
A child's account does not exist for a stranger (task 44.5, step 3; owner decision of 08.12.2026). On the client's real
path: follow, relation, challenge, the messages routes and the player's feed answer user_not_found for a child the viewer
may not see (the same answer as an unknown name), while undoing one's own follow or block still works; an old follow of
a child no longer shows the child in "following"; a correspondence game of a child is unknown while it runs and
anonymous when finished; a simul names a hidden child nowhere; a conversation with a child leaves a stranger's message
list and unread count (task 39.163).
"""

import chess
import pytest

from src.api.simuls import SIMUL_NAME_KEYS
from src.core.security import create_user_token
from src.models.correspondence import CorrespondenceGame
from src.models.social import Follow
from src.models.user import User
from src.services import kid_mode


def auth(user: User | None) -> dict:
    return {"Authorization": f"Bearer {create_user_token(user)}"} if user else {}


@pytest.fixture
async def people(db_session):
    kid, adult, stranger, friend = users = [User(username=name, hashed_password="pw", kid_mode=name == "kid_o")
                                            for name in ("kid_o", "adult_o", "stranger_o", "friend_o")]
    db_session.add_all(users)
    await db_session.commit()
    db_session.add(Follow(follower_id=kid.id, followee_id=friend.id))
    await db_session.commit()
    return kid, adult, stranger, friend


@pytest.mark.parametrize(("method", "path"), [
    ("post", "/api/v1/social/follow/kid_o"),
    ("get", "/api/v1/social/relation/kid_o"),
    ("post", "/api/v1/social/challenge/kid_o"),
    ("get", "/api/v1/messages/with/kid_o"),
    ("post", "/api/v1/messages/block/kid_o"),
])
async def test_a_hidden_child_is_unknown_to_social_and_messages(client, people, method, path):
    _kid, _adult, stranger, friend = people
    body = {"code": "abcd1234"} if "challenge" in path else None
    answer = getattr(client, method)(path, headers=auth(stranger), **({"json": body} if body else {}))
    assert answer.status_code == 404 and answer.json()["detail"]["code"] == "user_not_found", path
    if "block" not in path and "challenge" not in path:
        assert getattr(client, method)(path, headers=auth(friend)).status_code == 200, path


async def test_a_hidden_childs_feed_is_unknown_to_guests_and_strangers(client, people):
    _kid, _adult, stranger, friend = people
    for viewer in (None, stranger):
        assert client.get("/api/v1/feed/user/kid_o", headers=auth(viewer)).status_code == 404
    assert client.get("/api/v1/feed/user/kid_o", headers=auth(friend)).status_code == 200


async def test_an_old_follow_of_a_child_is_inert_but_can_be_undone(client, db_session, people):
    kid, _adult, stranger, friend = people
    db_session.add(Follow(follower_id=stranger.id, followee_id=kid.id))     # made before the kid mode
    await db_session.commit()
    assert client.get("/api/v1/social/following", headers=auth(stranger)).json()["players"] == []
    undone = client.delete("/api/v1/social/follow/kid_o", headers=auth(stranger))
    assert undone.status_code == 200 and undone.json() == {"following": False}
    client.post("/api/v1/social/follow/kid_o", headers=auth(friend))
    assert [p["username"] for p in client.get("/api/v1/social/following", headers=auth(friend)).json()["players"]] \
        == ["kid_o"]


async def test_a_childs_correspondence_game_is_unknown_while_running_and_anonymous_after(client, db_session, people):
    kid, adult, stranger, friend = people
    game = CorrespondenceGame(white_id=kid.id, black_id=adult.id, days_per_move=3, fen=chess.STARTING_FEN)
    db_session.add(game)
    await db_session.commit()
    path = f"/api/v1/correspondence/games/{game.id}"
    assert client.get(path, headers=auth(stranger)).status_code == 404
    assert client.get(path, headers=auth(friend)).json()["white"]["username"] == "kid_o"
    assert client.get(path, headers=auth(adult)).json()["white"]["username"] == "kid_o"      # the opponent plays it
    game.status, game.result = "finished", "0-1"
    await db_session.commit()
    seen = client.get(path, headers=auth(stranger)).json()
    assert seen["white"] == {"id": None, "username": None, "hidden": True}
    assert seen["black"]["username"] == "adult_o"


async def test_a_simul_names_a_hidden_child_nowhere(db_session, people):
    _kid, _adult, stranger, friend = people
    page = {"host": "adult_o", "entrants": ["kid_o", "friend_o"],
            "boards": [{"game_id": 1, "opponent": "kid_o"}, {"game_id": 2, "opponent": "friend_o"}]}
    seen = await kid_mode.mask_hidden_players(db_session, stranger.id, page, name_keys=SIMUL_NAME_KEYS)
    assert seen == {"host": "adult_o", "entrants": [None, "friend_o"],
                    "boards": [{"game_id": 1, "opponent": None, "opponent_hidden": True},
                               {"game_id": 2, "opponent": "friend_o"}]}
    shown = await kid_mode.mask_hidden_players(db_session, friend.id, {"entrants": ["kid_o"]}, name_keys=SIMUL_NAME_KEYS)
    assert shown == {"entrants": ["kid_o"]}


async def test_undoing_what_was_never_done_does_not_confirm_a_child(client, people):
    _kid, _adult, stranger, _friend = people
    for method, path in (("delete", "/api/v1/social/follow/kid_o"), ("delete", "/api/v1/messages/block/kid_o")):
        for name in ("kid_o", "no_such_player"):
            answer = getattr(client, method)(path.replace("kid_o", name), headers=auth(stranger))
            assert answer.status_code == 404 and answer.json()["detail"]["code"] == "user_not_found", (path, name)


async def test_a_correspondence_challenge_to_a_hidden_child_is_player_not_found(client, people):
    _kid, _adult, stranger, friend = people
    for name in ("kid_o", "no_such_player"):
        refused = client.post("/api/v1/correspondence/challenges", headers=auth(stranger),
                              json={"opponent": name, "days": 3, "color": "random"})
        assert refused.json()["detail"]["code"] == "player_not_found", name
    allowed = client.post("/api/v1/correspondence/challenges", headers=auth(friend),
                          json={"opponent": "kid_o", "days": 3, "color": "random"})
    assert allowed.status_code == 200, allowed.text


async def test_the_overview_keeps_the_viewers_own_games_named(client, db_session, people):
    kid, adult, _stranger, _friend = people
    db_session.add(CorrespondenceGame(white_id=kid.id, black_id=adult.id, days_per_move=3, fen=chess.STARTING_FEN))
    await db_session.commit()
    active = client.get("/api/v1/correspondence", headers=auth(adult)).json()["active"]
    assert "kid_o" in str(active)        # the adult plays this game: the opponent is named


async def test_joining_a_childs_simul_or_team_does_not_name_the_child(client, db_session, people):
    # Task 44.12: the write answers (join, leave) carry the same view as the masked reads - joining named the child.
    kid, _adult, stranger, friend = people
    simul = client.post("/api/v1/simuls", json={"boards": 2, "color": "white"}, headers=auth(kid))
    assert simul.status_code == 200, simul.text
    simul_id = simul.json()["id"]
    joined = client.post(f"/api/v1/simuls/{simul_id}/join", headers=auth(stranger)).json()
    assert joined["host"] is None and joined["host_hidden"] is True
    assert "kid_o" not in str(client.delete(f"/api/v1/simuls/{simul_id}/join", headers=auth(stranger)).json())
    assert client.post(f"/api/v1/simuls/{simul_id}/join", headers=auth(friend)).json()["host"] == "kid_o"

    # A child does not create a team (task 39.162): this one was created before kid mode was turned on.
    kid.kid_mode = False
    await db_session.commit()
    team = client.post("/api/v1/teams", json={"name": "Kid Knights"}, headers=auth(kid))
    assert team.status_code == 201, team.text
    kid.kid_mode = True
    await db_session.commit()
    roster = client.post(f"/api/v1/teams/{team.json()['id']}/join", headers=auth(stranger)).json()
    assert "kid_o" not in str(roster) and any(m.get("hidden") for m in roster["members"])


async def test_starting_a_simul_a_child_joined_shows_the_host_the_board_anonymous(client, people):
    # The host's start answer lists the boards; GET /simuls/{id} already hid a child the host may not see.
    kid, adult, _stranger, friend = people
    simul_id = client.post("/api/v1/simuls", json={"boards": 2, "color": "white"}, headers=auth(adult)).json()["id"]
    for player in (kid, friend):
        assert client.post(f"/api/v1/simuls/{simul_id}/join", headers=auth(player)).status_code == 200
    started = client.post(f"/api/v1/simuls/{simul_id}/start", headers=auth(adult))
    assert started.status_code == 200, started.text
    boards = {board["opponent"]: board for board in started.json()["boards"]}
    assert set(boards) == {None, "friend_o"} and boards[None]["opponent_hidden"] is True   # two boards, one anonymous
    assert "kid_o" not in str(started.json())
    assert "kid_o" not in str(client.post(f"/api/v1/simuls/{simul_id}/finish", headers=auth(adult)).json())


async def test_a_conversation_with_a_child_leaves_a_strangers_list_and_unread_count(client, db_session, people):
    """
    Task 39.163 (cold audit 24.12): players wrote to each other before one of them turned kid mode on. The child's
    account does not exist for a stranger (the conversation page and the profile answer 404), so GET /messages neither
    lists the conversation - no name, avatar or marks - nor counts its unread messages, and the badge cannot stick. A
    player the child follows keeps it; nothing is deleted - once the child follows the stranger, it is back.
    """
    kid, adult, stranger, friend = people
    kid.kid_mode = False
    await db_session.commit()
    for other in (stranger, friend):
        assert client.post("/api/v1/messages/with/kid_o", json={"body": "hi"}, headers=auth(other)).status_code == 200
        reply = client.post(f"/api/v1/messages/with/{other.username}", json={"body": "hello"}, headers=auth(kid))
        assert reply.status_code == 200, reply.text
    # The stranger's conversation with an adult stays as it was beside the hidden one.
    assert client.post("/api/v1/messages/with/stranger_o", json={"body": "gg"}, headers=auth(adult)).status_code == 200
    kid.kid_mode = True
    await db_session.commit()

    inbox = client.get("/api/v1/messages", headers=auth(stranger))
    assert inbox.status_code == 200 and inbox.json()["unread"] == 1
    assert [c["username"] for c in inbox.json()["conversations"]] == ["adult_o"] and "kid_o" not in inbox.text
    assert client.get("/api/v1/messages/unread", headers=auth(stranger)).json() == {"unread": 1}
    kept = client.get("/api/v1/messages", headers=auth(friend)).json()
    assert [c["username"] for c in kept["conversations"]] == ["kid_o"] and kept["unread"] == 1

    db_session.add(Follow(follower_id=kid.id, followee_id=stranger.id))
    await db_session.commit()
    back = client.get("/api/v1/messages", headers=auth(stranger)).json()
    assert [c["username"] for c in back["conversations"]] == ["adult_o", "kid_o"] and back["unread"] == 2
