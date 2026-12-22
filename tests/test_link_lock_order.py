"""
Guard (review of task 39.122): every function that writes e-mail links (an UPDATE of email_tokens) locks the link's
player first - email_links._lock_player - so every writer takes the users row, then the email_tokens rows. A password
change held the player and spent the reset links while a reset marked its link and waited for the player: PostgreSQL
aborted one of them (40P01). Source: every `*.py` file under src/.
"""

import ast
from pathlib import Path

SRC = Path(__file__).resolve().parent.parent / "src"


def _first_line(function: ast.AST, test) -> int | None:
    lines = [node.lineno for node in ast.walk(function) if test(node)]
    return min(lines) if lines else None


def _updates_links(node: ast.AST) -> bool:
    return (isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "update"
            and bool(node.args) and isinstance(node.args[0], ast.Name) and node.args[0].id == "EmailToken")


def _locks_player(node: ast.AST) -> bool:
    return isinstance(node, ast.Call) and getattr(node.func, "attr", getattr(node.func, "id", None)) == "_lock_player"


def test_every_link_writer_locks_the_player_first():
    offenders, writers = [], 0
    for path in sorted(SRC.rglob("*.py")):
        for function in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if not isinstance(function, ast.FunctionDef | ast.AsyncFunctionDef):
                continue
            write = _first_line(function, _updates_links)
            if write is None:
                continue
            writers += 1
            lock = _first_line(function, _locks_player)
            if lock is None or lock > write:
                offenders.append(f"{path.relative_to(SRC.parent).as_posix()}:{write} ({function.name})")
    assert writers >= 3, writers  # _consume, spend_unused, forget_unguarded_address at least: the guard sees them
    assert offenders == [], "call email_links._lock_player before writing links in:\n" + "\n".join(offenders)
