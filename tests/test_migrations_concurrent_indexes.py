# --- FILE: tests/test_migrations_concurrent_indexes.py ---
"""
Guard (TD-35, cold audit 16.12.2026): a new index on a table that grows with play is built CONCURRENTLY. A plain
CREATE INDEX holds a SHARE lock for the whole build, so every move, message or notification written to that table waits
for it - on a large table, minutes of a frozen site during a deploy. Migration b6e2f8a4c1d7 did that on two such tables
while the next one, c8f1a5d3e7b9, built on the same kind of table concurrently for exactly this reason.

The rule for a migration after BASELINE (the head when the rule was written): every op.create_index in upgrade() on a
table of HOT_TABLES passes postgresql_concurrently=True inside `with op.get_context().autocommit_block():` (CONCURRENTLY
cannot run in a transaction). A table the same upgrade() creates is empty and exempt.
"""

import ast
from pathlib import Path

from tests.test_migrations_expand_only import _keyword, _migrations

VERSIONS = Path(__file__).resolve().parent.parent / "migrations" / "versions"
BASELINE = "d4a7c2e9f1b3"
# Tables that grow with play and are written on hot paths (moves, chat, notifications, ratings, puzzles, the feed).
HOT_TABLES = frozenset(
    {
        "games",
        "moves",
        "users",
        "notifications",
        "direct_messages",
        "rating_history",
        "posts",
        "post_comments",
        "post_likes",
        "puzzle_attempts",
        "product_events",
        "arena_games",
        "position_games",
        "follows",
        "blocks",
    }
)


def _history(migrations: dict) -> set[str]:
    """BASELINE and every revision before it (the expand-only guard's walk, from this guard's own baseline)."""
    seen, todo = set(), [BASELINE]
    while todo:
        rev = todo.pop()
        if rev is None or rev in seen:
            continue
        seen.add(rev)
        down = migrations[rev][0]
        todo.extend(down if isinstance(down, list | tuple) else [down])
    return seen


def _op_call(node: ast.AST, name: str) -> bool:
    return (
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr == name
        and isinstance(node.func.value, ast.Name)
        and node.func.value.id == "op"
    )


def _in_autocommit(node: ast.AST, parents: dict[ast.AST, ast.AST]) -> bool:
    while node in parents:
        node = parents[node]
        if isinstance(node, ast.With) and any(
            isinstance(item.context_expr, ast.Call)
            and isinstance(item.context_expr.func, ast.Attribute)
            and item.context_expr.func.attr == "autocommit_block"
            for item in node.items
        ):
            return True
    return False


def blocking_indexes(source: str) -> list[str]:
    """The create_index calls in upgrade() that would lock a hot table for the build (the rule of the docstring)."""
    upgrade = next((n for n in ast.parse(source).body if isinstance(n, ast.FunctionDef) and n.name == "upgrade"), None)
    if upgrade is None:
        return []
    parents = {child: parent for parent in ast.walk(upgrade) for child in ast.iter_child_nodes(parent)}
    created = {
        node.args[0].value
        for node in ast.walk(upgrade)
        if _op_call(node, "create_table") and node.args and isinstance(node.args[0], ast.Constant)
    }
    found = []
    for node in ast.walk(upgrade):
        if not _op_call(node, "create_index") or len(node.args) < 2 or not isinstance(node.args[1], ast.Constant):
            continue
        table = node.args[1].value
        if table not in HOT_TABLES or table in created:
            continue
        concurrently = _keyword(node, "postgresql_concurrently")
        if not (isinstance(concurrently, ast.Constant) and concurrently.value is True and _in_autocommit(node, parents)):
            found.append(table)
    return found


def test_the_rule_is_checked():
    plain = "def upgrade():\n    op.create_index('ix', 'games', ['x'])\n"
    assert blocking_indexes(plain) == ["games"]
    outside = "def upgrade():\n    op.create_index('ix', 'games', ['x'], postgresql_concurrently=True)\n"
    assert blocking_indexes(outside) == ["games"]  # CONCURRENTLY inside a transaction fails
    good = (
        "def upgrade():\n    with op.get_context().autocommit_block():\n"
        "        op.create_index('ix', 'games', ['x'], postgresql_concurrently=True)\n"
    )
    assert blocking_indexes(good) == []
    assert blocking_indexes("def upgrade():\n    op.create_index('ix', 'arenas', ['x'])\n") == []  # a small table
    fresh = "def upgrade():\n    op.create_table('posts')\n    op.create_index('ix', 'posts', ['x'])\n"
    assert blocking_indexes(fresh) == []  # created empty in the same upgrade
    assert blocking_indexes("def downgrade():\n    op.create_index('ix', 'games', ['x'])\n") == []


def test_the_concurrent_migration_of_the_audit_passes_and_the_plain_one_would_not():
    assert blocking_indexes((VERSIONS / "c8f1a5d3e7b9_direct_messages_created_at_index.py").read_text(encoding="utf-8")) == []
    assert blocking_indexes(next(VERSIONS.glob("b6e2f8a4c1d7_*.py")).read_text(encoding="utf-8"))


def test_new_migrations_build_hot_table_indexes_concurrently():
    migrations = _migrations()
    assert BASELINE in migrations
    history = _history(migrations)
    offenders = [
        f"{path.name}: {', '.join(tables)}"
        for rev, (_down, path) in migrations.items()
        if rev not in history and (tables := blocking_indexes(path.read_text(encoding="utf-8")))
    ]
    assert offenders == [], "an index on a hot table is built CONCURRENTLY inside op.get_context().autocommit_block()"
