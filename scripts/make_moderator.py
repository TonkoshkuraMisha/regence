# --- FILE: scripts/make_moderator.py ---
"""
Moderator role (task 17.4): grant or revoke.

The role is granted only to a player who has already turned on two-step sign-in (Settings, task 35.13), and it endorses
that very setup (src/services/two_factor.py, appoint_moderator; cold audit 03.12.2026, task 39.1): confirm with the
person, outside the site, that they turned it on themselves just now. If the moderator later turns two-step sign-in off
and on again, the role waits until this script is run for them again.

    python scripts/make_moderator.py <player name> [--revoke]
"""

import argparse
import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


async def main(username: str, revoke: bool) -> None:
    """Grants (endorsing the current two-step setup) or revokes the moderator role for the given user."""
    from sqlalchemy import func, select

    from src.core.errors import DomainError
    from src.db.session import AsyncSessionLocal
    from src.models.user import User
    from src.services import moderation, two_factor

    async with AsyncSessionLocal() as db:
        user = (await db.execute(select(User).where(func.lower(User.username) == username.lower()))).scalar_one_or_none()
        if user is None:
            raise SystemExit(f"Player {username} not found")
        if revoke:
            two_factor.dismiss_moderator(user)
        else:
            try:
                two_factor.appoint_moderator(user)
            except DomainError:
                raise SystemExit(f"{user.username} has not turned on two-step sign-in: ask them to turn it on in "
                                 "Settings, confirm it is theirs, then run this again") from None
        moderation.log_owner_action(db, "revoke_mod" if revoke else "appoint_mod", user, "make_moderator.py")
        await db.commit()
        print(f"{user.username}: moderator = {user.is_moderator}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("username")
    parser.add_argument("--revoke", action="store_true")
    args = parser.parse_args()
    asyncio.run(main(args.username, args.revoke))
