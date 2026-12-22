"""
Creating an account (tasks 17.8, 23.1, 24.4; shared by the password registration and the Google sign-up of task 23.4):
the same rules whichever way a player signs up.

Order of checks: consent to the terms (terms_not_accepted, 400) and the guardian's consent for a player under 16 -> the
invite code when registration is closed (REGISTRATION_INVITE_ONLY, registration_invite_*, 403) -> a reserved name
(username_reserved) -> a name already taken case-insensitively (username_taken) -> a name that looks like a taken one
(the same skeleton, src/core/name_skeleton.py: Cyrillic look-alike letters; username_confusable, task 35.13). Answers to
two optional questions give the starting rating (src/services/onboarding.py); a player under 16 starts in kid mode with
the guardian code (src/services/kid_mode.py). The invite code is consumed in the same transaction as the account. The
registration limit per address is the routes' job (src/api/auth.py, src/api/oauth.py).

Reserved names: routes and service words (RESERVED_USERNAMES), bot and archetype ids, champion names of the archive and
names that pose as the site's staff (a staff word such as "admin" as a word of the name, src/services/username_policy.py) -
the same check is used for workshop opponent names (src/api/personalities.py).
"""

from __future__ import annotations

from fastapi import status
from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from src.core.config import settings
from src.core.errors import ApiError
from src.core.name_skeleton import name_skeleton
from src.core.security import hash_password
from src.db.session import end_reads
from src.models.user import RATING_CATEGORIES, User
from src.schemas.user import AccountFields, username_key
from src.services import beta, kid_mode, legal, product_metrics
from src.services.onboarding import starting_rating
from src.services.username_policy import ANONYMISED_NAME_PREFIX, poses_as_staff

# Names that coincide with routes (/profile/me, /profile/leaderboard ...) or impersonate the site administration.
# Compared case-insensitively.
RESERVED_USERNAMES = frozenset({
    "me", "leaderboard", "games", "matchmaking", "profile", "auth", "api", "ws",
    "admin", "administrator", "moderator", "support", "system", "root",
    "regence", "michess", "bot", "guest", "anonymous", "null", "undefined",
})


def is_reserved(username: str) -> bool:
    """
    The name cannot be taken: it coincides or only looks alike (the same skeleton - case and Cyrillic look-alike letters,
    src/core/name_skeleton.py) with a route or a service word or with a bot or archetype id, it is a champion name from
    the archive, a word of it is a staff word ("Admin_Bob"), or it starts like an anonymised account's name (deleted_<id>).
    """
    from src.api.bots import reserved_bot_usernames
    from src.db.seed import get_champion_meta

    skeleton = name_skeleton(username)
    return (
        skeleton in {name_skeleton(name) for name in (*RESERVED_USERNAMES, *reserved_bot_usernames())}
        or get_champion_meta(username) is not None  # a champion profile would shadow the account
        or poses_as_staff(username)
        or skeleton.startswith(name_skeleton(ANONYMISED_NAME_PREFIX))  # the names of anonymised accounts
    )


async def name_taken(db: AsyncSession, username: str) -> bool:
    """
    Whether the name is taken case-insensitively. username_key exists for accounts with a password; archived players from
    PGN and bots do not have it, so with them we also compare by the name itself.
    """
    result = await db.execute(select(User.id).where(or_(
        User.username_key == username_key(username),
        func.lower(User.username) == username.lower(),
    )))
    return result.first() is not None


async def looks_like_taken(db: AsyncSession, username: str) -> bool:
    """Whether another row (a player, a bot or an archive master) has a name that looks the same - the same skeleton."""
    result = await db.execute(select(User.id).where(User.username_skeleton == name_skeleton(username)).limit(1))
    return result.first() is not None


async def create_account(db: AsyncSession, fields: AccountFields, hashed_password: str,
                         email: str | None = None) -> User:
    """
    Create the player by the rules of the module docstring and return them. email is an address already confirmed (by
    the Google sign-up): it is stored at once; a password registration confirms its address later by a link.
    """
    legal.require_consent(fields.accept_terms, settings.REQUIRE_TERMS_CONSENT)
    legal.require_guardian(fields.under_16, fields.guardian_consent, fields.guardian_code)

    # Closed registration (task 24.4): without an invite code we go no further - and do not reveal whether names are taken.
    invite_code = beta.normalize_code(fields.invite_code)
    if settings.REGISTRATION_INVITE_ONLY:
        if not invite_code:
            raise ApiError(status.HTTP_403_FORBIDDEN, "registration_invite_required")
        if not await beta.invite_usable(db, invite_code):
            raise ApiError(status.HTTP_403_FORBIDDEN, "registration_invite_invalid")

    if is_reserved(fields.username):
        raise ApiError(status.HTTP_400_BAD_REQUEST, "username_reserved")
    if await name_taken(db, fields.username):
        raise ApiError(status.HTTP_400_BAD_REQUEST, "username_taken")
    if await looks_like_taken(db, fields.username):
        raise ApiError(status.HTTP_400_BAD_REQUEST, "username_confusable")

    # Starting rating from the answers (task 17.8) - in all game categories and in puzzles. Without answers - the model
    # defaults (game 1200, puzzles 1500).
    ratings: dict[str, int] = {}
    if fields.experience is not None or fields.strength is not None:
        start = starting_rating(fields.experience, fields.strength)
        ratings = {f"{c}_rating": start for c in (*RATING_CATEGORIES, "puzzle")}
    new_user = User(
        username=fields.username,
        username_key=username_key(fields.username),
        hashed_password=hashed_password,
        email=email,
        **ratings,
    )
    legal.record_consent(new_user, fields.accept_terms)
    if fields.under_16:
        await end_reads(db)  # the name checks above were reads; the hash may wait for its slot
        kid_mode.enable(new_user, await hash_password(fields.guardian_code) if fields.guardian_code else None)
    db.add(new_user)
    # The code is consumed in the same transaction as account creation. With open registration the code is optional:
    # a valid one is counted (it shows who came by invitation), an invalid one does not interfere.
    new_user.invite_id = await beta.consume_invite(db, invite_code)
    if new_user.invite_id is None and settings.REGISTRATION_INVITE_ONLY:
        await db.rollback()  # the code was exhausted or revoked between the check and consumption
        raise ApiError(status.HTTP_403_FORBIDDEN, "registration_invite_invalid")
    try:
        await db.flush()
    except IntegrityError:
        # A parallel registration took the name (in another case) or the address meanwhile - the unique keys in the DB.
        await db.rollback()
        raise await _refusal_of_conflict(db, fields.username, email) from None
    return new_user


async def _refusal_of_conflict(db: AsyncSession, username: str, email: str | None) -> ApiError:
    """
    The refusal for a new account that met a unique key of the users table (cold audit 22.12, task 39.121: every key
    answered username_taken, an address taken by a parallel Google sign-up included). Read again after the rollback - the
    other account is committed by then, it is what broke the key: email_taken when the name is still free and another
    player now has the address; username_taken otherwise (a parallel registration of the same name).
    """
    address_taken = email is not None and not await name_taken(db, username) and await db.scalar(
        select(User.id).where(User.email == email)) is not None
    if address_taken:
        return ApiError(status.HTTP_409_CONFLICT, "email_taken")    # the status the code has everywhere (email_links)
    return ApiError(status.HTTP_400_BAD_REQUEST, "username_taken")


async def finish(db: AsyncSession, user: User) -> User:
    """Commit the new account and count the registration (product_metrics), after the caller added its own rows."""
    try:
        await db.commit()
    except IntegrityError:
        username, email = user.username, user.email
        await db.rollback()
        raise await _refusal_of_conflict(db, username, email) from None
    await db.refresh(user)
    await product_metrics.record_event(db, user.id, product_metrics.REGISTERED)
    await db.commit()
    return user
