"""Skill map (task 22.1): only one's own data - visible only to the player themselves."""

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from src.api.deps import get_current_user
from src.api.rate_limit import section_limit
from src.core.types import JsonObject
from src.db.session import get_db
from src.models.user import User
from src.services import skills

router = APIRouter(dependencies=[Depends(section_limit("skills"))])


@router.get("", response_model=None)
async def my_skills(db: AsyncSession = Depends(get_db), user: User = Depends(get_current_user)) -> JsonObject:
    return await skills.skill_map(db, user)
