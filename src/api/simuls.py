"""
Simultaneous exhibitions (task 17.2): the list, opening one, joining and leaving, the host's start, cancel and end, the simul
page. Every route needs sign-in; the rules are src/services/simuls.py. The boards are correspondence games: their moves,
draws and resignation go through /api/v1/correspondence/games/{id} (src/api/correspondence.py).
"""

from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from src.api.deps import get_current_user
from src.api.rate_limit import rate_limit
from src.api.route_params import BodyInt, RowId
from src.core.errors import DomainError
from src.core.types import JsonObject
from src.db.session import get_db
from src.models.user import User
from src.services import kid_mode
from src.services import simuls as service

# Where a simul's payload names players: the host, the list of entrants, each board's opponent. A child the viewer may
# not see is anonymous in all of them (task 44.5) - in every answer, the writes' too (task 44.12: joining a child's simul
# or starting one a child joined named the child).
SIMUL_NAME_KEYS = ("host", "entrants", "opponent")

router = APIRouter(dependencies=[Depends(rate_limit("simuls", "RATE_LIMIT_PUZZLES", code="rate_limited"))])

# HTTP statuses of the service refusals; the others are 409 (a conflict with the simul's stage).
_CODES = {
    "simul_not_found": status.HTTP_404_NOT_FOUND, "simul_boards_invalid": status.HTTP_400_BAD_REQUEST,
    "simul_host_only": status.HTTP_403_FORBIDDEN, "simul_join_closed": status.HTTP_403_FORBIDDEN,
    "contact_you_blocked": status.HTTP_403_FORBIDDEN,
}


def _http(exc: DomainError) -> HTTPException:
    return exc.to_http(_CODES.get(exc.code, status.HTTP_409_CONFLICT))


async def _shown(db: AsyncSession, viewer: User, payload: JsonObject) -> JsonObject:
    """A simul's payload as the viewer may see it: every answer that names players goes through here (task 44.12)."""
    return await kid_mode.mask_hidden_players(db, viewer.id, payload, name_keys=SIMUL_NAME_KEYS)



class SimulRequest(BaseModel):
    boards: BodyInt = Field(..., description="How many players the host takes on (simuls.MIN_BOARDS..MAX_BOARDS)")
    color: Literal["white", "black"] = "white"


@router.get("", response_model=None)
async def listing(user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)) -> JsonObject:
    listed = {"simuls": await service.listing(db, user), "min_boards": service.MIN_BOARDS,
              "max_boards": service.MAX_BOARDS}
    return await _shown(db, user, listed)


@router.post("", response_model=None)
async def create(payload: SimulRequest, user: User = Depends(get_current_user),
                 db: AsyncSession = Depends(get_db)) -> JsonObject:
    try:
        return await _shown(db, user, await service.create(db, user, boards=payload.boards, host_color=payload.color))
    except DomainError as exc:
        raise _http(exc) from exc


@router.get("/{simul_id}", response_model=None)
async def get_simul(simul_id: RowId, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)) -> JsonObject:
    try:
        page = await service.get(db, simul_id, user)
    except DomainError as exc:
        raise _http(exc) from exc
    return await _shown(db, user, page)


@router.post("/{simul_id}/join", response_model=None)
async def join(simul_id: RowId, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)) -> JsonObject:
    try:
        return await _shown(db, user, await service.join(db, user, simul_id))
    except DomainError as exc:
        raise _http(exc) from exc


@router.delete("/{simul_id}/join", response_model=None)
async def leave(simul_id: RowId, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)) -> JsonObject:
    try:
        return await _shown(db, user, await service.leave(db, user, simul_id))
    except DomainError as exc:
        raise _http(exc) from exc


@router.post("/{simul_id}/start", response_model=None)
async def start(simul_id: RowId, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)) -> JsonObject:
    try:
        return await _shown(db, user, await service.start(db, user, simul_id))
    except DomainError as exc:
        raise _http(exc) from exc


@router.post("/{simul_id}/finish", response_model=None)
async def finish(simul_id: RowId, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)) -> JsonObject:
    """The host ends a running simul: the boards still being played are drawn (task 45.17 B-6)."""
    try:
        return await _shown(db, user, await service.finish(db, user, simul_id))
    except DomainError as exc:
        raise _http(exc) from exc


@router.delete("/{simul_id}", status_code=status.HTTP_204_NO_CONTENT)
async def cancel(simul_id: RowId, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)) -> None:
    try:
        await service.cancel(db, user, simul_id)
    except DomainError as exc:
        raise _http(exc) from exc
