"""
Two saves of club materials taking the owner's last place at once (task 39.240, cold audit of 31.12.2026) on a real
PostgreSQL. study_materials.save counts the owner's materials under a lock of the owner's user row: the second save
waits until the first commits, counts it and is refused with study_materials_full, so the owner never keeps more than
MAX_MATERIALS. The first save is held open until PostgreSQL shows the second one queued on a lock. SQLite runs no two
transactions at once, so only this test proves it.
"""

import asyncio
import os

import pytest
from sqlalchemy import func, select

from src.core.errors import DomainError
from src.models.study import StudyMaterial
from src.models.user import User
from src.services import study_materials
from tests.lock_probe import another_waits_on_a_lock

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(not os.getenv("TEST_DATABASE_URL"),
                       reason="TEST_DATABASE_URL not set (real PostgreSQL required)"),
]

LESSON = {"steps": [{"type": "text", "fen": "8/8/8/8/8/8/8/K6k w - - 0 1", "text": {"en": "a", "uk": "a"}}]}


async def test_two_saves_at_once_cannot_both_take_the_last_place(pg, monkeypatch):
    monkeypatch.setattr(study_materials, "MAX_MATERIALS", 1)
    async with pg() as db:
        owner = User(username="coach", hashed_password="pw")
        db.add(owner)
        await db.commit()
        owner_id = owner.id

    async def second() -> str:
        async with pg() as db2:
            try:
                await study_materials.save(db2, owner_id, "second", LESSON)
            except DomainError as exc:
                return exc.code
            await db2.commit()
            return "saved"

    async with pg() as db:
        await study_materials.save(db, owner_id, "first", LESSON)
        task = asyncio.create_task(second())
        try:
            assert await another_waits_on_a_lock(pg), "the second save did not wait for the first"
        finally:
            await db.commit()
    assert await task == "study_materials_full"
    async with pg() as db:
        assert await db.scalar(select(func.count()).select_from(StudyMaterial)) == 1
