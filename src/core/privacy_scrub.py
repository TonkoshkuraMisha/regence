"""
Personal data out of error reports and logs (GDPR, task 41.12, before launch).

Sentry had only send_default_pii=False: an exception message, a breadcrumb or a log line could still carry an e-mail
address, a client IP, a token from a link (password reset, e-mail confirmation, guardian consent) or a bearer token.
Here is one set of rules for both channels:

* scrub_text masks inside any text: e-mail addresses, also URL-encoded (j***@example.org), IPv4 addresses (the last
  octet: 203.0.113.x), IPv6 addresses (the first two groups kept), JWTs and bearer tokens, and the value of secret-like
  parameters in links, forms and cookies (token=, refresh_token=, password=, "token": "...").
* scrub_value walks dicts and lists: every string is masked, and the value under a secret-like key goes whole.
* scrub_event is Sentry's before_send / before_send_transaction (src/core/observability.py): it drops the request body,
  cookies and auth and IP headers (a dict or a list of pairs), keeps of the user only the numeric id (a deleted account
  leaves no name, address or IP in new events), and masks the rest with scrub_value.
* The log formatters (src/core/logging_setup.py) mask the message, context, extra fields and the stack of an exception
  before writing the line (the JSON line stays valid JSON).

Cost: every pattern is linear in the text (bounded repeats around "@"; a review measured the first version quadratic
on long lines); texts above MAX_TEXT are cut before masking, since a log line or an event that long is itself a defect.

* A player's name in an address (task 49.3): the paths that carry one - the profile, a conversation, a block, a feed,
  a club member or consent, on the page and in the API - keep the path and lose the name (/profile/[name]), so no
  error report names a player, a child included.

Kept on purpose: numeric ids (user_id, game_id) and request ids - they link a report to the log and are not personal on
their own. The page masks its own Sentry events by the same rules (frontend/src/services/sentryScrub.ts).
"""

from __future__ import annotations

import ipaddress
import re
from typing import Any

# The longest text masked whole; the rest is cut off with a marker (bounds the CPU of one log call or event).
MAX_TEXT = 32 * 1024
# A shortened e-mail keeps the first letter and the domain: enough to tell two addresses apart in a report. The repeats
# are bounded (RFC 5321: 64 for the local part), so a long run without "@" costs linear time.
EMAIL = re.compile(r"\b([A-Za-z0-9])[A-Za-z0-9._%+-]{0,63}(?:@|%40)((?:[A-Za-z0-9-]{1,63}\.){1,8}[A-Za-z]{2,24})\b")
IPV4 = re.compile(r"\b(\d{1,3}\.\d{1,3}\.\d{1,3})\.\d{1,3}\b")
# A run of hex digits and colons that may be an IPv6 address; it is masked only if ipaddress accepts it (so a time like
# 12:30:45 stays), keeping the first two groups.
IPV6_CANDIDATE = re.compile(r"(?<![\w:.])[0-9A-Fa-f]{0,4}(?::[0-9A-Fa-f]{0,4}){2,7}(?![\w:])")
JWT = re.compile(r"\beyJ[A-Za-z0-9_-]{5,}\.[A-Za-z0-9_-]{5,}\.[A-Za-z0-9_-]{5,}\b")
# A player's name after a path that carries one (task 49.3): /profile/<name> (not its own routes me, games, leaderboard,
# matchmaking), /messages/with|block/<name>, the page's /messages/<name>, /feed/user/<name>, a club's
# /members/<name> and /consents/<name>. The same rule is in frontend/src/services/sentryScrub.ts.
NAME_IN_PATH = re.compile(
    r"(/(?:profile/(?!(?:me|games|leaderboard|matchmaking)(?:[/?#\s\"']|$))|messages/(?:with/|block/)?"
    r"(?!(?:with|block|unread|settings)(?:[/?#\s\"']|$))|feed/user/|members/|consents/))[^/?#\s\"']+")
NAME_MASK = "[name]"
BEARER = re.compile(r"(?i)\b(bearer)\s+[A-Za-z0-9._~+/=-]{8,}")
# A secret-like name: anything ending in token, secret or password (refresh_token, csrf-token), or one of the short
# link parameters. Shared by the text pattern and by the dict keys of scrub_value.
SECRET_NAME = r"[\w-]{0,40}(?:token|secret|password|passwd)|code|key|signature|sig|api_key"
# name=value in a link, form or cookie, and "name": "value" in JSON text: the value goes.
SECRET_PARAM = re.compile(rf"(?i)\b({SECRET_NAME})(=|\"?\s*:\s*\")([^&\s\"',;\\]+)")
SECRET_KEY = re.compile(rf"(?i)^(?:{SECRET_NAME})$")
# Request parts that carry secrets or bodies as a whole.
DROPPED_HEADERS = frozenset({"authorization", "cookie", "set-cookie", "x-csrf-token", "x-forwarded-for", "x-real-ip",
                             "cf-connecting-ip"})
MASK = "[masked]"


def scrub_text(text: str) -> str:
    """The text with e-mail addresses, IPs, tokens and secret parameters masked."""
    if len(text) > MAX_TEXT:
        text = text[:MAX_TEXT] + "...[cut]"
    text = JWT.sub(MASK, text)
    text = NAME_IN_PATH.sub(lambda m: m.group(1) + NAME_MASK, text)
    text = BEARER.sub(lambda m: f"{m.group(1)} {MASK}", text)
    text = SECRET_PARAM.sub(lambda m: f"{m.group(1)}{m.group(2)}{MASK}", text)
    text = EMAIL.sub(lambda m: f"{m.group(1)}***@{m.group(2)}", text)
    text = IPV4.sub(lambda m: f"{m.group(1)}.x", text)
    return IPV6_CANDIDATE.sub(_mask_ipv6, text)


def _mask_ipv6(match: re.Match[str]) -> str:
    candidate = match.group(0)
    try:
        address = ipaddress.IPv6Address(candidate)
    except ValueError:
        return candidate
    if address.is_loopback or address.is_unspecified:  # ::1 and :: are not anyone's address
        return candidate
    return ":".join(address.exploded.split(":")[:2]) + ":x"


def scrub_value(value: Any) -> Any:
    """Every string inside (dicts and lists walked) masked; the value under a secret-like key replaced whole."""
    if isinstance(value, str):
        return scrub_text(value)
    if isinstance(value, dict):
        return {key: MASK if isinstance(key, str) and SECRET_KEY.match(key) and value[key] not in (None, "")
                else scrub_value(item) for key, item in value.items()}
    if isinstance(value, list | tuple):
        return [scrub_value(item) for item in value]
    return value


def _keep_header(name: Any) -> bool:
    return not (isinstance(name, str) and name.lower() in DROPPED_HEADERS)


def scrub_event(event: dict[str, Any], hint: dict[str, Any] | None = None) -> dict[str, Any]:
    """
    Sentry's before_send: the request without body, cookies, env and secret headers (a dict or a list of pairs), the
    user reduced to the numeric id, and everything else masked by scrub_value.
    """
    request = event.get("request")
    if isinstance(request, dict):
        for part in ("data", "cookies", "env"):  # env: REMOTE_ADDR and the like
            request.pop(part, None)
        headers = request.get("headers")
        if isinstance(headers, dict):
            request["headers"] = {k: v for k, v in headers.items() if _keep_header(k)}
        elif isinstance(headers, list | tuple):
            request["headers"] = [pair for pair in headers
                                  if not (isinstance(pair, list | tuple) and pair and not _keep_header(pair[0]))]
    user = event.get("user")
    if isinstance(user, dict):
        event["user"] = {"id": user["id"]} if "id" in user else {}
    scrubbed: dict[str, Any] = scrub_value(event)
    return scrubbed
