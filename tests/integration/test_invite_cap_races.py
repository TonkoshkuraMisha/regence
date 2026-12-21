"""
The cap on one author's live links (task 39.108) on a real Redis (CLAUDE.md 5.3): many links created at once past
INVITE_MAX_LIVE leave exactly INVITE_MAX_LIVE alive - concurrent creators may see the same surplus, and ZREM lets one of
them withdraw each old link. A fake Redis runs commands one by one, so only this test shows the interleaving.
"""

import asyncio
import os

import pytest

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(not os.getenv("TEST_REDIS_URL"), reason="TEST_REDIS_URL not set (real Redis required)"),
]

EXTRA = 15


async def test_links_created_at_once_past_the_cap_leave_exactly_the_cap_alive(real_redis):
    from src.services.matchmaker import INVITE_MAX_LIVE, matchmaker

    invites = await asyncio.gather(*(matchmaker.create_private_invite(5201, "author")
                                     for _ in range(INVITE_MAX_LIVE + EXTRA)))

    alive = [invite["code"] for invite in invites if await real_redis.exists(f"invite:{invite['code']}")]
    assert len(alive) == INVITE_MAX_LIVE
    assert sorted(await real_redis.zrange("invites_by:5201", 0, -1)) == sorted(alive)
    assert 0 < await real_redis.ttl("invites_by:5201") <= 900
