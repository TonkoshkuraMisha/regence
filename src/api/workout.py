"""Daily warm-up (task 22.2): today's plan and the day streak - from the player's own training."""

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from src.api.deps import get_current_user
from src.api.rate_limit import section_limit
from src.core.types import JsonObject
from src.db.session import get_db
from src.models.user import User
from src.services import weekly_summary, workout

router = APIRouter(dependencies=[Depends(section_limit("workout"))])


@router.get("", response_model=None)
async def today(db: AsyncSession = Depends(get_db), user: User = Depends(get_current_user)) -> JsonObject:
    return await workout.plan(db, user, workout.utcnow())


@router.get("/week", response_model=None)
async def week(db: AsyncSession = Depends(get_db), user: User = Depends(get_current_user)) -> JsonObject:
    """"My week": the results of the last 7 days and a code-based tip (src/services/weekly_summary.py)."""
    return await weekly_summary.build(db, user)
