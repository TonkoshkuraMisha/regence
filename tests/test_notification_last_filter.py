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
