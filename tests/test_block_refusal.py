"""
Who blocked decides the refusal (task 46.8, contact_rules.block_refusal / invite_refusal): the player who blocked the
other is told so - contact_you_blocked, whose text says to unblock first - while the blocked player gets the channel's
own closed code, which does not reveal the block (challenge_closed for a challenge, club_join_closed, simul_join_closed).
Kid mode closes a personal invitation with challenge_closed. Real paths: joining a club and a simul, a correspondence
challenge; the pure rule on the session.
"""

from src.models.social import Block, Follow
from src.services import contact_rules

API = "/api/v1"


def _auth(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


async def _block(db, blocker, blocked) -> None:
    db.add(Block(blocker_id=blocker.id, blocked_id=blocked.id))
    await db.commit()


async def test_the_rule_names_the_blocker_and_keeps_the_blocked_one_in_the_dark(db_session, test_user_1, test_user_2):
    me, other = test_user_1, test_user_2
    assert await contact_rules.block_refusal(db_session, me.id, other.id, "closed") is None
    await _block(db_session, other, me)
    assert await contact_rules.block_refusal(db_session, me.id, other.id, "closed") == "closed"
    assert await contact_rules.block_refusal(db_session, other.id, me.id, "closed") == "contact_you_blocked"
    await _block(db_session, me, other)   # both blocked: each is told of their own block
    assert await contact_rules.block_refusal(db_session, me.id, other.id, "closed") == "contact_you_blocked"


async def test_an_invitation_to_a_child_who_does_not_follow_is_closed(db_session, test_user_1, test_user_2):
    adult, child = test_user_1, test_user_2
    child.kid_mode = True
    await db_session.commit()
    assert await contact_rules.invite_refusal(db_session, adult, child) == "challenge_closed"
    db_session.add(Follow(follower_id=child.id, followee_id=adult.id))
    await db_session.commit()
    assert await contact_rules.invite_refusal(db_session, adult, child) is None


async def test_joining_the_club_of_a_coach_one_blocked(client, db_session, token_user_1, token_user_2, test_user_1,
                                                       test_user_2):
    club = client.post(f"{API}/clubs", json={"name": "Kyiv juniors"}, headers=_auth(token_user_1)).json()
    await _block(db_session, test_user_2, test_user_1)
    refused = client.post(f"{API}/clubs/join", json={"code": club["invite_code"]}, headers=_auth(token_user_2))
    assert refused.status_code == 403 and refused.json()["detail"]["code"] == "contact_you_blocked"


async def test_joining_a_simul_either_side_of_a_block(client, db_session, token_user_1, token_user_2, test_user_1,
                                                      test_user_2):
    simul = client.post(f"{API}/simuls", json={"boards": 2, "color": "white"}, headers=_auth(token_user_1)).json()
    await _block(db_session, test_user_1, test_user_2)
    closed = client.post(f"{API}/simuls/{simul['id']}/join", headers=_auth(token_user_2))
    assert closed.status_code == 403 and closed.json()["detail"]["code"] == "simul_join_closed"
    await db_session.execute(Block.__table__.delete())
    await _block(db_session, test_user_2, test_user_1)
    own = client.post(f"{API}/simuls/{simul['id']}/join", headers=_auth(token_user_2))
    assert own.status_code == 403 and own.json()["detail"]["code"] == "contact_you_blocked"


async def test_a_correspondence_challenge_to_a_player_one_blocked(client, db_session, token_user_1, test_user_1,
                                                                  test_user_2):
    await _block(db_session, test_user_1, test_user_2)
    refused = client.post(f"{API}/correspondence/challenges", json={"opponent": "player2", "days": 3},
                          headers=_auth(token_user_1))
    assert refused.status_code == 403 and refused.json()["detail"]["code"] == "contact_you_blocked"


async def test_accepting_an_open_correspondence_challenge_of_a_player_one_blocked(client, db_session, token_user_1,
                                                                                 token_user_2, test_user_1,
                                                                                 test_user_2):
    open_one = client.post(f"{API}/correspondence/challenges", json={"days": 1, "color": "black"},
                           headers=_auth(token_user_1)).json()
    await _block(db_session, test_user_2, test_user_1)
    refused = client.post(f"{API}/correspondence/challenges/{open_one['id']}/accept", headers=_auth(token_user_2))
    assert refused.status_code == 403 and refused.json()["detail"]["code"] == "contact_you_blocked"


async def test_accepting_a_correspondence_challenge_by_name_after_a_block(client, db_session, token_user_1,
                                                                         token_user_2, test_user_1, test_user_2):
    """
    Task 39.164 (its independent review): a challenge by name takes the personal-invitation path at the answer
    (contact_rules.invite_refusal). A block placed after it was sent closes it either way; who blocked picks the code.
    """
    waiting = client.post(f"{API}/correspondence/challenges", json={"opponent": "player2", "days": 3},
                          headers=_auth(token_user_1))
    assert waiting.status_code == 200, waiting.text
    accept = f"{API}/correspondence/challenges/{waiting.json()['id']}/accept"
    await _block(db_session, test_user_2, test_user_1)          # the addressee blocks the author
    own = client.post(accept, headers=_auth(token_user_2))
    assert own.status_code == 403 and own.json()["detail"]["code"] == "contact_you_blocked"
    assert client.delete(f"{API}/messages/block/player1", headers=_auth(token_user_2)).status_code == 200
    await _block(db_session, test_user_1, test_user_2)          # now the author blocks the addressee
    closed = client.post(accept, headers=_auth(token_user_2))
    assert closed.status_code == 403 and closed.json()["detail"]["code"] == "challenge_closed"


async def test_may_invite_alone_still_refuses_a_block_either_way(db_session, test_user_1, test_user_2):
    """may_invite stays whole for callers that need only yes or no (the notifications' last filter)."""
    await _block(db_session, test_user_2, test_user_1)
    assert await contact_rules.may_invite(db_session, test_user_1, test_user_2) is False
    assert await contact_rules.may_invite(db_session, test_user_2, test_user_1) is False
