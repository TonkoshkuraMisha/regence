"""
Creates or updates the application and read-only database roles (task 35.13, src/db/roles.py) as the schema owner.

    python -m scripts.db_roles

Run by the migrate service after `alembic upgrade head` (docker-compose.prod.yml), so every deploy refreshes the grants
for the tables the migrations created. Settings: POSTGRES_APP_USER / POSTGRES_APP_PASSWORD and POSTGRES_READONLY_USER /
POSTGRES_READONLY_PASSWORD (.env); a role whose name or password is empty is skipped, so an installation without them
keeps working as the owner (DEPLOY.md, "Database roles").
"""

import asyncio
import logging
import sys
from pathlib import Path

from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.core.config import settings  # noqa: E402
from src.db.roles import configured_roles, role_statements  # noqa: E402
from src.db.roles_columns import model_columns  # noqa: E402

logger = logging.getLogger(__name__)


async def apply(database_url: str, owner: str, database: str) -> list[str]:
    """Runs the statements in one transaction; returns the names of the roles set up."""
    roles = configured_roles(settings.POSTGRES_APP_USER, settings.POSTGRES_APP_PASSWORD,
                             settings.POSTGRES_READONLY_USER, settings.POSTGRES_READONLY_PASSWORD)
    if not roles:
        return []
    engine = create_async_engine(database_url)
    try:
        async with engine.begin() as conn:
            for statement in role_statements(owner, database, roles, model_columns()):
                await conn.execute(text(statement))
    finally:
        await engine.dispose()
    return [role.name for role in roles]


def main() -> None:
    names = asyncio.run(apply(settings.async_database_url, settings.POSTGRES_USER, settings.POSTGRES_DB))
    # Role names only: the passwords never reach the log.
    print(f"database roles: {', '.join(names) if names else 'none configured (the app connects as the owner)'}")


if __name__ == "__main__":
    main()
