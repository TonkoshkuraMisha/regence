"""
Guard (review 03.12.2026): no async code of src/ calls the synchronous password hashing. One Argon2id call is ~50 ms
of CPU and 64 MiB; on the event loop it stalls every live game of the process. Async code awaits
security.hash_password / security.check_password, which run it in a thread under a limit. The same holds for PGN
parsing (read_games, up to MAX_PGN_CHARS of text): async code hands it to asyncio.to_thread (tasks 45.12, 39.58 - the
chess.com import still parsed on the loop). And for Google's ID token check, which may fetch Google's keys with a
blocking urllib call: async code hands verify_id_token to run_network (task 39.87).
"""

import ast
from pathlib import Path

SRC = Path(__file__).resolve().parent.parent / "src"
BLOCKING = {"get_password_hash", "verify_password", "read_games", "verify_id_token", "get_signing_key_from_jwt"}


def _direct_nodes(func: ast.AsyncFunctionDef):
    """The nodes that run on the event loop itself: a nested lambda or function (handed to a thread) is skipped."""
    stack = list(func.body)
    while stack:
        node = stack.pop()
        yield node
        for child in ast.iter_child_nodes(node):
            if not isinstance(child, (ast.Lambda, ast.FunctionDef, ast.AsyncFunctionDef)):
                stack.append(child)


def _blocking_calls_in_async(tree: ast.AST) -> list[int]:
    found = []
    for func in ast.walk(tree):
        if isinstance(func, ast.AsyncFunctionDef):
            for node in _direct_nodes(func):
                if isinstance(node, ast.Call):
                    name = node.func.attr if isinstance(node.func, ast.Attribute) else getattr(node.func, "id", None)
                    if name in BLOCKING:
                        found.append(node.lineno)
    return sorted(found)


def test_async_code_never_hashes_on_the_event_loop():
    offenders = [
        f"{path.relative_to(SRC.parent)}:{line}"
        for path in sorted(SRC.rglob("*.py"))
        for line in _blocking_calls_in_async(ast.parse(path.read_text(encoding="utf-8")))
    ]
    assert offenders == []


def test_guard_sees_a_blocking_call():
    assert _blocking_calls_in_async(ast.parse("async def f():\n    return get_password_hash('x')\n")) == [2]
    assert _blocking_calls_in_async(ast.parse("def f():\n    return get_password_hash('x')\n")) == []
