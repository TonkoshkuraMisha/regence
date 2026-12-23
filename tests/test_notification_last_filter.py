"""
The last filter of notifications (task 46.9): a notification by which one player reaches another (CONTACT_KINDS) is not
recorded when a block stands between them, in either direction, or - for a personal invitation - when kid mode refuses
it (contact_rules.may_invite). A notification of a game already running is never dropped: a player who blocked the
opponent must still hear of the move and of the deadline. A contact kind without its actor is a programmer error.
"""

import pytest
from sqlalchemy import func, select

from src.models.social import Block, Follow, Notification
from src.services import notifications


async def _count(db) -> int:
    return await db.scalar(select(func.count()).select_from(Notification)) or 0


@pytest.mark.parametrize("blocker", ["addressee", "actor"])
@pytest.mark.parametrize("kind", sorted(notifications.CONTACT_KINDS))
async def test_a_block_either_way_drops_a_contact_notification(db_session, test_user_1, test_user_2, blocker, kind):
    me, other = test_user_1, test_user_2
    pair = (me.id, other.id) if blocker == "addressee" else (other.id, me.id)
    db_session.add(Block(blocker_id=pair[0], blocked_id=pair[1]))
    await db_session.commit()
    assert await notifications.record(db_session, me.id, kind, {"from": other.username}, actor_id=other.id) is None
    assert await _count(db_session) == 0


async def test_without_a_block_the_contact_notification_is_recorded(db_session, test_user_1, test_user_2):
    sent = await notifications.record(db_session, test_user_1.id, "rematch", {"from": test_user_2.username},
                                      actor_id=test_user_2.id)
    assert sent is not None and sent["kind"] == "rematch"
    assert await _count(db_session) == 1


@pytest.mark.parametrize("kind", ["correspondence_move", "correspondence_reminder", "correspondence_draw",
                                  "correspondence_over", "correspondence_accepted"])
async def test_a_block_never_drops_the_news_of_a_running_game(db_session, test_user_1, test_user_2, kind):
    db_session.add(Block(blocker_id=test_user_1.id, blocked_id=test_user_2.id))
    await db_session.commit()
    sent = await notifications.record(db_session, test_user_1.id, kind, {"game_id": 1, "opponent": test_user_2.username})
    assert sent is not None and await _count(db_session) == 1


async def test_a_child_hears_an_invitation_only_from_someone_it_follows(db_session, test_user_1, test_user_2):
    child, stranger = test_user_1, test_user_2
    child.kid_mode = True
    await db_session.commit()
    payload = {"from": stranger.username}
    assert await notifications.record(db_session, child.id, "challenge", payload, actor_id=stranger.id) is None
    assert await notifications.record(db_session, child.id, "correspondence_challenge", payload,
                                      actor_id=stranger.id) is None
    db_session.add(Follow(follower_id=child.id, followee_id=stranger.id))
    await db_session.commit()
    assert await notifications.record(db_session, child.id, "challenge", payload, actor_id=stranger.id) is not None


async def test_a_contact_kind_needs_its_actor_and_no_other_kind_takes_one(db_session, test_user_1, test_user_2):
    with pytest.raises(AssertionError):
        await notifications.record(db_session, test_user_1.id, "challenge", {"from": "x"})
    with pytest.raises(AssertionError):
        await notifications.record(db_session, test_user_1.id, "workout_reminder", {"streak": 1},
                                   actor_id=test_user_2.id)


async def test_a_dropped_notification_is_not_delivered(monkeypatch, db_session, test_user_1, test_user_2):
    sent: list[object] = []

    async def capture(message, user_id):
        sent.append((user_id, message))

    from src.services.connection_manager import manager
    monkeypatch.setattr(manager, "send_personal_message", capture)
    db_session.add(Block(blocker_id=test_user_1.id, blocked_id=test_user_2.id))
    await db_session.commit()
    assert await notifications.push(db_session, test_user_1.id, "challenge", {"from": test_user_2.username},
                                    actor_id=test_user_2.id) is None
    await notifications.deliver(test_user_1.id, None)
    assert sent == []


async def test_a_comment_from_a_player_who_blocked_the_author_is_kept_but_not_announced(client, token_user_2,
                                                                                    test_user_1, test_user_2,
                                                                                    db_session):
    """The real path (POST /feed/posts/{id}/comments): the comment stands, the author's bell stays quiet."""
    from src.models.social import Post
    db_session.add(Post(author_id=test_user_1.id, body="Study"))
    db_session.add(Block(blocker_id=test_user_2.id, blocked_id=test_user_1.id))
    await db_session.commit()
    post_id = await db_session.scalar(select(Post.id))
    answer = client.post(f"/api/v1/feed/posts/{post_id}/comments", json={"body": "Nice"},
                         headers={"Authorization": f"Bearer {token_user_2}"})
    assert answer.status_code == 201
    assert await _count(db_session) == 0


async def test_a_simul_start_skips_the_notice_to_an_entrant_who_blocked_the_host(client, token_user_1, token_user_2,
                                                                                 test_user_1, test_user_2,
                                                                                 db_session):
    """
    The real path (POST /simuls/{id}/start): the entrant who blocked the host gets no notice - and, since task 39.147
    (cold audit 23.12.2026), no board either: a block in either direction closes everything between two players, and
    keeps them apart in a player's own event (owner clarification of 15.12.2026, task 47.3c; join already refused it).
    """
    from src.core.security import create_user_token
    from src.models.user import User
    third = User(username="player3", hashed_password="x")
    db_session.add(third)
    await db_session.commit()
    headers = {"Authorization": f"Bearer {token_user_1}"}
    simul = client.post("/api/v1/simuls", json={"boards": 2, "color": "white"}, headers=headers).json()
    for token in (token_user_2, create_user_token(third)):
        assert client.post(f"/api/v1/simuls/{simul['id']}/join",
                           headers={"Authorization": f"Bearer {token}"}).json()["joined"]
    db_session.add(Block(blocker_id=test_user_2.id, blocked_id=test_user_1.id))
    await db_session.commit()
    started = client.post(f"/api/v1/simuls/{simul['id']}/start", headers=headers).json()
    assert started["status"] == "running" and [board["opponent"] for board in started["boards"]] == ["player3"]
    addressees = (await db_session.execute(select(Notification.user_id).where(Notification.kind == "simul_started")))
    assert addressees.scalars().all() == [third.id]
