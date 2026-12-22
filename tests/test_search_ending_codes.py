"""
The client ends a lobby search only on SEARCH_ENDING_CODES (task 41.26, frontend/src/components/chessboard/types.ts)
and pauses it on SEARCH_PAUSING_CODES (task 39.130): each must be a registered code the matchmaker really answers
join_queue with, or the list silently stops working, and no code may both end and pause a search. A search-ending code
must come from join_queue itself, not merely from the module: rating_out_of_range, the refusal of an accept, sat in the
list until task 39.132 because the check took a code raised anywhere in the matchmaker.
"""

import ast
import re
from pathlib import Path

from src.core.errors import ERROR_MESSAGES

ROOT = Path(__file__).resolve().parent.parent
TYPES = (ROOT / "frontend/src/components/chessboard/types.ts").read_text(encoding="utf-8")
MATCHMAKING = "".join((ROOT / "src/services" / name).read_text(encoding="utf-8") for name in ("matchmaker.py", "drain.py"))
# Module constants naming a code (DRAINING_CODE = "server_draining"): a refusal may raise the name instead of the text.
NAMED_CODES = dict(re.findall(r'^([A-Z_]+) = "([a-z_]+)"$', MATCHMAKING, flags=re.M))


def _raised(code: str) -> bool:
    names = [name for name, value in NAMED_CODES.items() if value == code]
    return f'MatchmakingError("{code}"' in MATCHMAKING or any(f"MatchmakingError({name})" in MATCHMAKING for name in names)


def _codes_of(name: str) -> list[str]:
    block = re.search(rf"export const {name}[^=]*= new Set\(\[(.*?)\]\)", TYPES, re.S)
    assert block, f"{name} not found"
    codes = re.findall(r"'([a-z_]+)'", block.group(1))
    assert codes
    return codes


# Exception names whose handler catches a MatchmakingError.
_CATCHING = {"MatchmakingError", "Exception", "BaseException"}


def _catches_refusals(handler: ast.ExceptHandler) -> bool:
    kinds = handler.type.elts if isinstance(handler.type, ast.Tuple) else [handler.type]
    return any(kind is None or (isinstance(kind, ast.Name) and kind.id in _CATCHING) for kind in kinds)


def _codes_raised_again(handler: ast.ExceptHandler) -> set[str] | None:
    """
    The codes a handler lets out: None when it raises every refusal again (a bare `raise` of its own body), otherwise the
    codes of each `if err.code == "x"` / `if err.code in ("x", "y")` whose body raises again.
    """
    if any(isinstance(stmt, ast.Raise) and stmt.exc is None for stmt in handler.body):
        return None
    codes: set[str] = set()
    for node in ast.walk(handler):
        if not (isinstance(node, ast.If) and any(isinstance(stmt, ast.Raise) and stmt.exc is None for stmt in node.body)):
            continue
        test = node.test
        if isinstance(test, ast.Compare) and isinstance(test.left, ast.Attribute) and test.left.attr == "code":
            for value in test.comparators:
                items = value.elts if isinstance(value, (ast.Tuple, ast.List, ast.Set)) else [value]
                codes |= {item.value for item in items if isinstance(item, ast.Constant) and isinstance(item.value, str)}
    return codes


def _join_queue_codes() -> set[str]:
    """
    The codes join_queue can refuse with: a MatchmakingError raised in its body, or in a function or method of the
    module it calls, followed through their calls in turn. A call inside `try ... except MatchmakingError` gives only
    what the handler raises again (join_queue tries each waiting challenge with accept_challenge and lets out only
    self_in_game). A name the module does not define (a Redis call, another module) ends the walk, and two definitions
    of one name are both followed. It reads a code given as the first argument - a string or a module constant; a code
    given otherwise, or raised in another module (drain.py's server_draining, a pausing code), is not seen.
    """
    tree = ast.parse((ROOT / "src/services/matchmaker.py").read_text(encoding="utf-8"))
    defs: dict[str, list[ast.AST]] = {}
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            defs.setdefault(node.name, []).append(node)
    codes: set[str] = set()
    todo: list[str] = []

    def visit(node: ast.AST) -> None:
        if isinstance(node, ast.Try):
            handlers = [handler for handler in node.handlers if _catches_refusals(handler)]
            let_out = [_codes_raised_again(handler) for handler in handlers]
            if handlers and all(codes_out is not None for codes_out in let_out):
                for codes_out in let_out:
                    codes.update(codes_out or ())
                for part in (*node.handlers, *node.orelse, *node.finalbody):   # the try body's refusals stay inside
                    visit(part)
                return
        if isinstance(node, ast.Call):
            callee = node.func.attr if isinstance(node.func, ast.Attribute) else getattr(node.func, "id", None)
            first = node.args[0] if node.args else None
            if callee == "MatchmakingError":
                if isinstance(first, ast.Constant) and isinstance(first.value, str):
                    codes.add(first.value)
                elif isinstance(first, ast.Name) and first.id in NAMED_CODES:
                    codes.add(NAMED_CODES[first.id])
            elif callee:
                todo.append(callee)
        for child in ast.iter_child_nodes(node):
            visit(child)

    seen: set[str] = set()
    todo.append("join_queue")
    while todo:
        name = todo.pop()
        if name in seen:
            continue
        seen.add(name)
        for definition in defs.get(name, []):
            visit(definition)
    return codes


def test_every_search_ending_code_is_a_refusal_of_join_queue_itself():
    join_codes = _join_queue_codes()
    assert {"self_in_game", "invalid_time_control"} <= join_codes     # the walk still finds the join's own refusals
    for code in _codes_of("SEARCH_ENDING_CODES"):
        assert code in ERROR_MESSAGES, code
        assert code in join_codes, code


def test_every_search_pausing_code_is_a_real_refusal_that_does_not_also_end_the_search():
    pausing = _codes_of("SEARCH_PAUSING_CODES")
    assert set(pausing).isdisjoint(_codes_of("SEARCH_ENDING_CODES"))
    for code in pausing:
        assert code in ERROR_MESSAGES, code
        assert _raised(code), code
