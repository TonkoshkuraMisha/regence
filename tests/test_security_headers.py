# --- FILE: tests/test_security_headers.py ---
"""
Task 36.12 (standard: security headers, CSP reports): the nginx header file sends the isolation headers and a CSP that
upgrades stray http:// addresses and reports violations; HSTS lasts a year; the report endpoint keeps only the directive
and the source without query strings and always answers 204.
"""

import json
import logging
from pathlib import Path

from src.api import client_errors

FRONTEND = Path(__file__).resolve().parent.parent / "frontend"


def test_the_header_file_isolates_the_site_and_reports_violations():
    headers = (FRONTEND / "security_headers.inc").read_text(encoding="utf-8")
    assert 'Cross-Origin-Opener-Policy "same-origin"' in headers
    assert 'Cross-Origin-Resource-Policy "same-origin"' in headers
    csp = next(line for line in headers.splitlines() if line.startswith("add_header Content-Security-Policy"))
    assert "upgrade-insecure-requests" in csp and "report-uri /api/v1/csp-report" in csp
    # Scripts only from the site itself and Cloudflare Turnstile (the sign-up's bot check, task 41.2), never inline.
    assert "frame-ancestors 'none'" in csp and "script-src 'self' https://challenges.cloudflare.com;" in csp
    script_src = csp.split("script-src")[1].split(";")[0]
    assert "frame-src https://challenges.cloudflare.com;" in csp and "'unsafe-inline'" not in script_src


def test_hsts_lasts_a_year_without_preload():
    nginx = (FRONTEND / "nginx.conf").read_text(encoding="utf-8")
    assert '"max-age=31536000; includeSubDomains"' in nginx
    # preload is the owner's decision (a listed domain cannot leave the browsers' list quickly).
    assert not any("preload" in line for line in nginx.splitlines() if "max-age" in line)


def test_a_report_keeps_the_directive_and_the_source_without_queries():
    body = json.dumps({"csp-report": {
        "violated-directive": "script-src 'self'", "blocked-uri": "https://evil.example/x.js?user=alice",
        "document-uri": "https://regence.club/profile/alice?tab=games#top", "line-number": 12,
        "original-policy": "default-src 'self'...",
    }}).encode()
    assert client_errors.csp_violation(body) == {
        "violated-directive": "script-src 'self'", "blocked-uri": "https://evil.example/x.js",
        "document-uri": "https://regence.club/profile/alice", "line-number": 12}
    assert client_errors.csp_violation(b"not json") is None
    assert client_errors.csp_violation(b'{"other": 1}') is None
    assert client_errors.csp_violation(b"x" * (client_errors.CSP_REPORT_MAX_BYTES + 1)) is None


def test_the_browser_report_is_logged_and_answered_204(client, caplog):
    body = json.dumps({"csp-report": {"violated-directive": "img-src 'self'", "blocked-uri": "https://cdn.example/a.png"}})
    with caplog.at_level(logging.WARNING, logger="regence.client"):
        response = client.post("/api/v1/csp-report", content=body, headers={"Content-Type": "application/csp-report"})
    assert response.status_code == 204
    record = next(r for r in caplog.records if r.getMessage() == "csp_violation")
    assert record.csp == {"violated-directive": "img-src 'self'", "blocked-uri": "https://cdn.example/a.png"}
    assert client.post("/api/v1/csp-report", content=b"garbage").status_code == 204
