"""
Every Lua script the application runs on Redis is declared here with the keys it may write (task 40.7, review of
#1948). The guards of Redis keys read Python's syntax tree (tests/test_redis_key_bounds.py, tests/test_no_get_then_delete.py)
and cannot see inside a script, so a script that writes a key without a bound would pass them. This test reads src/
for register_script / eval / evalsha calls: each must name a module constant listed in SCRIPTS, and the script's Redis
commands must be within the commands declared for it. A new script is added here with its writes, and the keys it
creates get their bounds in src/core/redis_key_bounds.py.
"""

import ast
import re
from pathlib import Path

from src.services import game_state

SRC = Path(__file__).resolve().parent.parent / "src"
SCRIPT_CALLS = {"register_script", "eval", "evalsha"}
# The declared scripts: the constant's name -> (the script, the Redis commands it may run). A script that only deletes
# creates no key, so it needs no bound.
SCRIPTS = {
    "CLEAR_FINISHED_GAME_LUA": (game_state.CLEAR_FINISHED_GAME_LUA, {"HMGET", "GET", "DEL", "SREM", "ZREM"}),
}


def _script_calls() -> list[tuple[str, int, ast.expr | None]]:
    calls = []
    for path in SRC.rglob("*.py"):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr in SCRIPT_CALLS:
                calls.append((str(path.relative_to(SRC)), node.lineno, node.args[0] if node.args else None))
    return calls


def test_every_script_call_names_a_declared_script():
    calls = _script_calls()
    assert calls, "no script call found: the scan is broken"
    for where, line, first in calls:
        assert isinstance(first, ast.Name) and first.id in SCRIPTS, f"{where}:{line}: an undeclared Redis script"


def test_each_declared_script_runs_only_its_declared_commands():
    for name, (script, allowed) in SCRIPTS.items():
        used = {command.upper() for command in re.findall(r"redis\.call\('([A-Za-z]+)'", script)}
        assert used, f"{name}: no redis.call found"
        assert used <= allowed, f"{name} runs {sorted(used - allowed)} beyond its declaration"
