"""
Correspondence games (task 17.2): the player's page (games, challenges, the vacation), challenges, moves, resignation,
draws and booking a vacation (task 35.19).
Every route needs sign-in; the rules are src/services/correspondence.py (pure ones in correspondence_rules.py), the
tables correspondence_challenges and correspondence_games. A game page is open to any signed-in player; only the two
players can act in it.
"""

from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from src.api.deps import get_current_user
from src.api.rate_limit import rate_limit
from src.api.route_params import BodyCount, BodyInt, RowId
from src.core.errors import ApiError, DomainError
from src.core.public_ids import MAX_NUMERIC_ID
from src.core.types import JsonObject
from src.db.session import get_db
from src.models.user import User
from src.services import correspondence as service
from src.services import kid_mode

router = APIRouter(dependencies=[Depends(rate_limit("correspondence", "RATE_LIMIT_PUZZLES", code="rate_limited"))])

# HTTP statuses of the service refusals; the others are 409 (a conflict with the game or challenge state).
_CODES = {
    "game_not_found": status.HTTP_404_NOT_FOUND, "player_not_found": status.HTTP_404_NOT_FOUND,
    "correspondence_days_invalid": status.HTTP_400_BAD_REQUEST, "illegal_move": status.HTTP_400_BAD_REQUEST,
    "self_play": status.HTTP_400_BAD_REQUEST, "not_a_player": status.HTTP_403_FORBIDDEN,
    "challenge_closed": status.HTTP_403_FORBIDDEN,
    "contact_you_blocked": status.HTTP_403_FORBIDDEN, "vacation_days_invalid": status.HTTP_400_BAD_REQUEST,
}


def _http(exc: DomainError) -> HTTPException:
    return exc.to_http(_CODES.get(exc.code, status.HTTP_409_CONFLICT))


class ChallengeRequest(BaseModel):
    opponent: str | None = Field(default=None, min_length=1, max_length=50,
                                 description="The player's name; none - an open challenge for anyone")
    days: BodyInt = Field(..., description="Days per move, one of correspondence_rules.DAYS_PER_MOVE")
    color: Literal["white", "black", "random"] = "random"


class VacationRequest(BaseModel):
    days: int = Field(..., ge=1, le=MAX_NUMERIC_ID, description="Whole days of vacation, at most the days left this year")


class MoveRequest(BaseModel):
    move: str = Field(..., min_length=4, max_length=5, description="The move in UCI")
    ply: BodyCount = Field(..., description="How many moves the player's page had (a move from an old page is refused)")


@router.get("", response_model=None)
async def overview(user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)) -> JsonObject:
    """
    Games in progress (own move first), finished ones, challenges to me, mine and open ones; the days choices. A child
    the viewer may not see is anonymous in others' open challenges (task 44.5, kid_mode.mask_hidden_players); the
    viewer's own games and challenges keep their opponents' names - the viewer plays them.
    """
    page = await service.overview(db, user)
    # Only others' open challenges: the viewer's own games and the challenges to or from them name their opponents.
    page["open"] = await kid_mode.mask_hidden_players(db, user.id, page["open"], name_keys=("from", "to"))
    return page


@router.post("/vacation", response_model=None)
async def book_vacation(payload: VacationRequest, user: User = Depends(get_current_user),
                        db: AsyncSession = Depends(get_db)) -> JsonObject:
    """A vacation from now (task 35.19): the player's deadlines stop for its days; the answer is the new vacation state."""
    try:
        return await service.start_vacation(db, user, payload.days)
    except DomainError as exc:
        raise _http(exc) from exc


@router.post("/challenges", response_model=None)
async def create_challenge(payload: ChallengeRequest, user: User = Depends(get_current_user),
                           db: AsyncSession = Depends(get_db)) -> JsonObject:
    try:
        return await service.create_challenge(db, user, opponent=payload.opponent, days=payload.days,
                                              color=payload.color)
    except DomainError as exc:
        raise _http(exc) from exc


@router.post("/challenges/{challenge_id}/accept", response_model=None)
async def accept_challenge(challenge_id: RowId, user: User = Depends(get_current_user),
                           db: AsyncSession = Depends(get_db)) -> JsonObject:
    try:
        return await service.accept(db, user, challenge_id)
    except DomainError as exc:
        raise _http(exc) from exc


@router.delete("/challenges/{challenge_id}", status_code=status.HTTP_204_NO_CONTENT)
async def withdraw_challenge(challenge_id: RowId, user: User = Depends(get_current_user),
                             db: AsyncSession = Depends(get_db)) -> None:
    """The author cancels a challenge, or the addressee declines it."""
    try:
        await service.withdraw(db, user, challenge_id)
    except DomainError as exc:
        raise _http(exc) from exc


@router.get("/games/{game_id}", response_model=None)
async def get_game(game_id: RowId, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)) -> JsonObject:
    """
    One correspondence game for any signed-in player - but a child's game is the child's business (task 44.5): to a
    viewer the child does not follow, a game in progress is unknown (game_not_found, as in task 44.4 for live games)
    and a finished one shows the child anonymous. The players always see their game.
    """
    try:
        view = await service.get(db, game_id, user)
    except DomainError as exc:
        raise _http(exc) from exc
    players = [view["white"]["id"], view["black"]["id"]]
    if user.id in players:
        return view
    if view["status"] == "active" and await kid_mode.hidden_kids(db, user.id, players):
        raise ApiError(404, "game_not_found", game_id=game_id)
    return await kid_mode.mask_hidden_players(db, user.id, view)


@router.post("/games/{game_id}/move", response_model=None)
async def move(game_id: RowId, payload: MoveRequest, user: User = Depends(get_current_user),
               db: AsyncSession = Depends(get_db)) -> JsonObject:
    try:
        return await service.move(db, user, game_id, payload.move, payload.ply)
    except DomainError as exc:
        raise _http(exc) from exc


@router.post("/games/{game_id}/resign", response_model=None)
async def resign(game_id: RowId, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)) -> JsonObject:
    try:
        return await service.resign(db, user, game_id)
    except DomainError as exc:
        raise _http(exc) from exc


@router.post("/games/{game_id}/draw", response_model=None)
async def offer_draw(game_id: RowId, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)) -> JsonObject:
    """Offer a draw, or accept the opponent's offer."""
    try:
        return await service.offer_draw(db, user, game_id)
    except DomainError as exc:
        raise _http(exc) from exc


@router.post("/games/{game_id}/draw/decline", response_model=None)
async def decline_draw(game_id: RowId, user: User = Depends(get_current_user),
                       db: AsyncSession = Depends(get_db)) -> JsonObject:
    try:
        return await service.decline_draw(db, user, game_id)
    except DomainError as exc:
        raise _http(exc) from exc
