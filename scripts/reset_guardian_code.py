"""
Sets a new guardian code on a child's account by the owner (task 39.21): for a guardian who forgot the code when no
guardian e-mail is linked to the account, so the letter of "Forgot the guardian code?" cannot be sent (the site no
longer mails a typed address: the child could type their own). Confirm with the guardian, outside the site, that they
are the child's guardian before running it. Kid mode stays on; the guardian's still unused links are spent. The new code
is typed twice at the prompt (never on the command line, where the shell history would keep it); the guardian then
links their e-mail in Settings with it.

    python scripts/reset_guardian_code.py <player name>
"""

import argparse
import asyncio
import getpass
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


async def main(username: str, new_code: str) -> None:
    """Replaces the guardian code of the given player."""
    from sqlalchemy import func, select, update

    from src.core.security import hash_password
    from src.db.session import AsyncSessionLocal
    from src.models.email_token import EmailToken
    from src.models.user import User
    from src.services import email_links, kid_mode, moderation

    async with AsyncSessionLocal() as db:
        user = (await db.execute(select(User).where(func.lower(User.username) == username.lower()))).scalar_one_or_none()
        if user is None:
            raise SystemExit(f"Player {username} not found")
        if user.kid_guardian_hash is None:
            raise SystemExit(f"{user.username} has no guardian code")
        kid_mode.set_guardian_code(user, await hash_password(new_code))
        await db.execute(update(EmailToken).where(
            EmailToken.user_id == user.id, EmailToken.purpose == email_links.GUARDIAN, EmailToken.used_at.is_(None),
        ).values(used_at=email_links._now()))
        moderation.log_owner_action(db, "reset_guardian", user, "reset_guardian_code.py")
        await db.commit()
        print(f"The guardian code of {user.username} is replaced; kid mode stays on.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Set a new guardian code on a child's account.")
    parser.add_argument("username")
    name = parser.parse_args().username
    code = getpass.getpass("New guardian code: ")
    from src.services.kid_mode import GUARDIAN_CODE_MAX_LENGTH, GUARDIAN_CODE_MIN_LENGTH
    if not GUARDIAN_CODE_MIN_LENGTH <= len(code) <= GUARDIAN_CODE_MAX_LENGTH:
        raise SystemExit(f"The code needs {GUARDIAN_CODE_MIN_LENGTH} to {GUARDIAN_CODE_MAX_LENGTH} characters")
    if getpass.getpass("Again: ") != code:
        raise SystemExit("The two codes differ")
    asyncio.run(main(name, code))
