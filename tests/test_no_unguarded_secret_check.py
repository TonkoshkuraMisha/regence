"""
Guard (cold audit, task 39.6): every check of an account's secret runs under the failed-attempt guard and can mark the
attempt failed. The attempt must be reserved BEFORE the slow check (FailedAttemptGuard); reading the counter first and
recording a failure after let 50 parallel guesses past a limit of 10, both at the sign-in and at the two-step endpoints.

A check is guarded when it sits in the body of `async with <guard>(...) as attempt` and that body marks the attempt
(`attempt.failed()`) or hands it on to a helper; a helper receives it as a parameter annotated FailedAttemptGuard and must
in turn mark it or hand it on. A guard whose attempt is never marked failed gives every wrong guess back - unlimited
guessing with the limit in place - so it does not count. All of src/ is scanned except the modules that implement the
checks themselves (CHECK_MODULES): their callers are what must hold the guard.
"""

import ast
from pathlib import Path

SRC = Path(__file__).resolve().parent.parent / "src"
# The modules that define the secret checks (the hash, the second-step codes): their internals call each other.
CHECK_MODULES = {SRC / "core" / "security.py", SRC / "services" / "two_factor.py"}
# The calls that test a secret: the password hash, and the second-step code checks of src/services/two_factor.py.
SECRET_CHECKS = {"check_password", "consume_code", "confirm_setup"}
SERVICE_SECRET_CHECKS = {("two_factor", "disable")}
# The context managers that reserve the attempt: the guard itself and its account factory; `_guard` only as the
# two-step module's wrapper of that factory.
GUARDS = {"FailedAttemptGuard", "account_attempt_guard"}
MODULE_GUARDS = {SRC / "api" / "two_factor.py": {"_guard"}}


def _name(func: ast.expr) -> str | None:
    return func.attr if isinstance(func, ast.Attribute) else getattr(func, "id", None)


def _is_secret_check(call: ast.Call) -> bool:
    if _name(call.func) in SECRET_CHECKS:
        return True
    func = call.func
    return isinstance(func, ast.Attribute) and (getattr(func.value, "id", None), func.attr) in SERVICE_SECRET_CHECKS


def _attempt_param(func: ast.AsyncFunctionDef | ast.FunctionDef) -> str | None:
    """The name of the parameter annotated FailedAttemptGuard, if the function receives the reserved attempt."""
    for arg in func.args.args + func.args.kwonlyargs:
        if getattr(arg.annotation, "id", None) == "FailedAttemptGuard":
            return arg.arg
    return None


def _marks(nodes: list[ast.stmt], attempt: str) -> bool:
    """The statements call `<attempt>.failed()` or pass the attempt on to another call."""
    for statement in nodes:
        for node in ast.walk(statement):
            if not isinstance(node, ast.Call):
                continue
            func = node.func
            if isinstance(func, ast.Attribute) and func.attr == "failed" and getattr(func.value, "id", None) == attempt:
                return True
            if any(getattr(arg, "id", None) == attempt for arg in [*node.args, *(kw.value for kw in node.keywords)]):
                return True
    return False


def _statement_lines(nodes: list[ast.stmt]) -> set[int]:
    return {line for statement in nodes for line in range(statement.lineno, (statement.end_lineno or statement.lineno) + 1)}


def _guarded_lines(func: ast.AST, guards: set[str]) -> set[int]:
    """The lines inside the body of an `async with` over one of the guards whose attempt the body marks failed."""
    lines: set[int] = set()
    for node in ast.walk(func):
        if not isinstance(node, ast.AsyncWith):
            continue
        for item in node.items:
            if (isinstance(item.context_expr, ast.Call) and _name(item.context_expr.func) in guards
                    and isinstance(item.optional_vars, ast.Name) and _marks(node.body, item.optional_vars.id)):
                lines |= _statement_lines(node.body)
    return lines


def _unguarded_checks(tree: ast.AST, guards: set[str] = GUARDS) -> list[int]:
    found = []
    for func in ast.walk(tree):
        if not isinstance(func, (ast.AsyncFunctionDef, ast.FunctionDef)):
            continue
        attempt = _attempt_param(func)
        guarded = _statement_lines(func.body) if attempt and _marks(func.body, attempt) else _guarded_lines(func, guards)
        found += [node.lineno for node in ast.walk(func)
                  if isinstance(node, ast.Call) and _is_secret_check(node) and node.lineno not in guarded]
    return sorted(set(found))


def test_every_secret_check_is_behind_the_attempt_guard():
    offenders = [
        f"{path.relative_to(SRC.parent)}:{line}"
        for path in sorted(SRC.rglob("*.py")) if path not in CHECK_MODULES
        for line in _unguarded_checks(ast.parse(path.read_text(encoding="utf-8")), GUARDS | MODULE_GUARDS.get(path, set()))
    ]
    assert offenders == [], f"secret checks outside FailedAttemptGuard: {offenders}"


def test_the_guard_catches_a_read_then_record_check():
    """The pre-39.6 shape of the two-step endpoints is reported."""
    unguarded = ast.parse(
        "async def disable(db, user, payload):\n"
        "    await ensure_below_limit('login_failures', 'account:a', 10, 900, 'too_many_password_attempts')\n"
        "    if not await check_password(payload.password, user.hashed_password):\n"
        "        await record_attempt('login_failures', 'account:a', 900)\n"
        "    await two_factor.disable(db, user, payload.code)\n")
    assert _unguarded_checks(unguarded) == [3, 5]


def test_the_guard_catches_an_attempt_never_marked_failed():
    """A guard whose wrong guesses are all given back does not count, nor does a helper that drops the attempt."""
    never_failed = ast.parse(
        "async def login(form, user):\n"
        "    async with account_attempt_guard('account:a', 'account_login_locked') as attempt:\n"
        "        if not await check_password(form.password, user.hashed_password):\n"
        "            raise ApiError(401, 'login_failed')\n")
    assert _unguarded_checks(never_failed) == [3]
    dropped = ast.parse(
        "async def _check(user, password, attempt: FailedAttemptGuard):\n"
        "    return await check_password(password, user.hashed_password)\n")
    assert _unguarded_checks(dropped) == [2]


def test_the_guard_accepts_a_marked_or_handed_on_attempt():
    guarded = ast.parse(
        "async def disable(db, user, payload):\n"
        "    async with account_attempt_guard('account:a', 'too_many_password_attempts') as attempt:\n"
        "        await _check_code(two_factor.disable(db, user, payload.code), attempt)\n"
        "async def _check(user, password, attempt: FailedAttemptGuard):\n"
        "    if not await check_password(password, user.hashed_password):\n"
        "        attempt.failed()\n")
    assert _unguarded_checks(guarded) == []
