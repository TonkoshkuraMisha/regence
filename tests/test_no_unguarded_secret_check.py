"""
Guard (cold audit, task 39.6): every check of an account's secret in src/api runs under the failed-attempt guard. The
attempt must be reserved BEFORE the slow check (FailedAttemptGuard); reading the counter first and recording a failure
after let 50 parallel guesses past a limit of 10, both at the sign-in and at the two-step endpoints. A check counts as
guarded when it sits in the body of `async with <guard>(...)`, or in a function that receives the reserved attempt as a
parameter annotated FailedAttemptGuard (its caller holds the guard).
"""

import ast
from pathlib import Path

API = Path(__file__).resolve().parent.parent / "src" / "api"
# The calls that test a secret: the password hash, and the second-step code checks of src/services/two_factor.py.
SECRET_CHECKS = {"check_password", "consume_code", "confirm_setup"}
SERVICE_SECRET_CHECKS = {("two_factor", "disable")}
# The context managers that reserve the attempt: the guard itself, its account factory and the 2FA module's wrapper.
GUARDS = {"FailedAttemptGuard", "account_attempt_guard", "_guard"}


def _name(func: ast.expr) -> str | None:
    return func.attr if isinstance(func, ast.Attribute) else getattr(func, "id", None)


def _is_secret_check(call: ast.Call) -> bool:
    if _name(call.func) in SECRET_CHECKS:
        return True
    func = call.func
    return isinstance(func, ast.Attribute) and (getattr(func.value, "id", None), func.attr) in SERVICE_SECRET_CHECKS


def _takes_attempt(func: ast.AsyncFunctionDef | ast.FunctionDef) -> bool:
    args = func.args.args + func.args.kwonlyargs
    return any(getattr(arg.annotation, "id", None) == "FailedAttemptGuard" for arg in args)


def _guarded_lines(func: ast.AST) -> set[int]:
    """The lines inside the body of an `async with` over one of the GUARDS."""
    lines: set[int] = set()
    for node in ast.walk(func):
        if isinstance(node, ast.AsyncWith) and any(
                isinstance(item.context_expr, ast.Call) and _name(item.context_expr.func) in GUARDS
                for item in node.items):
            for statement in node.body:
                lines.update(range(statement.lineno, (statement.end_lineno or statement.lineno) + 1))
    return lines


def _unguarded_checks(tree: ast.AST) -> list[int]:
    found = []
    for func in ast.walk(tree):
        if not isinstance(func, (ast.AsyncFunctionDef, ast.FunctionDef)) or _takes_attempt(func):
            continue
        guarded = _guarded_lines(func)
        found += [node.lineno for node in ast.walk(func)
                  if isinstance(node, ast.Call) and _is_secret_check(node) and node.lineno not in guarded]
    return sorted(set(found))


def test_every_secret_check_in_the_api_is_behind_the_attempt_guard():
    offenders = [
        f"{path.relative_to(API.parent.parent)}:{line}"
        for path in sorted(API.rglob("*.py"))
        for line in _unguarded_checks(ast.parse(path.read_text(encoding="utf-8")))
    ]
    assert offenders == [], f"secret checks outside FailedAttemptGuard: {offenders}"


def test_the_guard_catches_a_read_then_record_check():
    """The guard itself works: the pre-39.6 shape of the two-step endpoints is reported, the guarded one is not."""
    unguarded = ast.parse(
        "async def disable(db, user, payload):\n"
        "    await ensure_below_limit('login_failures', 'account:a', 10, 900, 'too_many_password_attempts')\n"
        "    if not await check_password(payload.password, user.hashed_password):\n"
        "        await record_attempt('login_failures', 'account:a', 900)\n"
        "    await two_factor.disable(db, user, payload.code)\n")
    assert _unguarded_checks(unguarded) == [3, 5]
    guarded = ast.parse(
        "async def disable(db, user, payload):\n"
        "    async with _guard(user) as attempt:\n"
        "        await _check_code(two_factor.disable(db, user, payload.code), attempt)\n")
    assert _unguarded_checks(guarded) == []
