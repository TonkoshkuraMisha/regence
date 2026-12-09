"""
Attachment cards keep the kid-mode rules (task 45.1, finding C-1 of the second cold pass of 08.12.2026). A game or a
tournament card snapshots player names, and a feed post is public, so on the client's real path (HTTP):
- a new card never stores a child's name (null, with <side>_hidden / owner_hidden), whoever attaches it;
- a child's game in progress is unknown to a stranger who tries to attach it (attachment_invalid, as for an unknown game);
- a card stored before this rule (or before the player turned kid mode on) hides the child from every reader the child
  does not let see them (kid_mode.hidden_kids), in the feed and in a direct-message thread;
- a game number beyond the database's integer is attachment_invalid, not a server error.
"""

import pytest

from src.core.security import create_user_token
from src.models.game import Game, GameStatus
from src.models.social import DirectMessage, Follow, Post
from src.models.tournament import Tournament
from src.models.user import User
from src.services.direct_messages import pair_key

FEED = "/api/v1/feed"
MESSAGES = "/api/v1/messages"


def auth(user: User | None) -> dict:
    return {"Authorization": f"Bearer {create_user_token(user)}"} if user else {}


@pytest.fixture
async def family(db_session):
    """A child, an adult who played the child, a stranger and a friend the child follows; a finished and a live game."""
    kid, adult, stranger, friend = users = [
        User(username=name, hashed_password="pw", kid_mode=name == "kid_c")
        for name in ("kid_c", "adult_c", "stranger_c", "friend_c")]
    db_session.add_all(users)
    await db_session.commit()
    db_session.add(Follow(follower_id=kid.id, followee_id=friend.id))
    finished = Game(white_player_id=adult.id, black_player_id=kid.id, status=GameStatus.COMPLETED, result="0-1")
    live = Game(white_player_id=kid.id, black_player_id=adult.id, status=GameStatus.IN_PROGRESS)
    db_session.add_all([finished, live])
    await db_session.commit()
    return kid, adult, stranger, friend, finished, live


def attach(client, author: User, kind: str, ref: str):
    return client.post(FEED, json={"attachment": {"kind": kind, "ref": ref}}, headers=auth(author))


async def test_a_new_game_card_never_stores_a_childs_name(client, family):
    _kid, _adult, stranger, friend, finished, _live = family
    for author in (stranger, friend):
        answer = attach(client, author, "game", str(finished.id))
        assert answer.status_code == 201, answer.text
        card = answer.json()["attachment"]
        assert card["white"] == "adult_c" and card["white_hidden"] is False
        assert card["black"] is None and card["black_hidden"] is True
    by_public_id = attach(client, stranger, "game", finished.public_id).json()["attachment"]
    assert by_public_id["black"] is None and by_public_id["black_hidden"] is True


async def test_a_childs_live_game_cannot_be_attached_by_a_stranger(client, family):
    _kid, adult, stranger, friend, _finished, live = family
    for ref in (str(live.id), live.public_id):
        refused = attach(client, stranger, "game", ref)
        assert refused.status_code == 400 and refused.json()["detail"]["code"] == "attachment_invalid", ref
    # The opponent and a player the child follows may see that game, so they may attach it - still without the name.
    for author in (adult, friend):
        card = attach(client, author, "game", str(live.id)).json()["attachment"]
        assert card["white"] is None and card["white_hidden"] is True and card["black"] == "adult_c"


async def test_a_childs_tournament_card_has_no_owner_name(client, family, db_session):
    kid, _adult, stranger, _friend, _finished, _live = family
    tournament = Tournament(owner_id=kid.id, format="round_robin", size=4, base_time_ms=180000)
    db_session.add(tournament)
    await db_session.commit()
    card = attach(client, stranger, "tournament", str(tournament.id)).json()["attachment"]
    assert card["owner"] is None and card["owner_hidden"] is True


async def test_an_old_card_hides_the_child_from_readers_the_child_does_not_follow(client, family, db_session):
    _kid, adult, stranger, friend, finished, _live = family
    # A card snapshotted before task 45.1: the child's name is stored in it.
    old = {"kind": "game", "ref": str(finished.id), "public_id": finished.public_id, "white": "adult_c",
           "black": "kid_c", "result": "0-1", "status": "COMPLETED"}
    post = Post(author_id=stranger.id, body="look", attachment=old)
    db_session.add(post)
    await db_session.commit()

    def card(viewer: User | None) -> dict:
        return client.get(f"{FEED}/posts/{post.id}", headers=auth(viewer)).json()["post"]["attachment"]

    for viewer in (None, stranger):
        seen = card(viewer)
        assert seen["black"] is None and seen["black_hidden"] is True and seen["white"] == "adult_c", viewer
    # A player the child follows and the child's opponent see the name (the child has no feed: kid mode).
    for viewer in (friend, adult):
        assert card(viewer)["black"] == "kid_c", viewer
    listed = client.get(f"{FEED}/user/stranger_c", headers=auth(stranger)).json()
    assert [p["attachment"]["black"] for p in listed["posts"] if p["id"] == post.id] == [None]


async def test_an_old_card_in_a_message_thread_hides_the_child(client, family, db_session):
    _kid, adult, stranger, _friend, finished, _live = family
    old = {"kind": "game", "ref": str(finished.id), "public_id": finished.public_id, "white": "adult_c",
           "black": "kid_c", "result": "0-1", "status": "COMPLETED"}
    db_session.add(DirectMessage(sender_id=adult.id, recipient_id=stranger.id, pair_key=pair_key(adult.id, stranger.id),
                                 body="our game", attachment=old))
    await db_session.commit()
    to_stranger = client.get(f"{MESSAGES}/with/adult_c", headers=auth(stranger)).json()["messages"]
    assert to_stranger[-1]["attachment"]["black"] is None and to_stranger[-1]["attachment"]["black_hidden"] is True
    # The adult played that game: their own view keeps the opponent's name.
    to_adult = client.get(f"{MESSAGES}/with/stranger_c", headers=auth(adult)).json()["messages"]
    assert to_adult[-1]["attachment"]["black"] == "kid_c"
    # The conversation list carries the last message with its card: the same rule (independent review of #700).
    listed = client.get(MESSAGES, headers=auth(stranger)).json()["conversations"]
    last = next(item["last"] for item in listed if item["username"] == "adult_c")
    assert last["attachment"]["black"] is None and last["attachment"]["black_hidden"] is True


async def test_a_game_number_beyond_the_integer_range_is_invalid_not_a_server_error(client, family):
    _kid, _adult, stranger, _friend, _finished, _live = family
    for kind in ("game", "tournament", "puzzle", "library"):
        refused = attach(client, stranger, kind, "9" * 30)
        assert refused.status_code == 400 and refused.json()["detail"]["code"] == "attachment_invalid", kind
