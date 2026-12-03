"""
Guard (task 35.16, docs/STANDARD.md "errors explicitly"): no server module swallows an arbitrary exception without a
trace. A handler that catches everything (a bare `except:`, `except Exception` or `except BaseException`) must do
something - log with context, fall back, re-raise - never only `pass`. Narrow handlers whose meaning is clear from the
exception type (an invalid token, a cancelled task) may still pass. Source: every `*.py` file under src/.
"""

import ast
from pathlib import Path

SRC = Path(__file__).resolve().parent.parent / "src"
CATCH_ALL = {"Exception", "BaseException"}


def _catches_everything(handler: ast.ExceptHandler) -> bool:
    kind = handler.type
    if kind is None:
        return True
    names = kind.elts if isinstance(kind, ast.Tuple) else [kind]
    return any(isinstance(n, ast.Name) and n.id in CATCH_ALL for n in names)


def _silent_catch_alls(tree: ast.AST) -> list[int]:
    return [
        node.lineno
        for node in ast.walk(tree)
        if isinstance(node, ast.ExceptHandler)
        and _catches_everything(node)
        and all(isinstance(stmt, ast.Pass) for stmt in node.body)
    ]


def test_no_catch_all_handler_only_passes():
    offenders = [
        f"{path.relative_to(SRC.parent)}:{line}"
        for path in sorted(SRC.rglob("*.py"))
        for line in _silent_catch_alls(ast.parse(path.read_text(encoding="utf-8")))
    ]
    assert offenders == []


def test_guard_detects_silent_and_allows_logged_handlers():
    silent = ast.parse("try:\n    x()\nexcept Exception:\n    pass\n")
    bare = ast.parse("try:\n    x()\nexcept:\n    pass\n")
    in_tuple = ast.parse("try:\n    x()\nexcept (ValueError, Exception):\n    pass\n")
    logged = ast.parse("try:\n    x()\nexcept Exception as exc:\n    log(exc)\n")
    narrow = ast.parse("try:\n    x()\nexcept KeyError:\n    pass\n")
    assert _silent_catch_alls(silent) == [3]
    assert _silent_catch_alls(bare) == [3]
    assert _silent_catch_alls(in_tuple) == [3]
    assert _silent_catch_alls(logged) == []
    assert _silent_catch_alls(narrow) == []
