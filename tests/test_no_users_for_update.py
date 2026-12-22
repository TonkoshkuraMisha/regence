"""
Guard (task 39.125, after 39.111): no server module locks a users row with a plain FOR UPDATE.

A plain FOR UPDATE on a player's row also blocks FOR KEY SHARE - the lock every insert or update of a row that refers to
the player takes for its foreign key check (an award, a notification, a game). A transaction holding the player's row
while it waits for something the other one holds closes a cycle PostgreSQL breaks with 40P01 (39.111: two cheater
decisions sharing an arena). Every users lock in the project serves to order writers of that player (rating, bookings,
queue decisions), which FOR NO KEY UPDATE (`with_for_update(key_share=True)`, or `{"key_share": True}` in `db.get`)
does just as well. Source: every `*.py` file under src/.
"""

import ast
from pathlib import Path

SRC = Path(__file__).resolve().parent.parent / "src"


def _is_user(node: ast.AST) -> bool:
    """`User` or `User.<column>`."""
    return (isinstance(node, ast.Name) and node.id == "User") or (
        isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name) and node.value.id == "User")


def _selects_users(node: ast.AST) -> bool:
    """Whether a call chain starts from select(User...) - walking down .where(...).order_by(...) and so on."""
    while isinstance(node, ast.Call):
        func = node.func
        if isinstance(func, ast.Name) and func.id == "select":
            return any(_is_user(arg) for arg in node.args)
        if not isinstance(func, ast.Attribute):
            return False
        node = func.value
    return False


def _keyword_true(call: ast.Call, name: str) -> bool:
    return any(k.arg == name and isinstance(k.value, ast.Constant) and k.value.value is True for k in call.keywords)


def _plain_users_locks(tree: ast.AST) -> list[int]:
    found = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call) or not isinstance(node.func, ast.Attribute):
            continue
        # select(User...)...with_for_update() without key_share=True (read=True - FOR SHARE - is fine too)
        if (node.func.attr == "with_for_update" and _selects_users(node.func.value)
                and not (_keyword_true(node, "key_share") or _keyword_true(node, "read"))):
            found.append(node.lineno)
        # db.get(User, id, with_for_update=True | {...} without "key_share": True)
        if node.func.attr == "get" and node.args and _is_user(node.args[0]):
            lock = next((k.value for k in node.keywords if k.arg == "with_for_update"), None)
            if lock is None:
                continue
            key_share = isinstance(lock, ast.Dict) and any(
                isinstance(k, ast.Constant) and k.value in ("key_share", "read")
                and isinstance(v, ast.Constant) and v.value is True for k, v in zip(lock.keys, lock.values, strict=True))
            if not key_share:
                found.append(node.lineno)
    return found


def test_no_users_row_is_locked_with_a_plain_for_update():
    offenders = []
    for path in sorted(SRC.rglob("*.py")):
        for line in _plain_users_locks(ast.parse(path.read_text(encoding="utf-8"))):
            offenders.append(f"{path.relative_to(SRC.parent)}:{line}")
    assert offenders == [], "lock users rows FOR NO KEY UPDATE (with_for_update(key_share=True)):\n" + "\n".join(offenders)


def test_the_guard_sees_both_forms():
    """The guard itself: it flags the plain forms and lets the NO KEY UPDATE ones pass."""
    flagged = _plain_users_locks(ast.parse(
        "select(User.id).where(User.id == 1).with_for_update()\n"
        "db.get(User, 1, with_for_update=True)\n"
        "db.get(User, 1, with_for_update={'nowait': True})\n"))
    assert flagged == [1, 2, 3]
    assert _plain_users_locks(ast.parse(
        "select(User).where(User.id == 1).order_by(User.id).with_for_update(key_share=True)\n"
        "db.get(User, 1, with_for_update={'key_share': True}, populate_existing=True)\n"
        "select(Game).where(Game.id == 1).with_for_update()\n")) == []
