"""
Accepting a direct challenge rechecks who may challenge whom (task 51.5, src/services/direct_challenge.py,
src/services/matchmaker.py): the rule (contact_rules.may_invite - no block, a child only with players the child follows)
was checked only when the challenge was sent, so a child who unfollowed the challenger afterwards could still accept the
code. Now the addressee is recorded in the stored invitation, and an accept by an addressee checks the rule again. An open
link accepted by someone it was not sent to keeps its old rule (a block only) - that case waits for an owner decision.
"""

import pytest

from src.models.user import User
from src.services.game_state import state_manager
from src.services.matchmaker import INVITE_TTL_S, MatchmakingError, matchmaker

API = "/api/v1/social"


def auth(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


async def _invite(user: User) -> str:
    return (await matchmaker.create_private_invite(user.id, user.username, 1200, 300_000, 2_000, "random", True))["code"]


async def _child(db_session, user: User) -> None:
    user.kid_mode = True
    await db_session.commit()


async def test_a_child_who_unfollowed_the_challenger_cannot_accept_the_challenge(
        client, token_user_1, token_user_2, test_user_1, test_user_2, db_session):
    await _child(db_session, test_user_2)
    client.post(f"{API}/follow/player1", headers=auth(token_user_2))      # the child follows player1...
    code = await _invite(test_user_1)
    assert client.post(f"{API}/challenge/player2", json={"code": code}, headers=auth(token_user_1)).status_code == 200
    client.delete(f"{API}/follow/player1", headers=auth(token_user_2))    # ...and unfollows after the challenge came

    with pytest.raises(MatchmakingError) as err:
        await matchmaker.start_game_from_invite(code, test_user_2.id, db=db_session)
    assert err.value.code == "challenge_closed"                            # the same answer as a block
    assert await state_manager.get_active_game_id(test_user_2.id) is None
    assert await matchmaker.get_private_invite(code) is not None           # the challenge stays for its author to withdraw


async def test_a_child_who_still_follows_the_challenger_accepts_the_challenge(
        client, token_user_1, token_user_2, test_user_1, test_user_2, db_session):
    await _child(db_session, test_user_2)
    client.post(f"{API}/follow/player1", headers=auth(token_user_2))
    code = await _invite(test_user_1)
    assert client.post(f"{API}/challenge/player2", json={"code": code}, headers=auth(token_user_1)).status_code == 200

    started = await matchmaker.start_game_from_invite(code, test_user_2.id, db=db_session)
    assert {started["white_id"], started["black_id"]} == {test_user_1.id, test_user_2.id}


async def test_a_challenge_refused_after_an_unfollow_opens_again_after_a_refollow(
        client, token_user_1, token_user_2, test_user_1, test_user_2, db_session):
    await _child(db_session, test_user_2)
    client.post(f"{API}/follow/player1", headers=auth(token_user_2))
    code = await _invite(test_user_1)
    client.post(f"{API}/challenge/player2", json={"code": code}, headers=auth(token_user_1))
    client.delete(f"{API}/follow/player1", headers=auth(token_user_2))
    with pytest.raises(MatchmakingError):
        await matchmaker.start_game_from_invite(code, test_user_2.id, db=db_session)

    client.post(f"{API}/follow/player1", headers=auth(token_user_2))
    started = await matchmaker.start_game_from_invite(code, test_user_2.id, db=db_session)
    assert started["game_id"]


async def test_an_open_link_keeps_its_rule(test_user_1, test_user_2, db_session):
    """Not sent to anyone: a child who does not follow the author still accepts it, as before (pending owner decision)."""
    await _child(db_session, test_user_2)
    code = await _invite(test_user_1)
    started = await matchmaker.start_game_from_invite(code, test_user_2.id, db=db_session)
    assert {started["white_id"], started["black_id"]} == {test_user_1.id, test_user_2.id}


async def test_recording_the_addressee_keeps_the_links_remaining_time(test_user_1, test_user_2, monkeypatch):
    now = [1_000_000.0]
    monkeypatch.setattr(matchmaker, "clock", lambda: now[0])
    code = await _invite(test_user_1)
    lifetimes: list[int] = []
    real_set = matchmaker.redis.set

    async def recording_set(key, value, *args, **kwargs):
        if key == f"invite:{code}":
            lifetimes.append(kwargs.get("ex"))
        return await real_set(key, value, *args, **kwargs)

    monkeypatch.setattr(matchmaker.redis, "set", recording_set)
    now[0] += INVITE_TTL_S - 300                         # five minutes left when the challenge is sent

    addressed = await matchmaker.address_invite(code, test_user_1.id, test_user_2.id)
    assert addressed is not None and addressed["target_ids"] == [test_user_2.id]
    assert lifetimes == [300]
    stored = await matchmaker.get_private_invite(code)
    assert stored["target_ids"] == [test_user_2.id] and stored["expires_at"] == 1_000_000.0 + INVITE_TTL_S


async def test_only_the_author_addresses_a_live_link(test_user_1, test_user_2, monkeypatch):
    code = await _invite(test_user_1)
    assert await matchmaker.address_invite(code, test_user_2.id, test_user_1.id) is None    # someone else's code
    assert "target_ids" not in await matchmaker.get_private_invite(code)
    assert await matchmaker.address_invite("NOPE", test_user_1.id, test_user_2.id) is None  # no such code

    now = [1_000_000.0]
    monkeypatch.setattr(matchmaker, "clock", lambda: now[0])
    late = await _invite(test_user_1)
    now[0] += INVITE_TTL_S                                                                   # its time is up
    assert await matchmaker.address_invite(late, test_user_1.id, test_user_2.id) is None


async def test_an_address_racing_another_write_is_retried(test_user_1, test_user_2):
    code = await _invite(test_user_1)
    matchmaker.redis.conflict_next_watched(1)            # another writer touched the link between the read and the write
    addressed = await matchmaker.address_invite(code, test_user_1.id, test_user_2.id)
    assert addressed is not None and (await matchmaker.get_private_invite(code))["target_ids"] == [test_user_2.id]
