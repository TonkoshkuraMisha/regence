"""
The mail provider's delivery webhook (task 41.1): POST /mail/brevo receives Brevo's transactional events and suppresses
the addresses that bounced for good or complained (src/services/mail_suppression.py).

The request must carry "Authorization: Bearer <BREVO_WEBHOOK_TOKEN>" (Brevo's webhook authentication, set when the
webhook is made - DEPLOY.md 8a): 404 mail_webhook_off while the token is empty, 403 mail_webhook_unauthorized for a
wrong one, 400 mail_webhook_body_invalid for a body that is not a JSON object or a list of objects, 429
too_many_webhooks above the limit per client IP. A good request answers 200 with how many suppressing events it held -
Brevo retries anything else, and recording is idempotent, so a retry changes nothing.
"""

import json

from fastapi import APIRouter, Depends, Request, status
from sqlalchemy.ext.asyncio import AsyncSession

from src.api.rate_limit import enforce_rate_limit, limit_address
from src.core.errors import DomainError
from src.core.types import JsonObject
from src.db.session import get_db
from src.services import mail_suppression

router = APIRouter()


@router.post("/brevo", response_model=None)
async def brevo_webhook(request: Request, db: AsyncSession = Depends(get_db)) -> JsonObject:
    """Brevo delivery events: hard bounces, invalid or blocked addresses and spam complaints stop mail to the address."""
    if not mail_suppression.enabled():
        raise DomainError("mail_webhook_off").to_http(status.HTTP_404_NOT_FOUND)
    await enforce_rate_limit("mail_webhook", f"ip:{limit_address(request)}", mail_suppression.WEBHOOKS_PER_WINDOW,
                             mail_suppression.WEBHOOK_WINDOW_S, "too_many_webhooks")
    if not mail_suppression.token_ok(request.headers.get("Authorization")):
        raise DomainError("mail_webhook_unauthorized").to_http(status.HTTP_403_FORBIDDEN)
    try:
        payload = json.loads(await request.body())
    except (ValueError, RecursionError):  # not JSON, or nested past the parser's depth
        raise DomainError("mail_webhook_body_invalid").to_http(status.HTTP_400_BAD_REQUEST) from None
    events = payload if isinstance(payload, list) else [payload]
    if not events or len(events) > mail_suppression.MAX_EVENTS_PER_REQUEST or \
            not all(isinstance(event, dict) for event in events):
        raise DomainError("mail_webhook_body_invalid").to_http(status.HTTP_400_BAD_REQUEST)
    return {"suppressed": await mail_suppression.record(db, events)}
