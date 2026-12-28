"""
src.db.redis.delete_hash_if_field_equal (task 39.221): the hash goes only while its field still holds the value read;
a missing field reads as "", a missing key is never "deleted". Real WATCH conflicts are in
tests/integration/test_queue_prune_races.py.
"""
import pytest

from src.db import redis as redis_module
from src.db.redis import delete_hash_if_field_equal


@pytest.fixture
def mock_redis():
    """The in-memory double the autouse override_redis fixture puts in place (conftest is not imported as a module: a
    second copy of it would carry its own limits and state)."""
    return redis_module.redis_client


async def test_the_row_read_is_deleted_and_a_rewritten_one_is_not(mock_redis):
    await mock_redis.hset("row", mapping={"published_at": "1"})
    assert not await delete_hash_if_field_equal(mock_redis, "row", "published_at", "0")
    assert await mock_redis.hgetall("row")
    assert await delete_hash_if_field_equal(mock_redis, "row", "published_at", "1")
    assert not await mock_redis.hgetall("row")


async def test_a_missing_field_reads_empty_and_a_missing_key_is_not_deleted(mock_redis):
    await mock_redis.hset("old_row", mapping={"user_id": "5"})
    assert await delete_hash_if_field_equal(mock_redis, "old_row", "published_at", "")
    assert not await delete_hash_if_field_equal(mock_redis, "old_row", "published_at", "")


async def test_a_conflict_is_read_again(mock_redis):
    await mock_redis.hset("row", mapping={"published_at": "1"})
    mock_redis.conflict_next_watched(1)
    assert await delete_hash_if_field_equal(mock_redis, "row", "published_at", "1")
