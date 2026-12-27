"""
Sign-in with Lichess on a real PostgreSQL (task 55.2, src/services/lichess_oauth.py; mini-spec - docs/RESEARCH.md,
"Sign-in with Lichess: mini-spec (task 55.1)"). What only real row locks and unique keys prove:

- two players linking one Lichess account at once: exactly one gets it, the other is refused oauth_identity_taken;
- two sign-ups of one Lichess account at once (two tabs): the second meets the unique key, oauth_already_registered;
- a link racing a password change (which takes the player's row, moves token_version and unlinks every provider, as
  auth_sessions.write_password and oauth_flow.forget_identities do): in either order no Lichess identity survives -
  the link waits for the change and finds the version moved, or commits first and is removed by it.
"""
import asyncio
import os

import pytest
from sqlalchemy import func, select, update

from src.core.errors import DomainError
from src.models.oauth import OAuthIdentity
from src.models.user import User
from src.services import lichess_oauth, oauth_flow

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(not os.getenv("TEST_DATABASE_URL"), reason="TEST_DATABASE_URL not set (real PostgreSQL required)"),
]

SUBJECT = "knightrider"


async def _players(pg, *names: str) -> list[int]:
    async with pg() as db:
        players = [User(username=name, hashed_password="x", email=f"{name}@example.com") for name in names]
        db.add_all(players)
        await db.commit()
        return [player.id for player in players]


async def _identities(pg) -> list[tuple[str, int]]:
    async with pg() as db:
        return [(row.subject, row.user_id) for row in (await db.execute(select(OAuthIdentity))).scalars()]


async def _link(pg, user_id: int, version: int = 0) -> str:
    async with pg() as db:
        try:
            await lichess_oauth.link_existing(db, user_id, version, SUBJECT)
        except DomainError as exc:
            return exc.code
        return "linked"


async def test_two_players_linking_one_lichess_account_at_once(pg):
    for round_ in range(5):
        ids = await _players(pg, f"first{round_}", f"second{round_}")
        results = await asyncio.gather(*(_link(pg, user_id) for user_id in ids))
        assert sorted(results) == ["linked", "oauth_identity_taken"]
        assert len(await _identities(pg)) == 1
        async with pg() as db:
            await db.execute(OAuthIdentity.__table__.delete())
            await db.commit()


async def test_two_signups_of_one_lichess_account_at_once(pg):
    ids = await _players(pg, "tab_one", "tab_two")

    async def sign_up(user_id: int) -> str:
        async with pg() as db:
            user = await db.get(User, user_id)
            try:
                await oauth_flow.link(db, user, "lichess", SUBJECT)
                await db.commit()
            except DomainError as exc:
                return exc.code
            return "linked"

    assert sorted(await asyncio.gather(*(sign_up(user_id) for user_id in ids))) == [
        "linked", "oauth_already_registered"]
    async with pg() as db:
        assert await db.scalar(select(func.count()).select_from(OAuthIdentity)) == 1


async def _change_password(pg, user_id: int, hold_s: float) -> None:
    """A password change as auth_sessions.write_password and the route do it: the row, a new version, unlink all."""
    async with pg() as db:
        await db.execute(select(User.id).where(User.id == user_id).with_for_update(key_share=True))
        await asyncio.sleep(hold_s)
        await db.execute(update(User).where(User.id == user_id).values(token_version=User.token_version + 1))
        await oauth_flow.forget_identities(db, user_id)
        await db.commit()


@pytest.mark.parametrize("change_first", [True, False])
async def test_a_link_racing_a_password_change_never_survives_it(pg, change_first):
    [user_id] = await _players(pg, f"racer_{change_first}")
    if change_first:
        change = asyncio.create_task(_change_password(pg, user_id, hold_s=0.3))
        await asyncio.sleep(0.1)  # the change holds the row
        assert await _link(pg, user_id) == "oauth_expired"
        await change
    else:
        async def link_slowly() -> str:
            async with pg() as db:
                await db.execute(select(User.id).where(User.id == user_id).with_for_update(key_share=True))
                await asyncio.sleep(0.3)
                await lichess_oauth.link_existing(db, user_id, 0, SUBJECT)
                return "linked"

        link = asyncio.create_task(link_slowly())
        await asyncio.sleep(0.1)  # the link holds the row; the change waits for it, then removes what it wrote
        await _change_password(pg, user_id, hold_s=0)
        assert await link == "linked"
    assert await _identities(pg) == []


async def _unlink(pg, user_id: int, provider: str) -> str:
    async with pg() as db:
        user = await db.get(User, user_id)
        try:
            await oauth_flow.unlink(db, user, provider)
        except DomainError as exc:
            return exc.code
        return "unlinked"


async def test_two_unlinks_at_once_never_leave_an_account_without_a_way_in(pg):
    """
    Review of 55.2: an account with no address signs in with Google and Lichess; unlinking both at once must keep one.
    Without the player's row lock each unlink counts the other provider and both delete.
    """
    for round_ in range(5):
        async with pg() as db:
            player = User(username=f"nomail{round_}", hashed_password="x", email=None)
            db.add(player)
            await db.flush()
            db.add_all([OAuthIdentity(provider="google", subject=f"g-{round_}", user_id=player.id),
                        OAuthIdentity(provider="lichess", subject=f"l-{round_}", user_id=player.id)])
            await db.commit()
            user_id = player.id
        results = await asyncio.gather(_unlink(pg, user_id, "google"), _unlink(pg, user_id, "lichess"))
        assert sorted(results) == ["oauth_last_method", "unlinked"]
        async with pg() as db:
            left = await db.scalar(select(func.count()).select_from(OAuthIdentity)
                                   .where(OAuthIdentity.user_id == user_id))
        assert left == 1
