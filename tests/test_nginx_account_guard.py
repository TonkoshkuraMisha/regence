# --- FILE: tests/test_nginx_account_guard.py ---
"""
Login protection must not disappear when the API's limiter store is down (standard section 10, gate G-9): nginx
limits the password and account endpoints per address in front of every API process (zone account_guard). This guard
reads the shipped config: the zone exists, and its location covers every such endpoint - and only them. Task 51.10
added every other route that checks a password or a code (account deletion, the e-mail, kid mode, two-step sign-in).
"""

import re
from pathlib import Path

FRONTEND = Path(__file__).resolve().parent.parent / "frontend"
GUARDED = ("/api/v1/auth/login", "/api/v1/auth/register", "/api/v1/auth/restore", "/api/v1/auth/change-password",
           "/api/v1/auth/oauth/google/signup", "/api/v1/auth/oauth/lichess/signup", "/api/v1/auth/oauth/lichess/link",
           "/api/v1/account/password-reset", "/api/v1/account/password-reset/confirm",
           "/api/v1/account/delete", "/api/v1/account/email", "/api/v1/account/email/remove", "/api/v1/account/kid-mode",
           "/api/v1/auth/2fa/setup", "/api/v1/auth/2fa/enable", "/api/v1/auth/2fa/disable")
# Reads and token links stay out: a settings page polls the 2FA status, and a limit there would only slow players.
NOT_GUARDED = ("/api/v1/auth/refresh", "/api/v1/profile/me", "/api/v1/auth/login/extra", "/api/v1/auth/2fa",
               "/api/v1/account/export", "/api/v1/account/email/verify", "/api/v1/account/delete/extra")


def _guarded_location() -> re.Pattern:
    text = (FRONTEND / "nginx_locations.inc").read_text(encoding="utf-8")
    blocks = re.findall(r"location ~ (\S+) \{([^}]*)\}", text)
    patterns = [pattern for pattern, body in blocks if "limit_req zone=account_guard" in body]
    assert len(patterns) == 1, "exactly one location applies the account_guard zone"
    return re.compile(patterns[0])


def test_the_zone_is_defined():
    assert re.search(r"limit_req_zone \$binary_remote_addr zone=account_guard:\S+ rate=\d+r/m;",
                     (FRONTEND / "nginx.conf").read_text(encoding="utf-8"))


def test_every_password_endpoint_is_limited_by_nginx():
    location = _guarded_location()
    assert [path for path in GUARDED if not location.match(path)] == []
    assert [path for path in NOT_GUARDED if location.match(path)] == []


# The helpers a route calls to check a password or a code (src/api/account.py, src/api/two_factor.py).
_SECRET_CHECKS = re.compile(r"\b(_check_password|_check_secret|check_account_owner|_check_code|verify_password)\(")


def test_a_new_route_that_checks_a_password_is_under_the_guard_too():
    """
    Task 51.10: account deletion, the e-mail, kid mode and two-step sign-in checked passwords and codes without the
    nginx layer. Every route of src/api whose handler calls a password or code check must match the location.
    """
    import ast

    location = _guarded_location()
    checked: list[str] = []
    for module in sorted((FRONTEND.parent / "src" / "api").glob("*.py")):
        source = module.read_text(encoding="utf-8")
        prefix = re.search(r'APIRouter\(prefix="([^"]*)"', source)
        for node in ast.walk(ast.parse(source)):
            if not isinstance(node, ast.AsyncFunctionDef | ast.FunctionDef):
                continue
            if not _SECRET_CHECKS.search(ast.get_source_segment(source, node) or ""):
                continue
            for decorator in node.decorator_list:
                if (isinstance(decorator, ast.Call) and isinstance(decorator.func, ast.Attribute)
                        and decorator.func.attr in {"post", "put", "patch", "delete"} and decorator.args
                        and isinstance(decorator.args[0], ast.Constant)):
                    checked.append(f"/api/v1{prefix.group(1) if prefix else ''}{decorator.args[0].value}")
    assert len(checked) >= 6, checked          # the scan found the known routes, so an empty pass cannot hide a gap
    assert [path for path in checked if not location.match(path)] == []
