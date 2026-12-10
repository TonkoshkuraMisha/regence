"""
Custom tournaments (sprint 47; concept - docs/owner-decisions/README.md, section 15): announcing one and its card.
The route validates the input and the daily limit; the rules are src/services/event_rules.py, the course
src/services/events.py. Behind CUSTOM_EVENTS_ENABLED until stage 1 is complete (events_off, 404).
"""

from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from src.api.deps import get_current_user
from src.api.rate_limit import rate_limit
from src.core.errors import DomainError
from src.core.types import JsonObject
from src.db.session import get_db
from src.models.user import User
from src.services import event_rules
from src.services import events as service

# The per-minute request limit shared by the light section routes (clubs use the same setting); the daily limit of new
# tournaments is event_rules.CREATED_PER_DAY, counted from the tournaments themselves.
router = APIRouter(dependencies=[Depends(rate_limit("events", "RATE_LIMIT_PUZZLES", code="rate_limited"))])

# HTTP statuses of the service refusals; the rest are 400 (a setting out of its bounds).
_CODES = {
    "events_off": status.HTTP_404_NOT_FOUND, "event_not_found": status.HTTP_404_NOT_FOUND,
    "event_fair_play": status.HTTP_403_FORBIDDEN, "writing_banned": status.HTTP_403_FORBIDDEN,
    "event_limit": status.HTTP_409_CONFLICT, "event_daily_limit": status.HTTP_429_TOO_MANY_REQUESTS,
}


def _http(exc: DomainError) -> HTTPException:
    return exc.to_http(_CODES.get(exc.code, status.HTTP_400_BAD_REQUEST))


class EventIn(BaseModel):
    """A new tournament; the bounds of each field are checked by event_rules (with the bound in the refusal)."""
    format: event_rules.EventFormat
    title: str = Field(..., max_length=event_rules.TITLE_LENGTH[1] * 2)
    description: str = Field("", max_length=event_rules.DESCRIPTION_MAX * 2)
    base_time_ms: int = Field(..., ge=0)
    increment_ms: int = Field(0, ge=0)
    starts_at: datetime
    max_players: int = Field(..., ge=0)
    minutes: int = Field(0, ge=0)
    rounds: int = Field(0, ge=0)


@router.post("", response_model=None, status_code=status.HTTP_201_CREATED)
async def create(payload: EventIn, user: User = Depends(get_current_user),
                 db: AsyncSession = Depends(get_db)) -> JsonObject:
    """Announce a tournament (task 47.1): at most event_rules.CREATED_PER_DAY a day, whatever the level."""
    try:
        return await service.create(db, user, event_rules.EventSpec(**payload.model_dump()))
    except DomainError as exc:
        raise _http(exc) from exc


@router.get("/{event_id}", response_model=None)
async def card(event_id: int, db: AsyncSession = Depends(get_db)) -> JsonObject:
    """The card of a tournament, open to guests too (who may enter is task 47.2)."""
    try:
        return await service.view(db, event_id)
    except DomainError as exc:
        raise _http(exc) from exc
