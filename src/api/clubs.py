"""
Coaching clubs (task 25.3): the player's clubs, opening a club, the club page, the invite preview and joining, leaving,
removing a student, the invite code, homework and the coach's progress table; the table for the club's own site - its
key, its status and the guardians' consents (task 41.34, src/services/club_table.py). Club pages (task 26.2): the public
catalogue of listed clubs and the public page of a listed club are open to guests, joining a listed club needs no code.
A child's membership waits for the guardian's e-mailed consent (task 36.2b, /clubs/guardian-confirm, no sign-in); the
player acts on a membership still waiting from the list of their clubs (/clubs/{id}/rejoin, task 39.173).
The other routes need sign-in; the rules are src/services/clubs.py and src/services/club_rules.py.
"""

from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Path, Response, status
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from src.api.deps import get_current_user, optional_user
from src.api.rate_limit import rate_limit
from src.api.route_params import RowId
from src.core.errors import DomainError
from src.core.types import JsonObject
from src.db.session import get_db
from src.models.user import User
from src.services import club_rules, club_table
from src.services import clubs as service

router = APIRouter(dependencies=[Depends(rate_limit("clubs", "RATE_LIMIT_PUZZLES", code="rate_limited"))])

# HTTP statuses of the service refusals; the others are 409 (a conflict with the club's state).
_CODES = {
    "club_not_found": status.HTTP_404_NOT_FOUND, "club_code_invalid": status.HTTP_404_NOT_FOUND,
    "club_assignment_not_found": status.HTTP_404_NOT_FOUND, "club_not_member": status.HTTP_404_NOT_FOUND,
    "club_name_invalid": status.HTTP_400_BAD_REQUEST, "club_title_invalid": status.HTTP_400_BAD_REQUEST,
    "club_assignment_invalid": status.HTTP_400_BAD_REQUEST, "club_due_past": status.HTTP_400_BAD_REQUEST,
    "club_assignments_daily": status.HTTP_409_CONFLICT,
    "text_offensive": status.HTTP_400_BAD_REQUEST,
    "club_coach_only": status.HTTP_403_FORBIDDEN, "club_join_closed": status.HTTP_403_FORBIDDEN,
    "contact_you_blocked": status.HTTP_403_FORBIDDEN,
    "club_coach_not_verified": status.HTTP_403_FORBIDDEN, "writing_banned": status.HTTP_403_FORBIDDEN,
    "club_kid_mode": status.HTTP_403_FORBIDDEN,
    "club_table_unavailable": status.HTTP_404_NOT_FOUND,
}
CODE = r"^[A-Za-z0-9 -]{4,20}$"


def _http(exc: DomainError) -> HTTPException:
    return exc.to_http(_CODES.get(exc.code, status.HTTP_409_CONFLICT))


class ClubIn(BaseModel):
    name: str = Field(..., max_length=80)
    about: str | None = Field(None, max_length=club_rules.ABOUT_MAX * 2)
    listed: bool | None = None


class JoinIn(BaseModel):
    code: str = Field(..., pattern=CODE)


class ItemIn(BaseModel):
    kind: str = Field(..., max_length=16)
    id: str = Field(..., max_length=64)


class AssignmentIn(BaseModel):
    title: str = Field(..., max_length=club_rules.TITLE_MAX * 2)
    note: str | None = Field(None, max_length=club_rules.NOTE_MAX * 2)
    due_at: datetime | None = None
    items: list[ItemIn] = Field(..., max_length=club_rules.MAX_ITEMS * 2)


@router.get("", response_model=None)
async def mine(user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)) -> JsonObject:
    return {**await service.mine(db, user), "max_clubs": club_rules.MAX_CLUBS_COACHED}


@router.post("", response_model=None, status_code=status.HTTP_201_CREATED)
async def create(payload: ClubIn, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)) -> JsonObject:
    try:
        return await service.create(db, user, name=payload.name, about=payload.about)
    except DomainError as exc:
        raise _http(exc) from exc


@router.get("/catalog", response_model=None)
async def catalog(user: User | None = Depends(optional_user), db: AsyncSession = Depends(get_db)) -> JsonObject:
    return {"clubs": await service.catalog(db, user)}


@router.get("/join/{code}", response_model=None)
async def preview(code: str = Path(..., pattern=CODE), user: User = Depends(get_current_user),
                  db: AsyncSession = Depends(get_db)) -> JsonObject:
    try:
        return await service.preview(db, code, user)
    except DomainError as exc:
        raise _http(exc) from exc


@router.post("/join", response_model=None)
async def join(payload: JoinIn, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)) -> JsonObject:
    try:
        return await service.join(db, user, payload.code)
    except DomainError as exc:
        raise _http(exc) from exc


class GuardianIn(BaseModel):
    token: str = Field(..., min_length=10, max_length=100)


@router.post("/guardian-confirm", response_model=None)
async def guardian_confirm(payload: GuardianIn, db: AsyncSession = Depends(get_db)) -> JsonObject:
    """
    A guardian confirms a child's club membership with the link from the letter (task 36.2b). No sign-in: the one-time
    link is the proof; a used or expired one - 400 email_link_invalid.
    """
    try:
        return await service.confirm_guardian(db, payload.token)
    except DomainError as exc:
        raise _http(exc) from exc


@router.post("/table-consent-confirm", response_model=None)
async def table_consent_confirm(payload: GuardianIn, db: AsyncSession = Depends(get_db)) -> JsonObject:
    """
    A guardian allows the child's results in the club table for the club's own site (task 41.34) with the link from the
    letter. No sign-in: the one-time link is the proof; a used or expired one - 400 email_link_invalid.
    """
    try:
        return await club_table.confirm_consent(db, payload.token)
    except DomainError as exc:
        raise _http(exc) from exc


@router.get("/{club_id}", response_model=None)
async def get_club(club_id: RowId, user: User | None = Depends(optional_user),
                   db: AsyncSession = Depends(get_db)) -> JsonObject:
    try:
        return await service.view(db, club_id, user)
    except DomainError as exc:
        raise _http(exc) from exc


@router.post("/{club_id}/join", response_model=None)
async def join_listed(club_id: RowId, user: User = Depends(get_current_user),
                      db: AsyncSession = Depends(get_db)) -> JsonObject:
    try:
        return await service.join_listed(db, user, club_id)
    except DomainError as exc:
        raise _http(exc) from exc


@router.post("/{club_id}/rejoin", response_model=None)
async def rejoin(club_id: RowId, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)) -> JsonObject:
    """
    The player's own membership that waits for the guardian (task 39.173): in kid mode a new letter to the guardian (the
    answer of a child's join), with kid mode off the club page of the membership made real; no membership - 404.
    """
    try:
        return await service.rejoin(db, user, club_id)
    except DomainError as exc:
        raise _http(exc) from exc


@router.patch("/{club_id}", response_model=None)
async def update(club_id: RowId, payload: ClubIn, user: User = Depends(get_current_user),
                 db: AsyncSession = Depends(get_db)) -> JsonObject:
    try:
        return await service.update(db, user, club_id, name=payload.name, about=payload.about, listed=payload.listed)
    except DomainError as exc:
        raise _http(exc) from exc


@router.delete("/{club_id}", status_code=status.HTTP_204_NO_CONTENT)
async def disband(club_id: RowId, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)) -> None:
    try:
        await service.disband(db, user, club_id)
    except DomainError as exc:
        raise _http(exc) from exc


@router.post("/{club_id}/code", response_model=None)
async def new_code(club_id: RowId, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)) -> JsonObject:
    try:
        return await service.new_code(db, user, club_id)
    except DomainError as exc:
        raise _http(exc) from exc


@router.delete("/{club_id}/membership", status_code=status.HTTP_204_NO_CONTENT)
async def leave(club_id: RowId, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)) -> None:
    try:
        await service.leave(db, user, club_id)
    except DomainError as exc:
        raise _http(exc) from exc


@router.delete("/{club_id}/members/{username}", response_model=None)
async def remove(club_id: RowId, username: str = Path(..., max_length=40), user: User = Depends(get_current_user),
                 db: AsyncSession = Depends(get_db)) -> JsonObject:
    try:
        return await service.remove(db, user, club_id, username)
    except DomainError as exc:
        raise _http(exc) from exc


@router.post("/{club_id}/assignments", response_model=None, status_code=status.HTTP_201_CREATED)
async def assign(club_id: RowId, payload: AssignmentIn, user: User = Depends(get_current_user),
                 db: AsyncSession = Depends(get_db)) -> JsonObject:
    try:
        return await service.assign(db, user, club_id, title=payload.title, note=payload.note, due_at=payload.due_at,
                                    items=[item.model_dump() for item in payload.items])
    except DomainError as exc:
        raise _http(exc) from exc


@router.delete("/{club_id}/assignments/{assignment_id}", status_code=status.HTTP_204_NO_CONTENT)
async def unassign(club_id: RowId, assignment_id: RowId, user: User = Depends(get_current_user),
                   db: AsyncSession = Depends(get_db)) -> None:
    try:
        await service.unassign(db, user, club_id, assignment_id)
    except DomainError as exc:
        raise _http(exc) from exc


@router.get("/{club_id}/progress", response_model=None)
async def progress(club_id: RowId, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)) -> JsonObject:
    try:
        return await service.progress(db, user, club_id)
    except DomainError as exc:
        raise _http(exc) from exc


@router.get("/{club_id}/table", response_model=None)
async def table_status(club_id: RowId, user: User = Depends(get_current_user),
                       db: AsyncSession = Depends(get_db)) -> JsonObject:
    """The coach: whether the outside-site table has a key and how many children it may show (task 41.34)."""
    try:
        return await club_table.status(db, user, club_id)
    except DomainError as exc:
        raise _http(exc) from exc


@router.post("/{club_id}/table/key", response_model=None)
async def table_key(club_id: RowId, response: Response, user: User = Depends(get_current_user),
                    db: AsyncSession = Depends(get_db)) -> JsonObject:
    """The coach makes a new key for the table (the old one stops working); the key is shown only in this answer."""
    response.headers["Cache-Control"] = "no-store"  # the key must not stay in any cache on the way
    try:
        return await club_table.issue_key(db, user, club_id)
    except DomainError as exc:
        raise _http(exc) from exc


@router.delete("/{club_id}/table/key", status_code=status.HTTP_204_NO_CONTENT)
async def table_key_revoke(club_id: RowId, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)) -> None:
    """The coach stops the table: the key no longer works."""
    try:
        await club_table.revoke_key(db, user, club_id)
    except DomainError as exc:
        raise _http(exc) from exc


@router.post("/{club_id}/table/consents", response_model=None)
async def table_consents(club_id: RowId, user: User = Depends(get_current_user),
                         db: AsyncSession = Depends(get_db)) -> JsonObject:
    """The coach asks the guardians of the children not yet allowed in the table (one letter each, within the limits)."""
    try:
        return await club_table.ask_consents(db, user, club_id)
    except DomainError as exc:
        raise _http(exc) from exc


@router.delete("/{club_id}/table/consents/{username}", status_code=status.HTTP_204_NO_CONTENT)
async def table_consent_withdraw(club_id: RowId, username: str, user: User = Depends(get_current_user),
                                 db: AsyncSession = Depends(get_db)) -> None:
    """The coach takes a child out of the table (e.g. at the guardian's request); a new consent needs a new letter."""
    try:
        await club_table.withdraw(db, user, club_id, username)
    except DomainError as exc:
        raise _http(exc) from exc

