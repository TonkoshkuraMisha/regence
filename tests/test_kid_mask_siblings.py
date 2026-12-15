"""
A route that answers with a service's view masks it like its sibling routes do (task 44.12, item 1; kid mode, task 44.5).
The escaped defect: GET /simuls/{id} and GET /teams/{id} hid a child the viewer may not see, while the write routes of the
same views - join, leave, start, finish, create - returned them unmasked and named the child.

The rule, read from the source of src/api: in a router module where some route passes a service module's result through
kid_mode.mask_hidden_players (directly or through a local helper), every other route that returns a call of that same
service module must mask too. A route that answers only about the viewer's own game or request - where the players
always see each other (correspondence: "the players always see their game") - is listed in OWN_GAME with its reason.
Modules that never mask are out of this rule's reach: their names were classified once (15.12.2026) as own data,
moderator-only or masked by the caller.
"""

import ast
from pathlib import Path

API = Path(__file__).resolve().parent.parent / "src" / "api"
MASK = "mask_hidden_players"
# Receivers that are not service modules: the masking itself, the session, the router, settings.
NOT_SERVICES = frozenset(("kid_mode", "db", "router", "settings"))
# (module, route function) -> why its unmasked answer names no stranger's child.
OWN_GAME: dict[tuple[str, str], str] = {
    ("correspondence.py", "book_vacation"): "the viewer's own vacation state",
    ("correspondence.py", "create_challenge"): "the opponent the viewer named; a hidden child is player_not_found",
    ("correspondence.py", "accept_challenge"): "the game the viewer has just started: players see their game",
    ("correspondence.py", "move"): "the viewer's own game",
    ("correspondence.py", "resign"): "the viewer's own game",
    ("correspondence.py", "offer_draw"): "the viewer's own game",
    ("correspondence.py", "decline_draw"): "the viewer's own game",
    ("arenas.py", "ready"): "the pairing: the opponent of the viewer's own game",
}
ROUTE_METHODS = frozenset(("get", "post", "put", "patch", "delete"))


def _receiver(call: ast.Call) -> str | None:
    """`svc` of a call `svc.fn(...)`, else None."""
    func = call.func
    return func.value.id if isinstance(func, ast.Attribute) and isinstance(func.value, ast.Name) else None


def _called(call: ast.Call) -> str | None:
    func = call.func
    return func.attr if isinstance(func, ast.Attribute) else getattr(func, "id", None)


def _is_route(fn: ast.AST) -> bool:
    return any(
        isinstance(d, ast.Call)
        and isinstance(d.func, ast.Attribute)
        and d.func.attr in ROUTE_METHODS
        and getattr(d.func.value, "id", "") == "router"
        for d in getattr(fn, "decorator_list", [])
    )


def _unmasked_sibling_routes() -> list[str]:
    found = []
    for path in sorted(API.glob("*.py")):
        source = path.read_text(encoding="utf-8")
        if MASK not in source:
            continue
        funcs = {n.name: n for n in ast.walk(ast.parse(source)) if isinstance(n, ast.FunctionDef | ast.AsyncFunctionDef)}

        def masks(fn: ast.AST, seen: tuple[str, ...] = (), funcs=funcs) -> bool:
            for node in ast.walk(fn):
                if not isinstance(node, ast.Call):
                    continue
                name = _called(node)
                if name == MASK:
                    return True
                if name in funcs and name not in seen and masks(funcs[name], (*seen, getattr(fn, "name", ""))):
                    return True
            return False

        masked_services = (
            {
                _receiver(node)
                for fn in funcs.values()
                if _is_route(fn) and masks(fn)
                for node in ast.walk(fn)
                if isinstance(node, ast.Call)
            }
            - NOT_SERVICES
            - {None}
        )
        for name, fn in funcs.items():
            if not _is_route(fn) or masks(fn) or (path.name, name) in OWN_GAME:
                continue
            for node in ast.walk(fn):
                if isinstance(node, ast.Return) and node.value is not None:
                    value = node.value.value if isinstance(node.value, ast.Await) else node.value
                    if isinstance(value, ast.Call) and _receiver(value) in masked_services:
                        found.append(f"{path.name}:{fn.lineno} {name} returns {_receiver(value)}.{_called(value)}")
    return found


def test_a_route_masks_a_view_its_siblings_mask():
    assert _unmasked_sibling_routes() == []


def test_the_own_game_exceptions_still_exist():
    """A renamed or removed route must leave OWN_GAME too, or the list would excuse nothing and hide nothing."""
    for module, route in OWN_GAME:
        assert f"def {route}(" in (API / module).read_text(encoding="utf-8"), (module, route)
