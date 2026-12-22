"""
Guard (task 39.122, cold audit 22.12): the token version is raised only by auth_sessions.bump_token_version, as
`token_version + 1` in the database. Four places wrote `user.token_version = (user.token_version or 0) + 1` from the
value the session once read; two revocations at once then wrote the same version and the tokens of the one in between
stayed valid. Source: every `*.py` file under src/. It sees the forms the project writes - an attribute assignment and
`.values(token_version=...)`; setattr, a dict of values or raw SQL would pass it (none exist).
"""

import ast
from pathlib import Path

SRC = Path(__file__).resolve().parent.parent / "src"
OWNER = ("services/auth_sessions.py", "bump_token_version")


def _writes(tree: ast.AST) -> list[tuple[int, str]]:
    """(line, enclosing function) of every `<x>.token_version = ...` and every `.values(token_version=...)`."""
    found = []
    for function in [n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef | ast.AsyncFunctionDef)] + [tree]:
        name = getattr(function, "name", "<module>")
        for node in ast.walk(function):
            targets = node.targets if isinstance(node, ast.Assign) else (
                [node.target] if isinstance(node, ast.AugAssign | ast.AnnAssign) else [])
            if any(isinstance(t, ast.Attribute) and t.attr == "token_version" for t in targets):
                found.append((node.lineno, name))
            if (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "values"
                    and any(k.arg == "token_version" for k in node.keywords)):
                found.append((node.lineno, name))
    return sorted(set(found))


def test_only_bump_token_version_writes_the_version():
    writers = []
    for path in sorted(SRC.rglob("*.py")):
        relative = path.relative_to(SRC).as_posix()
        for line, function in _writes(ast.parse(path.read_text(encoding="utf-8"))):
            # The module walk sees every write a second time under "<module>": only the innermost function counts.
            if function != "<module>" and (relative, function) != OWNER:
                writers.append(f"src/{relative}:{line} ({function})")
    assert writers == [], "raise the version with auth_sessions.bump_token_version:\n" + "\n".join(writers)


def test_the_owner_is_still_there():
    """The guard would pass vacuously if the helper were renamed: it must still write the version."""
    source = (SRC / OWNER[0]).read_text(encoding="utf-8")
    assert OWNER[1] in {name for _, name in _writes(ast.parse(source))}
