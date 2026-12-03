"""
Bot protection of the sign-up (task 41.2, owner decision P3 of 03.12.2026): Cloudflare Turnstile.

Before only RATE_LIMIT_REGISTER_PER_IP (5 an hour per address) stood in front of mass accounts that fill the feed and
the direct messages and eat the Stockfish limits. With TURNSTILE_SITE_KEY and TURNSTILE_SECRET_KEY set, the sign-up
form shows the Turnstile widget (frontend/src/components/auth/TurnstileWidget.tsx, the site key comes with
GET /beta/config), and POST /auth/register passes only with a token Cloudflare confirms (verify; the siteverify API).
Both keys empty - off (development, tests). A network failure towards Cloudflare refuses the sign-up (captcha_failed):
an open door during an outage would be the bot operator's best moment. The Google sign-up is not affected: Google
already checks the person.

Privacy: Turnstile sees the visitor's IP and browser signals (the privacy policy names it; owner item 1.5).
"""

from __future__ import annotations

import logging

import httpx

from src.core.config import settings

logger = logging.getLogger(__name__)

SITEVERIFY_URL = "https://challenges.cloudflare.com/turnstile/v0/siteverify"
# How long the sign-up waits for Cloudflare's answer, seconds.
VERIFY_TIMEOUT_S = 5.0


def enabled() -> bool:
    """Whether the sign-up asks for the Turnstile check on this installation (both keys set)."""
    return bool(settings.TURNSTILE_SITE_KEY and settings.TURNSTILE_SECRET_KEY)


async def verify(token: str, remote_ip: str | None, client: httpx.AsyncClient | None = None) -> bool:
    """Whether Cloudflare confirms the widget's token for this visitor; an empty token or any failure - False."""
    if not token:
        return False
    data = {"secret": settings.TURNSTILE_SECRET_KEY, "response": token}
    if remote_ip:
        data["remoteip"] = remote_ip
    try:
        if client is not None:
            response = await client.post(SITEVERIFY_URL, data=data, timeout=VERIFY_TIMEOUT_S)
        else:
            async with httpx.AsyncClient() as own:
                response = await own.post(SITEVERIFY_URL, data=data, timeout=VERIFY_TIMEOUT_S)
        return bool(response.json().get("success"))
    except (httpx.HTTPError, ValueError) as exc:
        logger.warning("Turnstile verification failed: %r", exc)
        return False
