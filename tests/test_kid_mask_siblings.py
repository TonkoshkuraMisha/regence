"""
A route that answers with a service's view masks it like its sibling routes do (task 44.12, item 1; kid mode, task 44.5).
The escaped defect: GET /simuls/{id} and GET /teams/{id} hid a child the viewer may not see, while the write routes of the
same views - join, leave, start, finish, create - returned them unmasked and named the child.

The rule, read from the source of src/api: in a router module where some route passes a service module's result through
kid_mode.mask_hidden_players (directly or through a local helper), every other route whose answer carries a call of that
same service module must mask too - returned directly, inside a dict or list, or through a variable assigned from it.
Not seen: a result that passes through another local function first; masking it is that helper's job. A route that
answers only about the viewer's own game or request - where the players always see each other (correspondence: "the
players always see their game") - is listed in OWN_GAME with its reason. Modules that never mask are out of this rule's
reach: their names were classified once (15.12.2026) as own data, moderator-only or masked by the caller.
"""

import ast
from pathlib import Path

API = Path(__file__).resolve().parent.parent / "src" / "api"
MASK = "mask_hidden_players"
# The service module that does the masking is not a view source.
NOT_SERVICES = frozenset(("kid_mode",))
# (module, route function) -> why its unmasked answer names no stranger's child: the viewer's own game, request or entry.
OWN_GAME: dict[tuple[str, str], str] = {
    ("correspondence.py", "book_vacation"): "the viewer's own vacation state",
    ("correspondence.py", "create_challenge"): "the opponent the viewer named; a hidden child is player_not_found",
    ("correspondence.py", "accept_challenge"): "a deliberate unmasking: accepting a child's open challenge starts a game "
    "with the child, and the players always see their game (get_game)",
    ("correspondence.py", "move"): "the viewer's own game",
    ("correspondence.py", "resign"): "the viewer's own game",
    ("correspondence.py", "offer_draw"): "the viewer's own game",
    ("correspondence.py", "decline_draw"): "the viewer's own game",
    ("arenas.py", "join_arena"): "the viewer's own entry: {joined, arena_id}, ids only",
    ("arenas.py", "remind"): "the viewer's own reminder: a bool",
    ("arenas.py", "forget_reminder"): "the viewer's own reminder: a bool",
    ("arenas.py", "ready"): "ids only ({game_id} or {waiting}): the pairing is the viewer's own game",
    ("arenas.py", "my_running_arena"): "the card of the viewer's own arena entry: times and control, no player names",
}
ROUTE_METHODS = frozenset(("get", "post", "put", "patch", "delete"))


def _receiver(call: ast.Call) -> str | None:
    """`svc` of a call `svc.fn(...)`, else None."""
    func = call.func
    return func.value.id if isinstance(func, ast.Attribute) and isinstance(func.value, ast.Name) else None


def _called(call: ast.Call) -> str | None:
    func = call.func
    return func.attr if isinstance(func, ast.Attribute) else getattr(func, "id", None)


def _service_names(tree: ast.Module) -> set[str]:
    """The names a router module binds to service modules (from src.services import x, x as service)."""
    return {
        alias.asname or alias.name
        for node in ast.walk(tree)
        if isinstance(node, ast.ImportFrom) and node.module == "src.services"
        for alias in node.names
    } - NOT_SERVICES


def _carried(value: ast.AST, services: set[str], assigned: dict[str, str]) -> str | None:
    """The service call ("svc.fn") whose result a value carries: inside it, or through a name assigned from one."""
    for node in ast.walk(value):
        if isinstance(node, ast.Call) and _receiver(node) in services:
            return f"{_receiver(node)}.{_called(node)}"
        if isinstance(node, ast.Name) and node.id in assigned:
            return assigned[node.id]
    return None


def _is_route(fn: ast.AST) -> bool:
    return any(
        isinstance(d, ast.Call)
        and isinstance(d.func, ast.Attribute)
        and d.func.attr in ROUTE_METHODS
        and getattr(d.func.value, "id", "") == "router"
        for d in getattr(fn, "decorator_list", [])
    )


def _masks(fn: ast.AST, funcs: dict[str, ast.AST], seen: frozenset[str] = frozenset()) -> bool:
    """The function masks: it calls mask_hidden_players, or a local function that does."""
    for node in ast.walk(fn):
        if not isinstance(node, ast.Call):
            continue
        name = _called(node)
        if name == MASK:
            return True
        if name in funcs and name not in seen and _masks(funcs[name], funcs, seen | {name}):
            return True
    return False


def _unmasked_sibling_routes() -> list[str]:
    found = []
    for path in sorted(API.glob("*.py")):
        source = path.read_text(encoding="utf-8")
        if MASK not in source:
            continue
        tree = ast.parse(source)
        funcs: dict[str, ast.AST] = {n.name: n for n in tree.body if isinstance(n, ast.FunctionDef | ast.AsyncFunctionDef)}
        routes = {name: fn for name, fn in funcs.items() if _is_route(fn)}
        masked = {name for name, fn in routes.items() if _masks(fn, funcs)}
        sources = {
            _receiver(node) for name in masked for node in ast.walk(routes[name]) if isinstance(node, ast.Call)
        } & _service_names(tree)
        for name, fn in routes.items():
            if name in masked or (path.name, name) in OWN_GAME:
                continue
            assigned: dict[str, str] = {}
            for node in ast.walk(fn):
                if isinstance(node, ast.Assign) and (call := _carried(node.value, sources, {})):
                    assigned.update({t.id: call for t in node.targets if isinstance(t, ast.Name)})
            for node in ast.walk(fn):
                if (isinstance(node, ast.Return) and node.value is not None
                        and (call := _carried(node.value, sources, assigned))):
                    found.append(f"{path.name}:{fn.lineno} {name} returns {call}")
    return found


def test_a_route_masks_a_view_its_siblings_mask():
    assert _unmasked_sibling_routes() == []


def test_the_own_game_exceptions_still_exist():
    """A renamed or removed route must leave OWN_GAME too, or the list would excuse nothing and hide nothing."""
    for module, route in OWN_GAME:
        assert f"def {route}(" in (API / module).read_text(encoding="utf-8"), (module, route)
