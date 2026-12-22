"""
Guard of task 39.117 (cold audit 22.12.2026): a change of a player's sign-in secrets - the password hash or the
confirmed address - unlinks Google, or names why it does not. A Google account linked through the address outlived a
password change, a reset and the owner taking the address back; a new writer of either secret would bring that back
unseen.

The test finds every function in src/ that writes `hashed_password` or `email` of a loaded row (an attribute
assignment, or `.values(...)` of an UPDATE) and every caller of `auth_sessions.write_password`. Each must be listed
below; one marked UNLINKS must call `google_oauth.forget_identities`. A new account (`User(...)`) changes nothing.
"""

import ast
from pathlib import Path

SRC = Path(__file__).resolve().parent.parent / "src"
SECRETS = {"hashed_password", "email"}
UNLINKS = "unlinks Google"
NESTED = (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)

WRITERS = {
    "services/email_links.py::confirm_verification": UNLINKS,
    "services/email_links.py::remove_address": UNLINKS,
    "services/email_links.py::confirm_reset": UNLINKS,
    "services/email_links.py::forget_unguarded_address":
        "a guardian code was just set: as on every guardian-code account, Google stays - a child made with Google "
        "knows no password and would keep no way in",
    "services/account.py::anonymise": "the account is closed; its identities are deleted with SOCIAL_TABLES",
    "services/auth_sessions.py::write_password": "writes the hash for its callers, listed in PASSWORD_CALLERS",
}
PASSWORD_CALLERS = {
    "api/auth.py::change_password": UNLINKS,
    "api/auth.py::_check_login": "a rehash of the same password at sign-in (a stronger cost), not a change",
}


def _own_nodes(function: ast.AST):
    """The nodes of a function without those of the functions and classes defined inside it."""
    stack = [node for node in function.body if not isinstance(node, NESTED)]
    while stack:
        node = stack.pop()
        yield node
        stack.extend(child for child in ast.iter_child_nodes(node) if not isinstance(child, NESTED))


def _writes_a_secret(node: ast.AST) -> bool:
    if isinstance(node, (ast.Assign, ast.AnnAssign, ast.AugAssign)):
        targets = node.targets if isinstance(node, ast.Assign) else [node.target]
        return any(isinstance(target, ast.Attribute) and target.attr in SECRETS for target in targets)
    return (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "values"
            and any(keyword.arg in SECRETS for keyword in node.keywords))


def _calls(node: ast.AST, name: str) -> bool:
    return isinstance(node, ast.Call) and getattr(node.func, "attr", getattr(node.func, "id", None)) == name


def _scan() -> tuple[dict[str, bool], dict[str, bool]]:
    """{function: whether it calls forget_identities} for the writers and for the callers of write_password."""
    writers: dict[str, bool] = {}
    callers: dict[str, bool] = {}
    for path in sorted(SRC.rglob("*.py")):
        for function in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if not isinstance(function, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            nodes = list(_own_nodes(function))
            name = f"{path.relative_to(SRC).as_posix()}::{function.name}"
            unlinks = any(_calls(node, "forget_identities") for node in nodes)
            if any(_writes_a_secret(node) for node in nodes):
                writers[name] = unlinks
            if any(_calls(node, "write_password") for node in nodes):
                callers[name] = unlinks
    return writers, callers


def test_every_change_of_the_sign_in_secrets_unlinks_google_or_says_why_not():
    writers, callers = _scan()
    for found, listed, what in ((writers, WRITERS, "WRITERS"), (callers, PASSWORD_CALLERS, "PASSWORD_CALLERS")):
        assert set(found) == set(listed), (
            f"the writers of a password hash or an address changed - list each in {what} of this guard: does it unlink "
            f"Google (forget_identities, task 39.117), or why not? new: {sorted(set(found) - set(listed))}, "
            f"gone: {sorted(set(listed) - set(found))}")
        forgetful = sorted(name for name, reason in listed.items() if reason == UNLINKS and not found[name])
        assert not forgetful, f"listed as unlinking Google but no forget_identities call: {forgetful}"
