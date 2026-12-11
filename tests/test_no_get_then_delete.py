"""
Guard of a bug class (task 51.6): releasing a Redis key by "GET, compare, then DELETE" is not atomic - a value written
between the two calls (a new game link, a lock taken over after ours expired, a new spectating reference) is deleted
with the stale one. The release goes through src/db/redis.py: delete_if_equal (compare and delete in one WATCH/MULTI).
This test fails on any new `if await <client>.get(KEY) == ...:` followed by `await <client>.delete(KEY)` in src/.
"""

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
GET_THEN_DELETE = re.compile(r"if await [\w.]+\.get\(([^()]*(?:\([^()]*\))?[^()]*)\) ==[^\n]*:\n\s*await [\w.]+\.delete\(\1\)")


def test_no_key_is_released_by_a_get_then_a_delete():
    found = [f"{path.relative_to(ROOT).as_posix()}: {match.group(0).splitlines()[0].strip()}"
             for path in sorted((ROOT / "src").rglob("*.py"))
             for match in GET_THEN_DELETE.finditer(path.read_text(encoding="utf-8"))]
    assert not found, f"use redis.delete_if_equal instead of a GET then a DELETE: {found}"


def test_the_guard_catches_the_pattern_it_names():
    sample = ('        if await self.redis.get(_spectating_key(uid)) == str(gid):\n'
              '            await self.redis.delete(_spectating_key(uid))\n')
    assert GET_THEN_DELETE.search(sample)
    assert GET_THEN_DELETE.search("if await r.get(key) == raw:\n    await r.delete(key)\n")
    assert not GET_THEN_DELETE.search("if await r.get(key) == raw:\n    await r.delete(other)\n")
