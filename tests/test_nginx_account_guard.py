# --- FILE: tests/test_nginx_account_guard.py ---
"""
Login protection must not disappear when the API's limiter store is down (standard section 10, gate G-9): nginx
limits the password and account endpoints per address in front of every API process (zone account_guard). This guard
reads the shipped config: the zone exists, and its location covers every such endpoint - and only them.
"""

import re
from pathlib import Path

FRONTEND = Path(__file__).resolve().parent.parent / "frontend"
GUARDED = ("/api/v1/auth/login", "/api/v1/auth/register", "/api/v1/auth/restore", "/api/v1/auth/change-password",
           "/api/v1/auth/oauth/google/signup", "/api/v1/account/password-reset", "/api/v1/account/password-reset/confirm")
NOT_GUARDED = ("/api/v1/auth/refresh", "/api/v1/profile/me", "/api/v1/auth/login/extra")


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
