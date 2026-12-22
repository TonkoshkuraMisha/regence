"""
Guard (task 39.119, cold audit 22.12; bug class "a protection missing on one of the channels"): every route that
commits a new account (calls registration.finish) also takes the shared after-sign-up step, src/api/signup.py
review_new_account. The Google sign-up skipped the ban evasion review while the password registration had it. Source:
every module under src/api/.
"""

import ast
from pathlib import Path

API = Path(__file__).resolve().parent.parent / "src" / "api"


def _calls(function: ast.AST) -> set[str]:
    """The names of the attributes and functions a function calls: `registration.finish(...)` gives "finish"."""
    names = set()
    for node in ast.walk(function):
        if isinstance(node, ast.Call):
            if isinstance(node.func, ast.Attribute):
                names.add(node.func.attr)
            elif isinstance(node.func, ast.Name):
                names.add(node.func.id)
    return names


def test_every_sign_up_route_reviews_the_new_account():
    signups, missing = [], []
    for path in sorted(API.glob("*.py")):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.AsyncFunctionDef) and "finish" in _calls(node) and any(
                    isinstance(c, ast.Call) and isinstance(c.func, ast.Attribute) and c.func.attr == "finish"
                    and isinstance(c.func.value, ast.Name) and c.func.value.id == "registration"
                    for c in ast.walk(node)):
                signups.append(f"{path.name}:{node.name}")
                if "review_new_account" not in _calls(node):
                    missing.append(f"{path.name}:{node.name}")
    assert len(signups) >= 2, signups  # the password registration and the Google sign-up at least
    assert missing == [], "call signup.review_new_account after registration.finish in: " + ", ".join(missing)
