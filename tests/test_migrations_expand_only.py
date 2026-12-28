# --- FILE: tests/test_migrations_expand_only.py ---
"""
Guard (task 40.10, TD-11): rolling back a release must not break on the database the newer release left behind. A
deploy runs migrations first and the new code second, and a rollback runs the previous code on the NEW schema, so a
migration may only expand the schema in the release that ships it:
- allowed: new tables and indexes, nullable columns or columns with a server default, wider CHECK constraints, data
  updates;
- contract steps - dropping or renaming a table or column, making a column NOT NULL, changing its type, adding a unique
  constraint, adding a NOT NULL column without a server default - ship one release later, once no running release
  reads or writes the old shape. Such a migration states why it is safe in a module-level CONTRACT string.
Migrations up to BASELINE (the head when the rule was written, 04.12.2026) are history and not checked. The rule for
Redis keys and JSON is the same - readers ignore unknown fields (example: game_state.move_rows, task 39.19).
"""

import ast
import re
from pathlib import Path

VERSIONS = Path(__file__).resolve().parent.parent / "migrations" / "versions"
BASELINE = "a7c3e9d1f5b2"
# Calls of alembic's op that contract the schema whatever their arguments.
CONTRACTING = {"drop_column", "drop_table", "rename_table", "create_unique_constraint"}
# The same steps in raw SQL run through op.execute (independent review of task 54.2: SET NOT NULL in a STEPS constant
# passed unseen): making a column NOT NULL, dropping a column or table, renaming, changing a column's type.
CONTRACTING_SQL = re.compile(
    r"\bSET\s+NOT\s+NULL\b|\bDROP\s+(?:COLUMN|TABLE)\b|\bRENAME\b|\bALTER\s+COLUMN\s+\w+\s+(?:SET\s+DATA\s+)?TYPE\b",
    re.IGNORECASE)


def _module_value(tree: ast.Module, name: str):
    for node in tree.body:
        targets = node.targets if isinstance(node, ast.Assign) else [node.target] if isinstance(node, ast.AnnAssign) else []
        for target in targets:
            if isinstance(target, ast.Name) and target.id == name and node.value is not None:
                return ast.literal_eval(node.value)
    return None


def _migrations() -> dict[str, tuple[str | None, Path]]:
    found = {}
    for path in VERSIONS.glob("*.py"):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        found[_module_value(tree, "revision")] = (_module_value(tree, "down_revision"), path)
    return found


def _history(migrations: dict) -> set[str]:
    """BASELINE and every revision before it."""
    seen, todo = set(), [BASELINE]
    while todo:
        rev = todo.pop()
        if rev is None or rev in seen:
            continue
        seen.add(rev)
        down = migrations[rev][0]
        todo.extend(down if isinstance(down, list | tuple) else [down])
    return seen


def _keyword(call: ast.Call, name: str):
    return next((k.value for k in call.keywords if k.arg == name), None)


def _sql_of_upgrade(tree: ast.Module, upgrade: ast.FunctionDef) -> list[str]:
    """The string literals upgrade() can run as raw SQL: its own, and those of the module-level names it reads (a
    migration may keep its statements in a constant, like a7d2c4e6f8b1's STEPS)."""
    used = {n.id for n in ast.walk(upgrade) if isinstance(n, ast.Name)}
    roots: list[ast.AST] = [upgrade]
    for node in tree.body:
        targets = node.targets if isinstance(node, ast.Assign) else [node.target] if isinstance(node, ast.AnnAssign) else []
        if targets and node.value is not None and any(isinstance(t, ast.Name) and t.id in used for t in targets):
            roots.append(node.value)
    docstring = ast.get_docstring(upgrade, clean=False)
    return [n.value for root in roots for n in ast.walk(root)
            if isinstance(n, ast.Constant) and isinstance(n.value, str) and n.value != docstring]


def contracting_steps(source: str) -> list[str]:
    """The contracting calls inside upgrade() of a migration's source (the rules of the module docstring), and the same
    steps written as raw SQL for op.execute."""
    tree = ast.parse(source)
    upgrade = next((n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "upgrade"), None)
    steps = [f"raw SQL: {match.group(0)}" for sql in (_sql_of_upgrade(tree, upgrade) if upgrade else [])
             for match in [CONTRACTING_SQL.search(sql)] if match]
    for node in ast.walk(upgrade) if upgrade else []:
        if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                and isinstance(node.func.value, ast.Name) and node.func.value.id in ("op", "batch_op")):
            continue
        name = node.func.attr
        if name in CONTRACTING:
            steps.append(name)
        elif name == "alter_column":
            nullable = _keyword(node, "nullable")
            if (isinstance(nullable, ast.Constant) and nullable.value is False) or _keyword(node, "new_column_name") \
                    or _keyword(node, "type_"):
                steps.append("alter_column (NOT NULL, rename or type)")
        elif name == "add_column":
            column = next((a for a in node.args if isinstance(a, ast.Call)), None)
            nullable = _keyword(column, "nullable") if column else None
            if isinstance(nullable, ast.Constant) and nullable.value is False and not _keyword(column, "server_default"):
                steps.append("add_column NOT NULL without server_default")
    return steps


def test_the_rule_is_checked():
    assert contracting_steps("def upgrade():\n    op.drop_column('t', 'c')\n") == ["drop_column"]
    assert contracting_steps("def upgrade():\n    op.alter_column('t', 'c', nullable=False)\n")
    assert contracting_steps("def upgrade():\n    op.add_column('t', sa.Column('c', sa.Integer(), nullable=False))\n")
    assert not contracting_steps(
        "def upgrade():\n    op.add_column('t', sa.Column('c', sa.Integer(), nullable=False, server_default='0'))\n")
    assert not contracting_steps("def downgrade():\n    op.drop_column('t', 'c')\n")  # only the upgrade counts
    # raw SQL, in upgrade() itself or in a module-level constant it reads; the downgrade's SQL does not count
    assert contracting_steps("def upgrade():\n    op.execute('ALTER TABLE t ALTER COLUMN c SET NOT NULL')\n")
    assert contracting_steps("STEPS = ('ALTER TABLE t ALTER COLUMN c SET NOT NULL',)\n"
                             "def upgrade():\n    for step in STEPS:\n        op.execute(step)\n")
    assert contracting_steps("def upgrade():\n    op.execute('alter table t alter column c type bigint')\n")
    assert not contracting_steps("UNDO = 'ALTER TABLE t ALTER COLUMN c SET NOT NULL'\n"
                                 "def upgrade():\n    op.execute('CREATE INDEX i ON t (c)')\n"
                                 "def downgrade():\n    op.execute(UNDO)\n")


def test_new_migrations_only_expand_the_schema_or_say_why_a_contract_is_safe():
    migrations = _migrations()
    assert BASELINE in migrations
    history = _history(migrations)
    offenders = []
    for rev, (_down, path) in migrations.items():
        if rev in history:
            continue
        source = path.read_text(encoding="utf-8")
        steps = contracting_steps(source)
        if steps and not _module_value(ast.parse(source), "CONTRACT"):
            offenders.append(f"{path.name}: {', '.join(steps)}")
    assert offenders == [], "a contract step needs a CONTRACT string and the previous release no longer using it"
