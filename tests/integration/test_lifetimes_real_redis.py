"""
Lifetimes kept as Redis key expiries (task 40.5, standard G-6) on a real Redis - the in-memory test double ignores
expiries: a WebSocket ticket is taken within WS_TICKET_TTL_S and refused after it; a refresh session's key lives
REFRESH_TOKEN_EXPIRE_DAYS. The ticket lifetime is shortened to one second so the test passes its end for real.
"""

import asyncio
import os

import pytest
from fastapi import WebSocketException

from src.api.auth import issue_ws_ticket
from src.api.deps import get_current_user_ws
from src.core.config import settings
from src.models.user import User
from src.services import auth_sessions

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(not os.getenv("TEST_REDIS_URL"), reason="TEST_REDIS_URL not set (real Redis required)"),
]


class _NoDb:
    """A session factory whose session returns the given player (the ticket check reads the user by id)."""

    def __init__(self, user: User):
        self.user = user

    def __call__(self):
        return self

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False

    def in_transaction(self):
        return False

    async def get(self, model, pk):
        return self.user if pk == self.user.id else None


def _player() -> User:
    return User(id=4242, username="ticket_player", token_version=0, bullet_rating=1200, blitz_rating=1200,
                rapid_rating=1200, classical_rating=1200)


async def test_a_ws_ticket_works_within_its_lifetime_and_not_after(real_redis, monkeypatch):
    monkeypatch.setattr(settings, "WS_TICKET_TTL_S", 1)
    player = _player()
    fresh = (await issue_ws_ticket(player))["ticket"]
    assert (await get_current_user_ws(ticket=fresh, session_factory=_NoDb(player))).id == player.id

    late = (await issue_ws_ticket(player))["ticket"]
    await asyncio.sleep(1.5)  # past WS_TICKET_TTL_S
    with pytest.raises(WebSocketException) as refused:
        await get_current_user_ws(ticket=late, session_factory=_NoDb(player))
    assert refused.value.code == 1008


async def test_a_refresh_session_key_lives_the_configured_days(real_redis):
    token = await auth_sessions.issue(4242, 0, "pytest")
    ttl = await real_redis.ttl(auth_sessions._key(token))
    assert settings.REFRESH_TOKEN_EXPIRE_DAYS * 86400 - 5 <= ttl <= settings.REFRESH_TOKEN_EXPIRE_DAYS * 86400


async def test_a_game_invitation_link_lives_its_minutes_and_not_after(real_redis, monkeypatch):
    """
    Standard G-6 for an invitation by link (invite:{code}, INVITE_TTL_S = 15 minutes): the key carries that expiry, and
    an invitation past its end is gone - shortened to one second so the test passes the end for real.
    """
    from src.services import matchmaker as matchmaker_module
    from src.services.matchmaker import INVITE_TTL_S, matchmaker

    assert INVITE_TTL_S == 900
    invite = await matchmaker.create_private_invite(4243, "inviter")
    ttl = await real_redis.ttl(f"invite:{invite['code']}")
    assert INVITE_TTL_S - 5 <= ttl <= INVITE_TTL_S

    monkeypatch.setattr(matchmaker_module, "INVITE_TTL_S", 1)
    short = await matchmaker.create_private_invite(4244, "inviter2")
    assert await matchmaker.get_private_invite(short["code"]) is not None
    await asyncio.sleep(1.5)  # past the shortened lifetime
    assert await matchmaker.get_private_invite(short["code"]) is None
