"""
Guard (cold audit 04.12.2026, task 39.21): every path that sets a guardian code is known and answers for the account's
address. The guardian's letters (a forgotten code, club consent) go to users.email; an address bound before the code
existed may be the child's own, and a child who receives the "forgot the guardian code" letter turns kid mode off. So a
new place that sets a code must decide what happens to that address - this test fails until it is added to
GUARDIAN_CODE_PATHS with its reason.
"""

import ast
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "src"
# The owner's scripts set codes too (scripts/reset_guardian_code.py).
SCANNED = (SRC, ROOT / "scripts")
# Where the code is set, and why the address there is the guardian's (or none).
GUARDIAN_CODE_PATHS = {
    # The first code on an existing account: email_links.forget_unguarded_address forgets the address bound before it.
    ("src/api/account.py", "set_kid_mode"): "forget_unguarded_address",
    # Sign-up under 16: no child's address is recorded (task 39.2: a Google address is dropped, a password sign-up
    # confirms its address later by a link, which on such an account needs the guardian code).
    ("src/services/registration.py", "create_account"): None,
    # A new code from the guardian's link: a code already existed, and the link went to the guardian's bound address.
    ("src/services/email_links.py", "confirm_guardian_code"): None,
    # The owner's reset of a forgotten code (task 39.21): a code already existed; the address is left as it is.
    ("scripts/reset_guardian_code.py", "main"): None,
}
# The calls that set users.kid_guardian_hash (src/services/kid_mode.py is the only module that writes it).
SETTERS = {"enable", "set_guardian_code"}


def _calls_by_function(tree: ast.AST):
    for func in ast.walk(tree):
        if isinstance(func, (ast.FunctionDef, ast.AsyncFunctionDef)):
            names = {node.func.attr for node in ast.walk(func)
                     if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                     and getattr(node.func.value, "id", None) == "kid_mode"}
            names |= {node.func.attr for node in ast.walk(func)
                      if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                      and getattr(node.func.value, "id", None) == "email_links"}
            yield func.name, names


def test_every_path_that_sets_a_guardian_code_is_known():
    found = {}
    for path in sorted(p for folder in SCANNED for p in folder.rglob("*.py")):
        relative = path.relative_to(ROOT).as_posix()
        for name, calls in _calls_by_function(ast.parse(path.read_text(encoding="utf-8"))):
            if calls & SETTERS:
                found[(relative, name)] = calls
    assert set(found) == set(GUARDIAN_CODE_PATHS), "a new path sets a guardian code: decide what happens to the address"
    for key, required in GUARDIAN_CODE_PATHS.items():
        if required:
            assert required in found[key], f"{key} sets a guardian code without {required}"


def test_only_the_kid_mode_service_writes_the_guardian_code():
    writers = []
    for path in sorted(SRC.rglob("*.py")):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            targets = node.targets if isinstance(node, ast.Assign) else [node.target] if isinstance(
                node, (ast.AnnAssign, ast.AugAssign)) else []
            if any(isinstance(target, ast.Attribute) and target.attr == "kid_guardian_hash" for target in targets):
                writers.append(path.relative_to(SRC).as_posix())
    assert set(writers) <= {"services/kid_mode.py", "services/account.py"}, writers
