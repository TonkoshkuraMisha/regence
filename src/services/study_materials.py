"""
Club materials (task 14.1): sessions a host saved as lessons in the school format (frontend/src/content/lessons/
format.ts), table study_materials. The routes are src/api/study.py (/study/materials).

Limits (task 39.240, cold audit of 31.12.2026). A lesson used to be checked only for its own size, and an owner could
save without end - one account could write tens of megabytes a minute into PostgreSQL, and the list read every lesson's
JSON to show titles. Now an owner keeps at most MAX_MATERIALS; a save past it is refused with study_materials_full, and
the owner frees a place by deleting one (forbid as little as possible: the volume is limited, not the use). The count
is checked under a lock of the owner's user row, so two saves at once cannot both take the last place. The list reads
only the columns it shows.
"""

import json
from typing import Any

from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from src.core.errors import DomainError
from src.core.types import JsonObject
from src.models.study import StudyMaterial
from src.models.user import User

# Materials one owner keeps: a club's season of lessons with room to spare; with MAX_LESSON_BYTES it bounds what one
# account stores (about 20 MB).
MAX_MATERIALS = 100
# One lesson: its JSON size and its steps (a session of an hour or two).
MAX_LESSON_BYTES = 200_000
MAX_STEPS = 60


def lesson_fits(lesson: dict[str, Any]) -> bool:
    """Whether a lesson has 1 to MAX_STEPS steps and its JSON is within MAX_LESSON_BYTES characters."""
    steps = lesson.get("steps")
    return isinstance(steps, list) and 0 < len(steps) <= MAX_STEPS and len(json.dumps(lesson)) <= MAX_LESSON_BYTES


async def titles(db: AsyncSession, owner_id: int) -> list[JsonObject]:
    """The owner's materials, newest first: id, title and date only (never the lessons' JSON)."""
    rows = await db.execute(
        select(StudyMaterial.id, StudyMaterial.title, StudyMaterial.created_at)
        .where(StudyMaterial.owner_id == owner_id).order_by(StudyMaterial.id.desc()).limit(MAX_MATERIALS)
    )
    return [{"id": row.id, "title": row.title, "created_at": row.created_at.isoformat()} for row in rows]


async def save(db: AsyncSession, owner_id: int, title: str, lesson: dict[str, Any]) -> StudyMaterial:
    """
    Adds a material without committing. study_materials_full when the owner already keeps MAX_MATERIALS; the owner's
    user row is locked first, so a second save at the same moment waits and then counts the first one.
    """
    # FOR NO KEY UPDATE, as every users lock (task 39.125): it conflicts with itself, so saves of one owner queue, but
    # not with the FOR KEY SHARE that inserts referencing the player take.
    await db.execute(select(User.id).where(User.id == owner_id).with_for_update(key_share=True))
    kept = await db.scalar(select(func.count()).select_from(StudyMaterial).where(StudyMaterial.owner_id == owner_id))
    if (kept or 0) >= MAX_MATERIALS:
        raise DomainError("study_materials_full", max=MAX_MATERIALS)
    material = StudyMaterial(owner_id=owner_id, title=" ".join(title.split()), lesson=lesson)
    db.add(material)
    await db.flush()
    return material


async def remove(db: AsyncSession, owner_id: int, material_id: int) -> bool:
    """Deletes the owner's material without committing; False when there is no such material of this owner."""
    result = await db.execute(
        delete(StudyMaterial).where(StudyMaterial.id == material_id, StudyMaterial.owner_id == owner_id)
        .returning(StudyMaterial.id)
    )
    return result.scalar_one_or_none() is not None
