# --- FILE: scripts/verify_coach.py ---
"""
Marks a coach as checked by the owner (task 41.11, owner decision P4): children in kid mode join only the clubs of such
coaches. Check the person outside the site first (who they are, that they really coach). --revoke takes the mark away:
children already in their clubs stay, new ones cannot join.

    python scripts/verify_coach.py <player name> [--revoke]
"""

import argparse
import asyncio
import sys
from datetime import UTC, datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


async def main(username: str, revoke: bool) -> str:
    """Sets or clears users.coach_verified_at; returns the line it reports."""
    from sqlalchemy import func, select

    from src.db.session import AsyncSessionLocal
    from src.models.user import User
    from src.services import moderation

    async with AsyncSessionLocal() as db:
        user = (await db.execute(select(User).where(func.lower(User.username) == username.lower()))).scalar_one_or_none()
        if user is None:
            raise SystemExit(f"Player {username} not found")
        user.coach_verified_at = None if revoke else datetime.now(UTC)
        moderation.log_owner_action(db, "unverify_coach" if revoke else "verify_coach", user, "verify_coach.py")
        await db.commit()
        return f"{user.username}: {'no longer a checked coach' if revoke else 'checked coach - children may join'}"


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("username")
    parser.add_argument("--revoke", action="store_true")
    args = parser.parse_args()
    print(asyncio.run(main(args.username, args.revoke)))
