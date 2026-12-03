"""
Task 41.12 (GDPR before launch): personal data out of error reports and logs - the rules of src/core/privacy_scrub.py,
the Sentry hook wired in src/core/observability.py and the log formatters of src/core/logging_setup.py.
"""

import io
import json
import logging

import pytest

from src.core import logging_setup
from src.core import observability as obs
from src.core.config import settings
from src.core.privacy_scrub import MASK, scrub_event, scrub_text


@pytest.mark.parametrize(("raw", "masked"), [
    ("mail to john.doe@example.org now", "mail to j***@example.org now"),
    ("from 203.0.113.42 again", "from 203.0.113.x again"),
    ("from 2001:db8:85a3::8a2e:370:7334", "from 2001:0db8:x"),
    ("Authorization: Bearer abcdefghijklmnop", f"Authorization: Bearer {MASK}"),
    ("GET /reset?token=Zx9_aB3&lang=uk", f"GET /reset?token={MASK}&lang=uk"),
    ("jwt eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxIn0.c2lnbmF0dXJl here", f"jwt {MASK} here"),
])
def test_personal_data_is_masked_in_text(raw, masked):
    assert scrub_text(raw) == masked


@pytest.mark.parametrize("plain", ["at 12:30:45 game 1234 move e2e4", "request_id=ab12cd34ef56", "user_id=17 rating 1500"])
def test_ordinary_text_stays(plain):
    assert scrub_text(plain) == plain


def test_masking_twice_changes_nothing():
    once = scrub_text("a.b@example.org 198.51.100.7 token=xyz")
    assert scrub_text(once) == once


def test_a_sentry_event_keeps_only_the_user_id_and_no_request_secrets():
    """A deleted account leaves no name, address or IP in new events; bodies, cookies and auth headers never go out."""
    event = {
        "user": {"id": 17, "username": "deleted_player", "email": "x@example.org", "ip_address": "203.0.113.9"},
        "request": {"url": "https://regence.app/verify?token=secret123", "data": {"password": "p"},
                    "cookies": {"refresh": "r"}, "env": {"REMOTE_ADDR": "203.0.113.9"},
                    "headers": {"Authorization": "Bearer abcdefghijkl", "Cookie": "a=b", "User-Agent": "UA",
                                "X-Forwarded-For": "203.0.113.9"}},
        "exception": {"values": [{"type": "ValueError", "value": "no user anna@example.org from 198.51.100.4"}]},
        "breadcrumbs": {"values": [{"message": "sent mail to anna@example.org"}]},
    }
    clean = scrub_event(event, {})
    assert clean["user"] == {"id": 17}
    assert clean["request"] == {"url": f"https://regence.app/verify?token={MASK}", "headers": {"User-Agent": "UA"}}
    assert clean["exception"]["values"][0]["value"] == "no user a***@example.org from 198.51.100.x"
    assert clean["breadcrumbs"]["values"][0]["message"] == "sent mail to a***@example.org"
    assert "example.org" not in json.dumps(clean).replace("a***@example.org", "")


def test_sentry_is_started_with_the_scrubbing_hooks(monkeypatch):
    import sentry_sdk

    calls: list[dict] = []
    monkeypatch.setattr(sentry_sdk, "init", lambda **kwargs: calls.append(kwargs))
    monkeypatch.setattr(sentry_sdk, "set_tag", lambda *args: None)
    monkeypatch.setattr(settings, "SENTRY_DSN", "https://key@sentry.example/1")
    assert obs.init_sentry("api") is True
    hook = calls[0]["before_send"]
    assert calls[0]["before_send_transaction"] is hook
    assert hook({"user": {"id": 3, "email": "x@example.org"}}, {}) == {"user": {"id": 3}}


@pytest.mark.parametrize("formatter", [logging_setup.JsonFormatter("api"), logging_setup.TextFormatter()])
def test_log_lines_go_out_masked_with_the_stack(formatter):
    stream = io.StringIO()
    handler = logging.StreamHandler(stream)
    handler.setFormatter(formatter)
    log = logging.getLogger("test.privacy_scrub")
    log.addHandler(handler)
    log.propagate = False
    try:
        try:
            raise RuntimeError("cannot mail bob@example.org")
        except RuntimeError:
            log.exception("reset for %s from %s", "bob@example.org", "203.0.113.50", extra={"note": "token=abc123"})
    finally:
        log.removeHandler(handler)
    line = stream.getvalue()
    assert "bob@example.org" not in line and "203.0.113.50" not in line and "abc123" not in line
    assert "b***@example.org" in line and "203.0.113.x" in line
