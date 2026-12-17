"""
Custom tournaments (sprint 47; concept - docs/owner-decisions/README.md, section 15): announcing one, its card and
entering it (task 47.2: by the audience - a club, a team, an invitation list or an entry code), the organiser's tools
and log (task 47.5: removing a player with a reason; the log the players see; task 47.3c: a Swiss's forbidden pairs).
The routes validate the input; the rules are src/services/event_rules.py, the course src/services/events.py. Behind
the CUSTOM_EVENTS_ENABLED switch, on since 15.12.2026 (off: events_off, 404).
"""

from datetime import datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from src.api.deps import get_current_user, optional_user
from src.api.rate_limit import rate_limit
from src.api.route_params import RowId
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
    "event_limit": status.HTTP_409_CONFLICT, "club_not_found": status.HTTP_404_NOT_FOUND,
    "club_coach_only": status.HTTP_403_FORBIDDEN, "event_team_only": status.HTTP_403_FORBIDDEN,
    "event_club_only": status.HTTP_403_FORBIDDEN, "event_invite_only": status.HTTP_403_FORBIDDEN,
    "event_code_invalid": status.HTTP_403_FORBIDDEN,
    "arena_fair_play": status.HTTP_403_FORBIDDEN, "event_full": status.HTTP_409_CONFLICT,
    "event_cancelled": status.HTTP_409_CONFLICT, "arena_finished": status.HTTP_409_CONFLICT,
    "arena_pairing_closed": status.HTTP_409_CONFLICT, "event_late_entry_closed": status.HTTP_409_CONFLICT,
    "event_checkin_closed": status.HTTP_409_CONFLICT, "arena_not_joined": status.HTTP_409_CONFLICT,
    "event_daily_limit": status.HTTP_429_TOO_MANY_REQUESTS, "event_skip_closed": status.HTTP_409_CONFLICT,
    "event_byes_used": status.HTTP_409_CONFLICT, "event_withdrawn": status.HTTP_409_CONFLICT,
    "event_organizer_only": status.HTTP_403_FORBIDDEN, "event_kid_mode_text": status.HTTP_403_FORBIDDEN,
    "event_cancel_closed": status.HTTP_409_CONFLICT, "event_removed": status.HTTP_403_FORBIDDEN,
    "event_remove_self": status.HTTP_409_CONFLICT, "event_log_closed": status.HTTP_403_FORBIDDEN,
    "event_pairs_limit": status.HTTP_409_CONFLICT, "event_pair_self": status.HTTP_409_CONFLICT,
    "event_pairs_swiss_only": status.HTTP_409_CONFLICT, "event_pairs_changes": status.HTTP_429_TOO_MANY_REQUESTS,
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
    audience: Literal["open", "club", "team", "invited", "code"] = "open"
    audience_ref: int | None = None
    invites: list[Annotated[str, Field(max_length=64)]] = Field([], max_length=max(event_rules.FORMAT_MAX_PLAYERS.values()))
    checkin_minutes: int = Field(0, ge=0)
    late_rounds: int | None = Field(None, ge=0)
    round_gap_s: int = Field(0, ge=0)
    tiebreaks: list[Annotated[str, Field(max_length=32)]] = Field([], max_length=8)


class RemoveIn(BaseModel):
    """The organiser removes a player: their entry (from GET /players) and the reason code (events.REMOVE_REASONS)."""
    entry: int
    reason: str = Field(..., max_length=16)


class PairIn(BaseModel):
    """Two entries (from GET /players) the organiser keeps apart or lets meet again (task 47.3c)."""
    first: int
    second: int


class JoinIn(BaseModel):
    """Entering: the code of an "code" tournament (the others need none)."""
    code: str | None = Field(None, max_length=32)


@router.post("", response_model=None, status_code=status.HTTP_201_CREATED)
async def create(payload: EventIn, user: User = Depends(get_current_user),
                 db: AsyncSession = Depends(get_db)) -> JsonObject:
    """Announce a tournament (task 47.1): at most event_rules.CREATED_PER_DAY a day, whatever the level."""
    try:
        fields = payload.model_dump()
        return await service.create(db, user, event_rules.EventSpec(**{**fields, "invites": tuple(fields["invites"]),
                                                                       "tiebreaks": tuple(fields["tiebreaks"])}))
    except DomainError as exc:
        raise _http(exc) from exc


@router.get("", response_model=None)
async def listing(scope: Literal["open", "for_me", "mine"] = Query("open"), user: User | None = Depends(optional_user),
                  db: AsyncSession = Depends(get_db)) -> JsonObject:
    """Tournament cards (task 47.5): open to anyone, the ones that let the viewer in, or the viewer's own."""
    try:
        return await service.listing(db, scope, user)
    except DomainError as exc:
        raise _http(exc) from exc


@router.post("/{event_id}/cancel", response_model=None)
async def cancel(event_id: RowId, user: User = Depends(get_current_user),
                 db: AsyncSession = Depends(get_db)) -> JsonObject:
    """The organiser cancels the tournament before its start; its players are told (task 47.5)."""
    try:
        return await service.cancel(db, event_id, user)
    except DomainError as exc:
        raise _http(exc) from exc


@router.post("/{event_id}/remove", response_model=None)
async def remove(event_id: RowId, payload: RemoveIn, user: User = Depends(get_current_user),
                 db: AsyncSession = Depends(get_db)) -> JsonObject:
    """The organiser removes a player with a reason; the action goes to the log the players see (task 47.5)."""
    try:
        return await service.remove(db, event_id, user, payload.entry, payload.reason)
    except DomainError as exc:
        raise _http(exc) from exc


@router.get("/{event_id}/players", response_model=None)
async def players(event_id: RowId, user: User = Depends(get_current_user),
                  db: AsyncSession = Depends(get_db)) -> JsonObject:
    """The organiser's list of entered players, to remove one (task 47.5)."""
    try:
        return await service.roster(db, event_id, user)
    except DomainError as exc:
        raise _http(exc) from exc


@router.post("/{event_id}/forbidden-pairs", response_model=None)
async def forbid_pair(event_id: RowId, payload: PairIn, user: User = Depends(get_current_user),
                      db: AsyncSession = Depends(get_db)) -> JsonObject:
    """The organiser keeps two players of their Swiss apart (task 47.3c); returns the organiser's list."""
    try:
        return await service.forbid_pair(db, event_id, user, payload.first, payload.second)
    except DomainError as exc:
        raise _http(exc) from exc


@router.post("/{event_id}/forbidden-pairs/remove", response_model=None)
async def allow_pair(event_id: RowId, payload: PairIn, user: User = Depends(get_current_user),
                     db: AsyncSession = Depends(get_db)) -> JsonObject:
    """The organiser lets two players of their Swiss meet again (task 47.3c); returns the organiser's list."""
    try:
        return await service.allow_pair(db, event_id, user, payload.first, payload.second)
    except DomainError as exc:
        raise _http(exc) from exc


@router.get("/{event_id}/log", response_model=None)
async def log(event_id: RowId, user: User = Depends(get_current_user),
              db: AsyncSession = Depends(get_db)) -> JsonObject:
    """The organiser's log, for the organiser and the tournament's players (task 47.5)."""
    try:
        return await service.log(db, event_id, user)
    except DomainError as exc:
        raise _http(exc) from exc


@router.get("/{event_id}", response_model=None)
async def card(event_id: RowId, user: User | None = Depends(optional_user),
               db: AsyncSession = Depends(get_db)) -> JsonObject:
    """The card of a tournament, open to guests too; a signed-in viewer also learns whether they may enter."""
    try:
        return await service.view(db, event_id, user)
    except DomainError as exc:
        raise _http(exc) from exc


@router.post("/{event_id}/join", response_model=None)
async def join(event_id: RowId, payload: JoinIn | None = None, user: User = Depends(get_current_user),
               db: AsyncSession = Depends(get_db)) -> JsonObject:
    """Enter a tournament its audience lets in (task 47.2)."""
    try:
        return await service.join(db, event_id, user, payload.code if payload else None)
    except DomainError as exc:
        raise _http(exc) from exc


@router.post("/{event_id}/check-in", response_model=None)
async def check_in(event_id: RowId, user: User = Depends(get_current_user),
                   db: AsyncSession = Depends(get_db)) -> JsonObject:
    """Confirm presence before the start of a tournament with check-in (task 47.4)."""
    try:
        return await service.check_in(db, event_id, user)
    except DomainError as exc:
        raise _http(exc) from exc


@router.post("/{event_id}/leave", response_model=None)
async def leave(event_id: RowId, user: User = Depends(get_current_user),
                db: AsyncSession = Depends(get_db)) -> JsonObject:
    """Leave a tournament: before the start the seat is freed, after it no new pairing (task 47.4)."""
    try:
        return await service.leave(db, event_id, user)
    except DomainError as exc:
        raise _http(exc) from exc


@router.post("/{event_id}/skip", response_model=None)
async def skip(event_id: RowId, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)) -> JsonObject:
    """Sit out the next round of a Swiss for half a point (task 47.4b)."""
    try:
        return await service.skip(db, event_id, user, True)
    except DomainError as exc:
        raise _http(exc) from exc


@router.delete("/{event_id}/skip", response_model=None)
async def unskip(event_id: RowId, user: User = Depends(get_current_user),
                 db: AsyncSession = Depends(get_db)) -> JsonObject:
    """Take back the request to sit out the next round."""
    try:
        return await service.skip(db, event_id, user, False)
    except DomainError as exc:
        raise _http(exc) from exc
