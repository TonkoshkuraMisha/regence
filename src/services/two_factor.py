"""
Two-step sign-in (task 35.13, standard section 10: "2FA mandatory for moderators and administrators").

Any player may turn it on; a moderator must: without it the moderator role gives no powers (acts_as_moderator, used by
every moderator check). The second step is a code from an authenticator app (TOTP, src/core/totp.py) or one of the
recovery codes shown once when it is turned on.

Moderator powers (cold audit 03.12.2026, task 39.1): turning the second step on needs only a session, so a password
thief could turn it on with their own app. The role therefore acts only with the very setup the owner endorsed on
appointment (appoint_moderator, run by scripts/make_moderator.py, copies totp_enabled_at into
users.moderator_two_factor_at); a setup made later - after turning it off, or by someone else - gives no powers until
the owner appoints again (moderator_appointment_required).

Rules:
- Setup is two steps: begin_setup stores a new secret (encrypted, src/core/secret_box.py) and returns it with the
  otpauth:// link; confirm_setup turns it on only after a correct code, so a mistyped secret never locks the player out.
  Both write conditionally on the state the request read (task 39.18): two parallel confirmations turn it on once and the
  stored recovery codes are the ones the winner shows; a setup racing a confirmation cannot overwrite the secret of a
  setup that is already on. The loser gets two_factor_already_on (or two_factor_invalid when the setup it checked the
  code against was replaced meanwhile).
- A code is accepted once: the last accepted time step is kept (users.totp_last_step) and an older or equal one is refused.
  The acceptance is a conditional UPDATE in the database (consume_code, task 39.5): two parallel sign-ins with the same
  code, or the same recovery code, get exactly one success - the row's current value decides, not what each request read.
- RECOVERY_CODES codes of RECOVERY_CODE_LENGTH characters; only their SHA-256 hashes are stored (users.totp_recovery,
  a JSON list); a used one is removed.
- Turning it off needs the password and a code (the route checks the password).
- Password sign-in asks for the code (src/api/auth.py); Google sign-in is refused for such an account
  (two_factor_use_password), because it would skip the second step.
Data: the users columns totp_secret_enc, totp_enabled_at, totp_last_step, totp_recovery. Refusals are codes of
src/core/errors.py.
"""

import hashlib
import json
import secrets
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm.attributes import flag_modified, set_committed_value

from src.core import secret_box, totp
from src.core.errors import DomainError
from src.core.types import JsonObject
from src.db import redis as redis_module
from src.models.user import User

# How many recovery codes are issued when two-step sign-in is turned on, and their length (letters and digits without
# the look-alikes 0/o, 1/l/i).
RECOVERY_CODES = 8
RECOVERY_CODE_LENGTH = 10
# How long a new setup started after a key rotation waits for its confirming code (begin_setup), seconds.
PENDING_SETUP_S = 15 * 60
# How many times a recovery code is retried when another code of the same player was spent at the same moment; after
# that the code is refused (fail-closed: three parallel recovery sign-ins on one account are not a real case).
RECOVERY_RETRIES = 3
_RECOVERY_ALPHABET = "abcdefghjkmnpqrstuvwxyz23456789"
# The columns of one two-step setup: what clear() and disable() forget together (the endorsement goes with the setup).
SETUP_COLUMNS = ("totp_secret_enc", "totp_enabled_at", "totp_last_step", "totp_recovery", "moderator_two_factor_at")


def is_on(user: User) -> bool:
    """Whether the player's sign-in asks for a second step."""
    return user.totp_enabled_at is not None


def is_endorsed(user: User) -> bool:
    """Whether the current two-step setup is the one the owner endorsed when appointing the moderator."""
    return is_on(user) and user.moderator_two_factor_at is not None and user.moderator_two_factor_at == user.totp_enabled_at


def acts_as_moderator(user: User | None) -> bool:
    """The moderator role counts only with the endorsed two-step setup (a password thief's own setup gives no powers)."""
    return user is not None and bool(user.is_moderator) and is_endorsed(user)


def require_moderator(user: User) -> None:
    """The moderator check of every moderator action: moderator_only for a player without the role,
    moderator_two_factor_required for a moderator who has not turned two-step sign-in on yet,
    moderator_appointment_required for a setup the owner has not endorsed (made after the appointment)."""
    if not user.is_moderator:
        raise DomainError("moderator_only")
    if not is_on(user):
        raise DomainError("moderator_two_factor_required")
    if not is_endorsed(user):
        raise DomainError("moderator_appointment_required")


def appoint_moderator(user: User) -> None:
    """
    Grants the role and endorses the player's current two-step setup (scripts/make_moderator.py; the owner confirms
    with the person that the setup is theirs). Refused with moderator_two_factor_required while it is off. The caller
    commits.
    """
    if not is_on(user):
        raise DomainError("moderator_two_factor_required")
    user.is_moderator = True
    user.moderator_two_factor_at = user.totp_enabled_at


def dismiss_moderator(user: User) -> None:
    """Takes the role away and forgets the endorsed setup. The caller commits."""
    user.is_moderator = False
    user.moderator_two_factor_at = None


def status(user: User) -> JsonObject:
    """What the settings page shows: on or off, whether the role requires it, recovery codes left."""
    return {
        "enabled": is_on(user),
        "required": bool(user.is_moderator),
        "recovery_left": len(_recovery_hashes(user)),
    }


def _hash(code: str) -> str:
    return hashlib.sha256(_normalize(code).encode()).hexdigest()


def _normalize(code: str) -> str:
    return code.strip().lower().replace("-", "").replace(" ", "")


def _recovery_hashes(user: User) -> list[str]:
    return json.loads(user.totp_recovery) if user.totp_recovery else []


def _new_recovery_codes() -> list[str]:
    codes = []
    for _ in range(RECOVERY_CODES):
        raw = "".join(secrets.choice(_RECOVERY_ALPHABET) for _ in range(RECOVERY_CODE_LENGTH))
        codes.append(f"{raw[:5]}-{raw[5:]}")
    return codes


def _secret_of(user: User) -> str | None:
    """The player's authenticator secret, or None (none stored, or unreadable - logged with the player's id)."""
    if not user.totp_secret_enc:
        return None
    return secret_box.open_sealed(user.totp_secret_enc, owner=f"user {user.id}")


def _pending_key(user_id: int) -> str:
    return f"two_factor:pending:{user_id}"


async def begin_setup(db: AsyncSession, user: User) -> JsonObject:
    """
    A new secret for the authenticator app: the secret itself (to type in) and the otpauth:// link (to open or scan).
    Refused while two-step sign-in is on - unless its secret can no longer be read (SECRET_KEY rotated, task 39.7). Then
    the new secret waits in Redis for PENDING_SETUP_S and the old setup stays in force - sign-in still needs a recovery
    code - until confirm_setup swaps it (review of #520: clearing it here left the account without a second step
    between the two calls, or for good if the setup was abandoned).
    """
    secret = totp.new_secret()
    if is_on(user):
        if _secret_of(user) is not None:
            raise DomainError("two_factor_already_on")
        await redis_module.redis_client.set(_pending_key(user.id), secret_box.seal(secret), ex=PENDING_SETUP_S)
    else:
        # Only while it is still off in the row, not just in the object this request loaded: a confirmation that won
        # meanwhile keeps its secret (otherwise the player's app no longer matches and only a recovery code gets in).
        sealed = secret_box.seal(secret)
        written = await db.execute(update(User).where(User.id == user.id, User.totp_enabled_at.is_(None))
                                   .values(totp_secret_enc=sealed).execution_options(synchronize_session=False))
        await db.commit()
        if _rowcount(written) != 1:
            raise DomainError("two_factor_already_on")
        set_committed_value(user, "totp_secret_enc", sealed)
    return {"secret": secret, "otpauth_uri": totp.otpauth_uri(secret, user.username)}


async def confirm_setup(db: AsyncSession, user: User, code: str, now: datetime | None = None) -> list[str]:
    """
    Turns two-step sign-in on after a correct code and returns the recovery codes (shown once, only hashes kept). For a
    setup started after a key rotation (begin_setup) the pending secret replaces the unreadable one only here: the old
    setup is cleared at this moment (a moderator is appointed again), never before.
    """
    renewing = is_on(user)
    read_secret = user.totp_secret_enc
    if renewing:
        pending = await redis_module.redis_client.get(_pending_key(user.id)) if _secret_of(user) is None else None
        if pending is None:
            raise DomainError("two_factor_already_on")
        secret = secret_box.open_sealed(pending, owner=f"user {user.id}")
    else:
        secret = _secret_of(user)
    if secret is None:
        raise DomainError("two_factor_not_set_up")
    moment = now or datetime.now(UTC)
    step = totp.matching_step(secret, code, moment.timestamp())
    if step is None:
        raise DomainError("two_factor_invalid")
    codes = _new_recovery_codes()
    values: dict[str, Any] = {"totp_enabled_at": moment, "totp_last_step": step,
                              "totp_recovery": json.dumps([_hash(c) for c in codes])}
    if renewing:
        # The new secret replaces the unreadable one; the old endorsement goes with it (as clear() does).
        values |= {"totp_secret_enc": secret_box.seal(secret), "moderator_two_factor_at": None}
    # Compare-and-swap on what this request read (task 39.18): the secret it checked the code against, and the on/off
    # state. Of two parallel confirmations one writes; the other's recovery codes would otherwise be shown but not kept.
    was_on = User.totp_enabled_at.is_not(None) if renewing else User.totp_enabled_at.is_(None)
    written = await db.execute(update(User).where(User.id == user.id, User.totp_secret_enc == read_secret, was_on)
                               .values(**values).execution_options(synchronize_session=False))
    await db.commit()
    if _rowcount(written) != 1:
        now_on = await db.scalar(select(User.totp_enabled_at.is_not(None)).where(User.id == user.id))
        await db.commit()
        # On now: another request turned it on (or renewed it) first. Still off: the setup this code was checked against
        # was replaced by a newer begin_setup, so for the current secret the code is wrong.
        raise DomainError("two_factor_already_on" if now_on else "two_factor_invalid")
    if renewing:
        await redis_module.redis_client.delete(_pending_key(user.id))
    for column, value in values.items():
        set_committed_value(user, column, value)
    return codes


async def consume_code(db: AsyncSession, user: User, code: str, now: datetime | None = None) -> bool:
    """
    Whether the second step passes, spending the code atomically (task 39.5): an authenticator code moves
    users.totp_last_step forward only if the row still holds an earlier step; a recovery code is removed only if the
    row's list is still the one read (compare-and-swap, re-read and retried when another code was spent meanwhile).
    A request that loses the race gets False. Commits the spent code.
    """
    secret = _secret_of(user)
    if secret is not None:
        step = totp.matching_step(secret, code, (now or datetime.now(UTC)).timestamp())
        if step is not None:
            moved = await db.execute(update(User).where(
                User.id == user.id, or_(User.totp_last_step.is_(None), User.totp_last_step < step),
            ).values(totp_last_step=step).execution_options(synchronize_session=False))
            await db.commit()
            if _rowcount(moved) == 1:
                set_committed_value(user, "totp_last_step", step)
                return True
            return False
    digest = _hash(code)
    for _ in range(RECOVERY_RETRIES):
        current = await db.scalar(select(User.totp_recovery).where(User.id == user.id))
        hashes = json.loads(current) if current else []
        if digest not in hashes:
            await db.commit()
            return False
        hashes.remove(digest)
        spent = await db.execute(update(User).where(User.id == user.id, User.totp_recovery == current)
                                 .values(totp_recovery=json.dumps(hashes)).execution_options(synchronize_session=False))
        await db.commit()
        if _rowcount(spent) == 1:
            set_committed_value(user, "totp_recovery", json.dumps(hashes))
            return True
    return False


def _rowcount(result: Any) -> int:
    """The rows an UPDATE changed (the async Result exposes it on the cursor result)."""
    return int(getattr(result, "rowcount", 0) or 0)


async def disable(db: AsyncSession, user: User, code: str, now: datetime | None = None) -> None:
    """
    Turns two-step sign-in off after a correct code (the password is checked by the route). Only the setup whose code
    was spent is forgotten (task 39.18): a renewal confirmed meanwhile, with recovery codes just shown, stays on and this
    request gets two_factor_invalid.
    """
    if not is_on(user):
        raise DomainError("two_factor_not_set_up")
    read_secret = user.totp_secret_enc
    if not await consume_code(db, user, code, now):
        raise DomainError("two_factor_invalid")
    forgotten = await db.execute(update(User).where(User.id == user.id, User.totp_secret_enc == read_secret)
                                 .values(dict.fromkeys(SETUP_COLUMNS)).execution_options(synchronize_session=False))
    await db.commit()
    if _rowcount(forgotten) != 1:
        raise DomainError("two_factor_invalid")
    for column in SETUP_COLUMNS:
        set_committed_value(user, column, None)


def clear(user: User) -> None:
    """
    Forgets the secret, the recovery codes, the state and the moderator endorsement (a new setup needs a new one) - the
    account deletion and the owner's reset. Every column is written even when the loaded object already held None: a
    confirmation that committed after this object was read must not leave its columns behind (task 39.18).
    """
    for column in SETUP_COLUMNS:
        setattr(user, column, None)
        flag_modified(user, column)
