"""
Task 51.5 on a real Redis (CLAUDE.md 5.3): recording a direct challenge's addressee (matchmaker.address_invite) while the
addressee accepts the link. The write runs under WATCH, so whatever the interleaving a link the accept consumed is never
written back, and an accept that comes after the write sees the addressee (and the start rechecks may_invite).
"""

import asyncio
import json
import os

import pytest

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(not os.getenv("TEST_REDIS_URL"), reason="TEST_REDIS_URL not set (real Redis required)"),
]

ROUNDS = 20


async def test_addressing_racing_an_accept_never_revives_the_link(real_redis):
    from src.services.matchmaker import matchmaker

    for _ in range(ROUNDS):
        invite = await matchmaker.create_private_invite(5201, "author")
        _, accepted = await asyncio.gather(
            matchmaker.address_invite(invite["code"], 5201, 5202),
            matchmaker.accept_private_invite(invite["code"], 5202),
        )
        assert accepted is not None                                  # the accept always consumes the link...
        assert await matchmaker.get_private_invite(invite["code"]) is None   # ...and no write brings it back
        # The accept read either the link before the write or after it, and judges by what it read.
        assert accepted["addressed"] == ("target_ids" in json.loads(accepted["_raw"]))


async def test_two_addressees_written_at_once_are_both_kept(real_redis):
    from src.services.matchmaker import INVITE_TTL_S, matchmaker

    for _ in range(ROUNDS):
        invite = await matchmaker.create_private_invite(5203, "author")
        await asyncio.gather(
            matchmaker.address_invite(invite["code"], 5203, 5204),
            matchmaker.address_invite(invite["code"], 5203, 5205),
        )
        stored = await matchmaker.get_private_invite(invite["code"])
        assert stored["target_ids"] == [5204, 5205]
        assert 0 < await real_redis.ttl(f"invite:{invite['code']}") <= INVITE_TTL_S
