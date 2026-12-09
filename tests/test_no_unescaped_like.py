"""
Guard (cold audit 09.12.2026, task 39.58): no LIKE pattern in src/ is built from an f-string. A player's text with "%" or
"_" turned a "starts with" search into "matches anything" (player search: "_" found every name, "%" every player). A
pattern from input goes through startswith / contains / endswith with autoescape=True, which escapes the wildcards.
"""

import ast
from pathlib import Path

SRC = Path(__file__).resolve().parent.parent / "src"
LIKE = {"like", "ilike", "not_like", "not_ilike"}


def _formatted_patterns(tree: ast.AST) -> list[int]:
    return sorted(node.lineno for node in ast.walk(tree)
                  if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr in LIKE
                  and node.args and isinstance(node.args[0], ast.JoinedStr))


def test_no_like_pattern_is_built_from_an_fstring():
    offenders = [f"{path.relative_to(SRC.parent)}:{line}" for path in sorted(SRC.rglob("*.py"))
                 for line in _formatted_patterns(ast.parse(path.read_text(encoding="utf-8")))]
    assert offenders == []


def test_guard_sees_a_formatted_pattern():
    assert _formatted_patterns(ast.parse('q = col.like(f"{x}%")\n')) == [1]
    assert _formatted_patterns(ast.parse('q = col.like("basics-%")\n')) == []
