"""
Supporting the project (task 25.4): the ways to support (open to everyone, also guests), the signed-in player's claims,
and a new claim "I have supported" for the moderators. The rules and the setting SUPPORT_METHODS are in
src/services/sponsors.py; the badge is granted by a moderator (src/services/moderation.py, grant_sponsor) or by the
Patreon webhook (POST /support/patreon, src/services/patreon.py: only a body signed with PATREON_WEBHOOK_SECRET).
"""

import json

from fastapi import APIRouter, Depends, Request, status
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from src.api.deps import get_current_user, optional_user
from src.api.rate_limit import enforce_rate_limit, limit_address, rate_limit, section_limit
from src.core.errors import DomainError
from src.core.types import JsonObject
from src.db.session import get_db
from src.models.user import User
from src.services import patreon, sponsors

router = APIRouter(dependencies=[Depends(section_limit("support"))])


class ClaimRequest(BaseModel):
    method: str = Field(..., max_length=40, description="The key of one of the ways (GET /support)")
    reference: str = Field(..., min_length=1, max_length=sponsors.REFERENCE_MAX,
                           description="The transaction id or the platform name")


@router.get("", response_model=None)
async def support(viewer: User | None = Depends(optional_user), db: AsyncSession = Depends(get_db)) -> JsonObject:
    """The ways to support; for a signed-in player also the badge and their claims."""
    return {"methods": sponsors.methods(), "sponsor": sponsors.badge(viewer),
            "claims": await sponsors.my_claims(db, viewer) if viewer is not None else []}


# A claim is a request to a moderator: limited like feedback (one open claim per player besides).
@router.post("/claims", response_model=None, status_code=status.HTTP_201_CREATED,
             dependencies=[Depends(rate_limit("sponsor_claim", "RATE_LIMIT_FEEDBACK", code="rate_limited"))])
async def claim(payload: ClaimRequest, user: User = Depends(get_current_user),
                db: AsyncSession = Depends(get_db)) -> JsonObject:
    try:
        item = await sponsors.claim(db, user, payload.method, payload.reference)
    except DomainError as exc:
        raise exc.to_http(status.HTTP_409_CONFLICT if exc.code == "report_duplicate" else status.HTTP_400_BAD_REQUEST) \
            from exc
    return {"id": item.id}


@router.post("/patreon", response_model=None)
async def patreon_webhook(request: Request, db: AsyncSession = Depends(get_db)) -> JsonObject:
    """
    Patreon's member events (task 25.4): 404 while PATREON_WEBHOOK_SECRET is empty, 403 for a body not signed with it,
    400 for a body that is not JSON, 429 too_many_webhooks above the per-address limit; otherwise 200 with what happened
    (a body applied before - "duplicate", task 36.12; Patreon retries anything other than 200).
    """
    if not patreon.enabled():
        raise DomainError("patreon_off").to_http(status.HTTP_404_NOT_FOUND)
    await enforce_rate_limit("patreon", f"ip:{limit_address(request)}", patreon.WEBHOOKS_PER_WINDOW,
                             patreon.WEBHOOK_WINDOW_S, "too_many_webhooks")
    body = await request.body()
    if not patreon.signature_ok(body, request.headers.get(patreon.SIGNATURE_HEADER)):
        raise DomainError("patreon_signature_invalid").to_http(status.HTTP_403_FORBIDDEN)
    try:
        payload = json.loads(body)
    except ValueError:
        raise DomainError("patreon_body_invalid").to_http(status.HTTP_400_BAD_REQUEST) from None
    if not isinstance(payload, dict):
        raise DomainError("patreon_body_invalid").to_http(status.HTTP_400_BAD_REQUEST)
    return {"result": await patreon.handle(db, request.headers.get(patreon.EVENT_HEADER, ""), payload, body)}
