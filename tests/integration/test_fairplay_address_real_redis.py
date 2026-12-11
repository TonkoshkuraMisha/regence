"""
The fair-play address memory on a real Redis (task 51.8): fairplay:ip_seen:<address> is a sorted set, member = a player,
score = when that player last opened a game connection from the address. The write (ZADD, prune, EXPIRE) is one MULTI;
the read prunes and reads by score in one non-transactional pipeline, whose replies come back in order only on a real
server. A player counts PLAYER_IP_TTL_S after their own last connection - another player's connection no longer renews
them - and the key itself still expires.
"""

import os

import pytest

from src.api import fair_play
from src.services.game_state import state_manager

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(not os.getenv("TEST_REDIS_URL"), reason="TEST_REDIS_URL not set (real Redis required)"),
]

ADDRESS = "198.51.100.23"
KEY = f"fairplay:ip_seen:{ADDRESS}"
T0 = 2_000_000_000


async def test_each_member_counts_on_its_own_clock_and_old_ones_are_pruned(real_redis):
    window = fair_play.PLAYER_IP_TTL_S
    await fair_play.remember_player_ip(1, ADDRESS, now=T0)
    await fair_play.remember_player_ip(2, ADDRESS, now=T0 + window + 5)       # pruned player 1 on its write
    assert dict(await real_redis.zrange(KEY, 0, -1, withscores=True)) == {"2": float(T0 + window + 5)}
    assert 0 < await real_redis.ttl(KEY) <= window                          # the key itself still expires

    await fair_play.remember_player_ip(3, ADDRESS, now=T0 + window + 10)
    assert await fair_play.players_seen_at(ADDRESS, now=T0 + 2 * window + 5) == {3}   # 2's window is just over
    assert await real_redis.zrange(KEY, 0, -1) == ["3"]                     # pruned on the read too


async def test_a_reconnect_renews_only_that_player(real_redis):
    await fair_play.remember_player_ip(1, ADDRESS, now=T0)
    await fair_play.remember_player_ip(1, ADDRESS, now=T0 + 100)
    assert await real_redis.zscore(KEY, "1") == float(T0 + 100)
    assert await fair_play.players_seen_at(ADDRESS, now=T0 + 100 + fair_play.PLAYER_IP_TTL_S - 1) == {1}


async def test_the_guard_batch_finds_a_live_game_of_a_recent_member_only(real_redis):
    # The guard reads the members, then their games in one batch (state_manager.active_games_of): a member past the
    # window is not even looked up, a recent one in a live game is found.
    import time

    now = time.time()
    await state_manager.initialize_game(game_id=77, white_id=5, black_id=6, base_time_ms=180000, increment_ms=0)
    await fair_play.remember_player_ip(5, ADDRESS, now=now - fair_play.PLAYER_IP_TTL_S - 1)
    assert await state_manager.active_games_of(await fair_play._players_at(ADDRESS, now)) == {}
    await fair_play.remember_player_ip(6, ADDRESS, now=now)
    assert await state_manager.active_games_of(await fair_play._players_at(ADDRESS, now)) == {6: (77, 5)}
