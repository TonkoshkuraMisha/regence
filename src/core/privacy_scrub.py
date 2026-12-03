"""
Personal data out of error reports and logs (GDPR, task 41.12, before launch).

Sentry had only send_default_pii=False: an exception message, a breadcrumb or a log line could still carry an e-mail
address, a client IP, a token from a link (password reset, e-mail confirmation, guardian consent) or a bearer token.
Here is one set of rules for both channels:

* scrub_text masks inside any text: e-mail addresses (j***@example.org), IPv4 addresses (the last octet: 203.0.113.x),
  IPv6 addresses (the first two groups kept), JWTs and bearer tokens, and the value of token-like URL parameters.
* scrub_event is Sentry's before_send / before_send_transaction (src/core/observability.py): it drops the request body,
  cookies and auth headers, keeps of the user only the numeric id (a deleted account leaves no name, address or IP in
  new events), and runs scrub_text over every string of the event.
* The log formatters (src/core/logging_setup.py) pass every finished line - message, context, extra fields and the
  stack of an exception - through scrub_text.

Kept on purpose: numeric ids (user_id, game_id) and request ids - they link a report to the log and are not personal on
their own. The client has the same rules for its own Sentry events (frontend/src/services/sentryScrub.ts).
"""

from __future__ import annotations

import ipaddress
import re
from typing import Any

# A shortened e-mail keeps the first letter and the domain: enough to tell two addresses apart in a report.
EMAIL = re.compile(r"\b([A-Za-z0-9])[A-Za-z0-9._%+-]*@([A-Za-z0-9.-]+\.[A-Za-z]{2,})\b")
IPV4 = re.compile(r"\b(\d{1,3}\.\d{1,3}\.\d{1,3})\.\d{1,3}\b")
# A run of hex digits and colons that may be an IPv6 address; it is masked only if ipaddress accepts it (so a time like
# 12:30:45 stays), keeping the first two groups.
IPV6_CANDIDATE = re.compile(r"(?<![\w:.])[0-9A-Fa-f]{0,4}(?::[0-9A-Fa-f]{0,4}){2,7}(?![\w:])")
JWT = re.compile(r"\beyJ[A-Za-z0-9_-]{5,}\.[A-Za-z0-9_-]{5,}\.[A-Za-z0-9_-]{5,}\b")
BEARER = re.compile(r"(?i)\b(bearer)\s+[A-Za-z0-9._~+/=-]{8,}")
# token=..., code=..., secret=... in a link or a form: the value goes.
SECRET_PARAM = re.compile(r"(?i)\b(token|code|secret|password|key|signature|sig)=([^&\s\"']+)")
# Request parts that carry secrets or bodies as a whole.
DROPPED_HEADERS = frozenset({"authorization", "cookie", "set-cookie", "x-csrf-token", "x-forwarded-for", "x-real-ip",
                             "cf-connecting-ip"})
MASK = "[masked]"


def scrub_text(text: str) -> str:
    """The text with e-mail addresses, IPs, tokens and secret URL parameters masked."""
    text = JWT.sub(MASK, text)
    text = BEARER.sub(lambda m: f"{m.group(1)} {MASK}", text)
    text = SECRET_PARAM.sub(lambda m: f"{m.group(1)}={MASK}", text)
    text = EMAIL.sub(lambda m: f"{m.group(1)}***@{m.group(2)}", text)
    text = IPV4.sub(lambda m: f"{m.group(1)}.x", text)
    return IPV6_CANDIDATE.sub(_mask_ipv6, text)


def _mask_ipv6(match: re.Match[str]) -> str:
    candidate = match.group(0)
    try:
        address = ipaddress.IPv6Address(candidate)
    except ValueError:
        return candidate
    return ":".join(address.exploded.split(":")[:2]) + ":x"


def _scrub(value: Any) -> Any:
    if isinstance(value, str):
        return scrub_text(value)
    if isinstance(value, dict):
        return {key: _scrub(item) for key, item in value.items()}
    if isinstance(value, list | tuple):
        return [_scrub(item) for item in value]
    return value


def scrub_event(event: dict[str, Any], hint: dict[str, Any] | None = None) -> dict[str, Any]:
    """
    Sentry's before_send: the request without body, cookies and secret headers, the user reduced to the numeric id, and
    every string masked by scrub_text.
    """
    request = event.get("request")
    if isinstance(request, dict):
        request.pop("data", None)
        request.pop("cookies", None)
        headers = request.get("headers")
        if isinstance(headers, dict):
            request["headers"] = {k: v for k, v in headers.items() if k.lower() not in DROPPED_HEADERS}
        request.pop("env", None)  # REMOTE_ADDR and the like
    user = event.get("user")
    if isinstance(user, dict):
        event["user"] = {"id": user["id"]} if "id" in user else {}
    return _scrub(event)
