"""
Web Push (task 24.2): the installation's public key for the browser's subscribe call (open, null while push is off),
storing a browser's subscription and forgetting it. Sending is src/services/web_push.py through a Celery task.
"""

from fastapi import APIRouter, Depends, status
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from src.api.deps import get_current_user
from src.api.rate_limit import rate_limit
from src.core.errors import DomainError
from src.core.types import JsonObject
from src.db.session import get_db
from src.models.user import User
from src.services import web_push

router = APIRouter(dependencies=[Depends(rate_limit("push", "RATE_LIMIT_PUZZLES", code="rate_limited"))])

_CODES = {"push_subscription_invalid": status.HTTP_400_BAD_REQUEST}


class Keys(BaseModel):
    p256dh: str = Field(..., max_length=web_push.KEY_MAX)
    auth: str = Field(..., max_length=web_push.KEY_MAX)


class SubscriptionIn(BaseModel):
    """PushSubscription.toJSON() of the browser: the endpoint and the keys."""
    endpoint: str = Field(..., max_length=web_push.ENDPOINT_MAX)
    keys: Keys


class EndpointIn(BaseModel):
    endpoint: str = Field(..., max_length=web_push.ENDPOINT_MAX)


@router.get("/config", response_model=None)
async def config() -> JsonObject:
    return {"public_key": web_push.public_key()}


@router.post("/subscriptions", status_code=status.HTTP_204_NO_CONTENT)
async def subscribe(payload: SubscriptionIn, user: User = Depends(get_current_user),
                    db: AsyncSession = Depends(get_db)) -> None:
    try:
        await web_push.subscribe(db, user, endpoint=payload.endpoint, p256dh=payload.keys.p256dh, auth=payload.keys.auth)
    except DomainError as exc:
        raise exc.to_http(_CODES.get(exc.code, status.HTTP_409_CONFLICT)) from exc


@router.post("/subscriptions/remove", status_code=status.HTTP_204_NO_CONTENT)
async def unsubscribe(payload: EndpointIn, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)) -> None:
    await web_push.unsubscribe(db, user, payload.endpoint)
