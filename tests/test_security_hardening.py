"""
Security hardening of the external review of 07.12 (task 42.18):
- decode_user_token takes ASCII digits only for the subject ("²" passes isdigit and broke int()) and a real integer
  version (a JSON true is a bool, which is an int);
- an invitation put back after a refused start keeps the time it had left - with a fresh full lifetime every refusal,
  a link could be kept alive forever.
"""

import pytest

from src.core import security
from src.core.security import InvalidTokenError, create_access_token
from src.models.social import Block
from src.services.matchmaker import INVITE_TTL_S, MatchmakingError, matchmaker


@pytest.mark.parametrize("claims", [{"sub": "²", "ver": 0}, {"sub": "١٢", "ver": 0}, {"sub": "7", "ver": True},
                                    {"sub": "7", "ver": 1.0}])
def test_a_token_with_a_strange_subject_or_version_is_refused(claims):
    with pytest.raises(InvalidTokenError):
        security.decode_user_token(create_access_token(claims))


def test_a_token_of_the_current_format_is_read():
    assert security.decode_user_token(create_access_token({"sub": "7", "ver": 3})) == (7, 3)


async def test_an_invitation_put_back_keeps_only_its_remaining_time(db_session, test_user_1, test_user_2,
                                                                     monkeypatch):
    now = [1_000_000.0]
    monkeypatch.setattr(matchmaker, "clock", lambda: now[0])
    invite = await matchmaker.create_private_invite(test_user_1.id, test_user_1.username, 1500)
    db_session.add(Block(blocker_id=test_user_1.id, blocked_id=test_user_2.id))
    await db_session.commit()

    lifetimes: list[int] = []
    real_set = matchmaker.redis.set

    async def recording_set(key, value, *args, **kwargs):
        if key == f"invite:{invite['code']}":
            lifetimes.append(kwargs.get("ex"))
        return await real_set(key, value, *args, **kwargs)

    monkeypatch.setattr(matchmaker.redis, "set", recording_set)
    now[0] += INVITE_TTL_S - 120                          # two minutes left when the blocked player tries the link
    with pytest.raises(MatchmakingError):
        await matchmaker.start_game_from_invite(invite["code"], test_user_2.id, db=db_session)
    assert lifetimes == [120]
    assert await matchmaker.get_private_invite(invite["code"]) is not None   # still there for anyone else

    now[0] += 200                                         # ran out meanwhile: a refused start does not revive it
    lifetimes.clear()
    with pytest.raises(MatchmakingError):
        await matchmaker.start_game_from_invite(invite["code"], test_user_2.id, db=db_session)
    assert lifetimes == []
