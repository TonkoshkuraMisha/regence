# --- FILE: src/api/teams.py ---
"""
Teams and the season league (task 17.2): the league table for a season (a calendar month), the team page, creating a
team, joining and leaving. A player belongs to at most one team. The points rules and the table composition -
src/services/league.py; points are counted from played games, there is no separate results table, and the standing of
a season is cached with the league's version (league.cached_season_points, TD-36). Every
answer that lists players - the table, a card, a roster after founding or joining - shows a child the viewer may not
see anonymous (kid_mode.mask_hidden_players; tasks 44.5, 44.12).
"""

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
from src.services import kid_mode, league

router = APIRouter(dependencies=[Depends(rate_limit("teams", "RATE_LIMIT_PUZZLES"))])

SEASON = league.SEASON_PATTERN
_CODES = {"team_not_found": status.HTTP_404_NOT_FOUND, "team_name_invalid": status.HTTP_400_BAD_REQUEST,
          "writing_banned": status.HTTP_403_FORBIDDEN, "team_kid_mode": status.HTTP_403_FORBIDDEN}


def _http(exc: DomainError) -> HTTPException:
    return exc.to_http(_CODES.get(exc.code, status.HTTP_409_CONFLICT))


class TeamCreate(BaseModel):
    name: str = Field(..., max_length=60)


@router.get("/league", response_model=None)
async def league_table(season: str | None = Query(None, pattern=SEASON), db: AsyncSession = Depends(get_db),
                       viewer: User | None = Depends(optional_user)) -> JsonObject:
    """The team league of a season; a child the viewer may not see is anonymous in it (task 44.5)."""
    return await kid_mode.mask_hidden_players(db, viewer.id if viewer else None, await league.table(db, season))


@router.get("/mine", response_model=None)
async def my_team(db: AsyncSession = Depends(get_db), user: User = Depends(get_current_user)) -> JsonObject:
    team = await league.team_of(db, user.id)
    return await kid_mode.mask_hidden_players(db, user.id, {"team": await league.team_view(db, team.id) if team else None})


@router.get("/{team_id}", response_model=None)
async def get_team(team_id: RowId, season: str | None = Query(None, pattern=SEASON),
                   db: AsyncSession = Depends(get_db), viewer: User | None = Depends(optional_user)) -> JsonObject:
    """A team's card and roster; a child the viewer may not see is anonymous in the roster (task 44.5)."""
    try:
        return await kid_mode.mask_hidden_players(db, viewer.id if viewer else None,
                                                  await league.team_view(db, team_id, season))
    except DomainError as exc:
        raise _http(exc) from None


@router.post("", response_model=None, status_code=status.HTTP_201_CREATED)
async def create_team(payload: TeamCreate, db: AsyncSession = Depends(get_db),
                      user: User = Depends(get_current_user)) -> JsonObject:
    """Found a team; the answer is its card, with a child the founder may not see anonymous (task 44.12)."""
    try:
        team = await league.create_team(db, user, payload.name)
    except DomainError as exc:
        raise _http(exc) from None
    return await kid_mode.mask_hidden_players(db, user.id, await league.team_view(db, team.id))


@router.post("/{team_id}/join", response_model=None)
async def join_team(team_id: RowId, db: AsyncSession = Depends(get_db), user: User = Depends(get_current_user)) -> JsonObject:
    """Join a team; the answer is its roster as GET /teams/{id} shows it to the newcomer."""
    try:
        await league.join_team(db, user, team_id)
    except DomainError as exc:
        raise _http(exc) from None
    # Joining must not name a child the newcomer may not see (task 44.12): the read routes already hid one.
    return await kid_mode.mask_hidden_players(db, user.id, await league.team_view(db, team_id))


@router.post("/leave", response_model=None)
async def leave_team(db: AsyncSession = Depends(get_db), user: User = Depends(get_current_user)) -> JsonObject:
    try:
        await league.leave_team(db, user)
    except DomainError as exc:
        raise _http(exc) from None
    return {"team": None}
