# --- FILE: tests/test_finish_before_broadcast_guard.py ---
"""
Guard (task 39.23, class of task 39.11): a WebSocket handler that broadcasts a result records it with
finish_game_deferred and runs the follow-up work (anti-cheat, the next Swiss round, the analysis) after game_over.
state_manager.finish_game runs that work at once, before the broadcast - it slipped back in once, on the claim path
merged in parallel with 39.11. No call of it may appear in src/api/websockets.py.
"""

import ast
from pathlib import Path

WEBSOCKETS = Path(__file__).resolve().parent.parent / "src" / "api" / "websockets.py"


def test_websocket_handlers_never_finish_a_game_before_broadcasting_it():
    tree = ast.parse(WEBSOCKETS.read_text(encoding="utf-8"))
    calls = [node.lineno for node in ast.walk(tree)
             if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "finish_game"]
    assert calls == [], f"src/api/websockets.py calls finish_game (use finish_game_deferred) at lines {calls}"
