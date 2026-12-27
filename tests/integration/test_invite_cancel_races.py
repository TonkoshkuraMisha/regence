"""
Withdrawing an invitation while the opponent accepts it, on a real Redis (CLAUDE.md 5.3): both take the same key with
one DELETE, so exactly one of them wins - either the link is withdrawn and the accept finds nothing, or the game is
accepted and the withdrawal answers False. Never both, never neither. And a withdrawal racing the put-back of a
refused start: the link stays withdrawn however the two interleave.
"""

import asyncio
import os

import pytest

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(not os.getenv("TEST_REDIS_URL"), reason="TEST_REDIS_URL not set (real Redis required)"),
]

ROUNDS = 20


async def test_withdraw_and_accept_have_exactly_one_winner(real_redis):
    from src.services.matchmaker import matchmaker

    for _ in range(ROUNDS):
        invite = await matchmaker.create_private_invite(5101, "author")
        cancelled, accepted = await asyncio.gather(
            matchmaker.cancel_private_invite(invite["code"], 5101),
            matchmaker.accept_private_invite(invite["code"], 5102),
        )
        assert cancelled != (accepted is not None)
        assert await matchmaker.get_private_invite(invite["code"]) is None


async def test_withdraw_racing_a_put_back_leaves_no_link(real_redis):
    from src.services.matchmaker import INVITE_TTL_S, matchmaker

    for _ in range(ROUNDS):
        invite = await matchmaker.create_private_invite(5103, "author")
        held = await matchmaker.accept_private_invite(invite["code"], 5104)
        assert held is not None
        await asyncio.gather(
            matchmaker.cancel_private_invite(invite["code"], 5103),
            matchmaker._put_back_invite(invite["code"], held["_raw"]),
        )
        assert await matchmaker.get_private_invite(invite["code"]) is None
        # The withdrawal mark lives no longer than the link could have (standard G-6: every key expires).
        assert 0 < await real_redis.ttl(f"invite_withdrawn:{invite['code']}") <= INVITE_TTL_S


async def test_someone_elses_withdrawal_racing_a_put_back_leaves_the_link(real_redis):
    """Task 39.210: a stranger who knows the code withdraws while a refused start puts the link back - however the two
    interleave, the author's link stays."""
    from src.services.matchmaker import matchmaker

    for _ in range(ROUNDS):
        invite = await matchmaker.create_private_invite(5105, "author")
        held = await matchmaker.accept_private_invite(invite["code"], 5106)
        assert held is not None
        cancelled, _ = await asyncio.gather(
            matchmaker.cancel_private_invite(invite["code"], 5106),
            matchmaker._put_back_invite(invite["code"], held["_raw"]),
        )
        assert cancelled is False
        assert await matchmaker.get_private_invite(invite["code"]) is not None
