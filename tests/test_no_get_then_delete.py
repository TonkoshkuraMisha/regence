"""
Guard of a bug class (task 51.6): releasing a Redis key by "GET, compare, then DELETE" is not atomic - a value written
between the two calls (a new game link, a lock taken over after ours expired, a new spectating reference) is deleted
with the stale one. The release goes through src/db/redis.py: delete_if_equal (compare and delete in one WATCH/MULTI).

The check reads the syntax tree of every function in src/: a Redis read `await <redis client>.get(K)` (a receiver whose
name says redis, one argument - not a database session's get) followed later in the same function by
`await <redis client>.delete(K)` of the same key expression fails, whatever lies between them: a comparison in the
condition, a value kept in a variable, an early return on `!=`, compound conditions, nested calls in the key.
"""

import ast
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

# A GET then a DELETE of the same key that is not a release by its owner, with the reason it is safe.
EXEMPT = {
    "src/services/auth_sessions.py: revoke: _key(token)":
        "the key is one token's own record; a refresh writes the rotated token under a new key, never into this one",
    "src/services/matchmaker.py: accept_private_invite: key":
        "the DELETE's count is the single winner of the invite; a put-back writes the same record that was read",
    "src/services/matchmaker.py: cancel_private_invite: key":
        "the DELETE's count decides against a parallel accept, after the withdrawal mark the put-back reads",
    "src/services/two_factor.py: confirm_setup: _pending_key(user.id)":
        "the confirmed secret becomes the account's; a newer pending setup it removes is simply started again",
}


def _redis_call(node: ast.AST, method: str) -> ast.Call | None:
    """`await <...redis...>.<method>(...)` - the call, else None."""
    if not isinstance(node, ast.Await) or not isinstance(node.value, ast.Call):
        return None
    func = node.value.func
    if not isinstance(func, ast.Attribute) or func.attr != method:
        return None
    if "redis" not in ast.unparse(func.value).lower():
        return None
    return node.value


def get_then_delete(source: str) -> list[str]:
    """`function: key` for every Redis key read by a GET and later deleted by a DELETE in the same function."""
    found = []
    for function in ast.walk(ast.parse(source)):
        if not isinstance(function, (ast.AsyncFunctionDef, ast.FunctionDef)):
            continue
        read: dict[str, int] = {}
        deleted: list[tuple[str, int]] = []
        for node in ast.walk(function):
            if (call := _redis_call(node, "get")) is not None and len(call.args) == 1 and not call.keywords:
                key = ast.unparse(call.args[0])
                read[key] = min(read.get(key, node.lineno), node.lineno)
            elif (call := _redis_call(node, "delete")) is not None:
                deleted.extend((ast.unparse(arg), node.lineno) for arg in call.args)
        found.extend(f"{function.name}: {key}" for key, line in deleted if key in read and read[key] < line)
    return found


def test_no_key_is_released_by_a_get_then_a_delete():
    found = [f"{path.relative_to(ROOT).as_posix()}: {hit}"
             for path in sorted((ROOT / "src").rglob("*.py"))
             for hit in get_then_delete(path.read_text(encoding="utf-8"))]
    found = [hit for hit in found if hit not in EXEMPT]
    assert not found, f"use redis.delete_if_equal instead of a GET then a DELETE: {found}"


def test_every_exemption_still_names_a_real_hit():
    hits = {f"{path.relative_to(ROOT).as_posix()}: {hit}"
            for path in sorted((ROOT / "src").rglob("*.py"))
            for hit in get_then_delete(path.read_text(encoding="utf-8"))}
    assert set(EXEMPT) <= hits, f"stale exemptions: {set(EXEMPT) - hits}"


def test_the_guard_catches_the_shapes_it_names():
    caught = [
        # the comparison in the condition, a key with nested calls
        "async def f(self, uid, gid):\n"
        "    if await self.redis.get(_spectating_key(int(uid))) == str(gid):\n"
        "        await self.redis.delete(_spectating_key(int(uid)))\n",
        # the value in a variable, an early return on !=, a compound condition
        "async def f(redis_client, key, token, ok):\n"
        "    current = await redis_client.get(key)\n"
        "    if current != token or not ok:\n"
        "        return\n"
        "    await redis_client.delete(key)\n",
        # a read, then an unconditional delete of the same key
        "async def f(self, key):\n"
        "    gid = await self.redis.get(key)\n"
        "    if gid:\n"
        "        await self.redis.delete(key)\n",
    ]
    for source in caught:
        assert get_then_delete(source), source
    passed = [
        "async def f(self, key, other):\n    if await self.redis.get(key) == 1:\n        await self.redis.delete(other)\n",
        "async def f(db, key):\n    row = await db.get(Game, key)\n    await db.delete(row)\n",          # a database session
        "async def f(self, key):\n    await self.redis.delete(key)\n    await self.redis.get(key)\n",  # delete first
    ]
    for source in passed:
        assert not get_then_delete(source), source
