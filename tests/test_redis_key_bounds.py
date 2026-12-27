"""
Guard of a bug class (task 39.202, external review 27.12): a Redis key that a player's request writes with no bound on
its lifetime or on how many such keys one player (or one script) can create. Redis runs with maxmemory and noeviction,
so such a key family is a lever to fill it - and a full Redis stops moves, sign-ins and new games for everyone. The
review found one (every refresh left the replaced token's key for a day with no cap); a TTL alone did not save it,
because the count was unbounded.

The check reads the syntax tree of every function in src/ and finds each call that writes a Redis key (SET, HSET,
SADD, ZADD, RPUSH, INCR and the rest of WRITES, plus hset_if_absent of src/db/redis.py) on a Redis client or pipeline.
Each such site must have an entry in src/core/redis_key_bounds.py naming what ends the key (its TTL or the event that
deletes it) and what bounds how many there are (per player, per game, a fixed set). A new write without an entry fails
here: whoever adds it has to answer those two questions in review. An entry whose site is gone fails too.
"""

import ast
from pathlib import Path

from src.core.redis_key_bounds import KEY_BOUNDS

ROOT = Path(__file__).resolve().parent.parent

# Redis commands that create or grow a key.
WRITES = frozenset({
    "set", "setex", "psetex", "setnx", "hset", "hsetnx", "hincrby", "hincrbyfloat", "hmset", "sadd", "zadd", "zincrby",
    "rpush", "lpush", "rpushx", "lpushx", "linsert", "lset", "incr", "incrby", "incrbyfloat", "xadd", "pfadd", "getset",
    "append", "setrange", "geoadd", "eval", "evalsha", "fcall",
})
# Helpers of src/db/redis.py that write a key given as their second argument.
HELPER_WRITES = frozenset({"hset_if_absent", "keep_latest_owned"})
# Names of the receivers that are a Redis client or one of its pipelines in this code base.
CLIENT_MARKERS = ("redis", "pipe", "client")
# Receivers whose name says redis but that are something else (Prometheus gauges).
NOT_CLIENTS = frozenset({"REDIS_USED_MEMORY", "REDIS_MAX_MEMORY"})


def _is_client(receiver: ast.expr) -> bool:
    text = ast.unparse(receiver)
    return text not in NOT_CLIENTS and any(marker in text.lower() for marker in CLIENT_MARKERS)


def write_sites(source: str, path: str) -> set[str]:
    """`path: function: command: key` for every Redis write in a module's functions."""
    sites = set()
    for function in ast.walk(ast.parse(source)):
        if not isinstance(function, (ast.AsyncFunctionDef, ast.FunctionDef)):
            continue
        for node in ast.walk(function):
            if not isinstance(node, ast.Call):
                continue
            func = node.func
            if isinstance(func, ast.Attribute) and func.attr in WRITES and _is_client(func.value) and node.args:
                sites.add(f"{path}: {function.name}: {func.attr}: {ast.unparse(node.args[0])}")
            elif (name := func.id if isinstance(func, ast.Name) else func.attr if isinstance(func, ast.Attribute)
                  else None) in HELPER_WRITES and len(node.args) > 1:
                sites.add(f"{path}: {function.name}: {name}: {ast.unparse(node.args[1])}")
    return sites


def _all_sites() -> set[str]:
    return {site for path in sorted((ROOT / "src").rglob("*.py"))
            for site in write_sites(path.read_text(encoding="utf-8"), path.relative_to(ROOT).as_posix())}


def test_every_redis_write_names_what_bounds_its_keys():
    missing = sorted(_all_sites() - set(KEY_BOUNDS))
    assert not missing, ("each Redis write needs an entry in src/core/redis_key_bounds.py: what ends the key and what "
                         f"bounds how many there are: {missing}")


def test_every_entry_still_names_a_real_write():
    stale = sorted(set(KEY_BOUNDS) - _all_sites())
    assert not stale, f"stale entries in src/core/redis_key_bounds.py: {stale}"


def test_every_entry_answers_both_questions():
    for site, (lifetime, count) in KEY_BOUNDS.items():
        assert lifetime.strip() and count.strip(), site


def test_the_guard_catches_the_shapes_it_names():
    source = (
        "async def f(self, pipe, uid):\n"
        "    await self.redis.set(f'k:{uid}', 1)\n"
        "    pipe.zadd(_key(uid), {'a': 1})\n"
        "    await redis_module.redis_client.incr('n')\n"
        "    await hset_if_absent(self.redis, f'h:{uid}', {})\n"
        "    await redis_module.keep_latest_owned(redis_module.redis_client, f'i:{uid}', 'x', 5, 60)\n"
        "    REDIS_USED_MEMORY.set(1.0)\n"
        "    await db.set(1)\n"
    )
    assert write_sites(source, "m.py") == {
        "m.py: f: set: f'k:{uid}'", "m.py: f: zadd: _key(uid)", "m.py: f: incr: 'n'",
        "m.py: f: hset_if_absent: f'h:{uid}'", "m.py: f: keep_latest_owned: f'i:{uid}'",
    }
