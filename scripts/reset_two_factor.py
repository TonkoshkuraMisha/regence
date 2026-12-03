# --- FILE: scripts/reset_two_factor.py ---
"""
Turns a player's two-step sign-in off by the owner (task 39.7): for a player locked out after a SECRET_KEY rotation
(the stored secret cannot be read) who has no recovery codes left. Confirm with the person, outside the site, that the
account is theirs before running it. A moderator loses the endorsed setup with it and is appointed again
(scripts/make_moderator.py) once they turn two-step sign-in on.

    python scripts/reset_two_factor.py <player name>
"""

import argparse
import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


async def main(username: str) -> None:
    """Clears the two-step setup of the given player."""
    from sqlalchemy import func, select

    from src.db.session import AsyncSessionLocal
    from src.models.user import User
    from src.services import two_factor

    async with AsyncSessionLocal() as db:
        user = (await db.execute(select(User).where(func.lower(User.username) == username.lower()))).scalar_one_or_none()
        if user is None:
            raise SystemExit(f"Player {username} not found")
        if not two_factor.is_on(user):
            raise SystemExit(f"{user.username} has no two-step sign-in")
        two_factor.clear(user)
        await db.commit()
        print(f"Two-step sign-in of {user.username} is off; they can set it up again in Settings.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("username")
    asyncio.run(main(parser.parse_args().username))
