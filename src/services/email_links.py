# --- FILE: src/services/email_links.py ---
"""
Player e-mail and password reset (task 17.5).

* Address confirmation: the player enters an address (with the password), a one-time link is sent to it; the address is
  written to
  the profile only via the link. Until confirmed it is not recorded anywhere, so someone else's address cannot be claimed
  this way.
* Password reset: a one-time link valid for an hour is sent to a confirmed address. The response to the request is always the
  same --
  it does not reveal whether such an address exists. A new password revokes all tokens, other reset links and unconfirmed
  address letters (task 39.116; "log out everywhere" and a password change spend those too, auth_sessions).
* A forgotten guardian code (task 41.11): a link to set a new one goes to the guardian's address (see
  request_guardian_code).

Where it is stored: links -- the email_tokens table (purpose, address, expiry, used mark); the database holds only the
sha256 of the link secret, the secret itself exists only in the e-mail (while the letter waits in the mail queue its body
is sealed, task 39.24, src/services/mailer.py). Lifetimes are the settings EMAIL_VERIFY_TTL_S (a day)
and
PASSWORD_RESET_TTL_S (an hour), the site address in the link is PUBLIC_BASE_URL. E-mails are composed and sent by
src/services/mailer.py (without SMTP_HOST the e-mail is not sent but written to the log). Request limits for e-mails (per
address and per
IP, the RATE_LIMIT_EMAIL_* settings) are in the routes of src/api/account.py.
"""

from __future__ import annotations

import hashlib
import logging
import secrets
import zlib
from datetime import UTC, datetime, timedelta

from sqlalchemy import ColumnElement, func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm.attributes import set_committed_value

from src.core.config import settings
from src.core.errors import ApiError
from src.core.moments import as_utc
from src.core.security import hash_password
from src.db.dialect import xact_lock
from src.db.session import AsyncSessionLocal, db_key_broken, end_reads
from src.models.email_token import EmailToken
from src.models.user import User
from src.services import google_oauth, kid_mode, mail_suppression, mailer, password_policy

# Link purpose (email_tokens.purpose): address confirmation and password reset. A link of one purpose is not
# accepted where the other is expected.
VERIFY = "verify"
RESET = "reset"
# A guardian's consent to a child's club membership (task 36.2b); the token's subject_id is the club.
CLUB = "club"
# The guardian allows the child's results in the club table for an outside site (task 41.34); subject_id - the club.
CLUB_TABLE = "club_table"
# A new guardian code for a child's account (task 41.11, owner decision P5); the token's email is where it was sent.
GUARDIAN = "guardian"
# Consent letters are not a way to flood the guardian's mailbox (cold audit, task 39.20): asking again for the same club
# within CLUB_CONSENT_RESEND_S sends no new letter (the last one still works; short, so a lost letter can be asked for
# again soon), and one address gets at most CLUB_CONSENT_LETTERS_PER_DAY of them in a day, used ones too
# (too_many_emails), whichever club asked; each purpose (CLUB, CLUB_TABLE) counts its own.
CLUB_CONSENT_RESEND_S = 2 * 60
CLUB_CONSENT_LETTERS_PER_DAY = 5
# The advisory-lock namespace (src/db/dialect.xact_lock) of one address's guardian letters (task 39.246): the resend
# window and the daily allowance are counted under it, so a coach's double click or two requests at once send one letter
# and never go past the allowance. Keyed by the address, as the allowance is counted. Taken numbers:
# moderation.REQUEST_LOCK_NAMESPACE (3993), account_state.ACCOUNT_LOCK_NAMESPACE (3994).
GUARDIAN_LETTER_LOCK_NAMESPACE = 3995
DAY_S = 24 * 60 * 60
# The unique index of users.email (src/models/user.py: unique=True, index=True; created by migration 8af135d15cee as
# op.f("ix_users_email")): the database's last word on "one address, one player" when two confirmations race (39.227).
ADDRESS_KEY = "ix_users_email"


def normalize(email: str) -> str:
    """The address in the form used for comparison and storage: trimmed of surrounding whitespace, lower case."""
    return email.strip().lower()


def address_is(email: str) -> ColumnElement[bool]:
    """
    The filter "this player's confirmed address is email" (a normalize()d one), case-insensitively: lower(users.email)
    is what the index ix_users_email_lower holds (task 39.98), so a reset request or an address check reads one row,
    not the whole table.
    """
    return func.lower(User.email) == email


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def _now() -> datetime:
    return datetime.now(UTC)


async def _issue(db: AsyncSession, user: User, purpose: str, email: str, ttl_s: int, subject_id: int | None = None) -> str:
    """
    A new one-time link: the secret's hash and expiry are written to the database (with commit), the secret itself is
    returned for the e-mail.
    """
    token = secrets.token_urlsafe(32)
    db.add(EmailToken(user_id=user.id, purpose=purpose, token_hash=_hash(token), email=email, subject_id=subject_id,
                      expires_at=_now() + timedelta(seconds=ttl_s)))
    await db.commit()
    return token


async def _taken(db: AsyncSession, email: str, user_id: int) -> bool:
    """Whether this address is recorded (case-insensitively) in another player's profile."""
    other = await db.scalar(select(User.id).where(address_is(email), User.id != user_id))
    return other is not None


async def _refuse_undeliverable(db: AsyncSession, email: str) -> None:
    """
    The provider reported this address as permanently undeliverable or complaining (task 41.1): a letter would never
    arrive, so the player is told - 409 email_undeliverable - instead of waiting for it. Only for the player's own,
    signed-in requests; a password reset keeps its one answer for every address.
    """
    if await mail_suppression.is_suppressed(db, email):
        raise ApiError(409, "email_undeliverable")


async def request_verification(db: AsyncSession, user: User, email: str, language: str) -> None:
    """
    An e-mail with a one-time link for address confirmation. An address already confirmed by another player gets a
    notice instead of the link, and the answer is the same as for a free address (task 45.16, C-8: a 409 email_taken
    told anyone with an account whether an address was registered here).
    """
    email = normalize(email)
    await _refuse_undeliverable(db, email)
    if await _taken(db, email, user.id):
        # The reads' transaction ends before the letter (task 39.228): with the broker down mailer.send delivers by SMTP
        # directly, and the pool connection must not wait for it. The free address's branch commits in _issue.
        await end_reads(db)
        subject, body = mailer.render("address_in_use", language)
        await mailer.send(email, subject, body)
        return
    token = await _issue(db, user, VERIFY, email, settings.EMAIL_VERIFY_TTL_S)
    subject, body = mailer.render(
        "verify", language, username=user.username, hours=settings.EMAIL_VERIFY_TTL_S // 3600,
        link=f"{settings.PUBLIC_BASE_URL.rstrip('/')}/verify-email?token={token}",
    )
    await mailer.send(email, subject, body)


async def _valid_link(db: AsyncSession, token: str, purpose: str) -> EmailToken:
    """The link by the secret's hash and purpose; an unknown, already used or expired one - refusal email_link_invalid."""
    row = await db.scalar(select(EmailToken).where(EmailToken.token_hash == _hash(token), EmailToken.purpose == purpose))
    if row is None or row.used_at is not None or as_utc(row.expires_at) < _now():
        raise ApiError(400, "email_link_invalid")
    return row


async def _lock_player(db: AsyncSession, user_id: int) -> None:
    """
    The player's users row, locked until the commit (FOR NO KEY UPDATE, task 39.125) before any of their links is
    marked used. Every writer here takes the player first and the links second (review of 39.122): a password change
    holds the player and then spends the reset links, while a reset used to mark its link and then write the player - each
    waited for the other and PostgreSQL aborted one of them (40P01). Inserting a link takes only FOR KEY SHARE on the
    player, which this lock does not block. The row is read afresh (populate_existing): a player object the session
    loaded before waiting - confirm_reset reads it before the hash - must not answer the checks after the lock with what
    it said before. Pending changes are flushed first, explicitly: the sessions run with autoflush=False
    (src/db/session.py), and populate_existing would otherwise overwrite a change made to the player before this call
    with the stored row - a new password hash, kid mode, a deletion request answered success and stored nothing (cold
    audit 23.12.2026, task 39.140). The flush writes the player's row first, so the order "player, then links" holds.
    """
    await db.flush()
    await db.execute(select(User).where(User.id == user_id).with_for_update(key_share=True)
                     .execution_options(populate_existing=True))


async def _consume(db: AsyncSession, token: str, purpose: str) -> EmailToken:
    """
    Marks a link used and returns it (without commit -- the caller does that). An unknown, already used or expired link
    -- refusal 400 email_link_invalid. The mark is one conditional UPDATE (used_at IS NULL and not expired), not a read
    and a write: of two parallel uses of one link only the first finds the row, the second waits for its commit and then
    finds it used (review of #532; it covers password reset and club consent too). The link's player is locked first
    (_lock_player: the player, then the links, in every writer).
    """
    owner = await db.scalar(select(EmailToken.user_id).where(EmailToken.token_hash == _hash(token),
                                                             EmailToken.purpose == purpose))
    if owner is None:
        raise ApiError(400, "email_link_invalid")
    await _lock_player(db, owner)
    now = _now()
    row_id = await db.scalar(
        update(EmailToken)
        .where(EmailToken.token_hash == _hash(token), EmailToken.purpose == purpose, EmailToken.used_at.is_(None),
               EmailToken.expires_at > now)
        .values(used_at=now)
        .returning(EmailToken.id)
        .execution_options(synchronize_session=False)
    )
    if row_id is None:
        raise ApiError(400, "email_link_invalid")
    row = await db.get(EmailToken, row_id, populate_existing=True)
    assert row is not None  # just updated in this transaction
    return row


async def confirm_verification(db: AsyncSession, token: str) -> User:
    """
    Following the link from the e-mail: the address is written to the profile. An invalid, expired or already used
    link -- refusal. If another player confirmed the address before the link was followed -- refusal email_taken; so is
    the second of two players confirming the same address at once, refused by the unique key (task 39.227).
    A new address that replaces a confirmed one is told to the old one (task 39.126, review of 39.116): an intruder who
    followed a link before the owner shut them out has moved the account to their own address, and the owner learns it
    there - the new address masked, no link, in the player's interface language.
    """
    row = await _consume(db, token, VERIFY)
    user = await db.get(User, row.user_id)
    if user is None or user.deleted_at is not None:
        raise ApiError(400, "email_link_invalid")
    if await _taken(db, row.email, user.id):
        raise ApiError(409, "email_taken")
    previous, player_id = user.email, user.id
    user.email = row.email
    if previous and normalize(previous) != row.email:
        await google_oauth.forget_identities(db, user.id)   # a change of the sign-in secrets (task 39.117)
    try:
        await db.commit()
    except IntegrityError as exc:
        if not db_key_broken(exc, ADDRESS_KEY):
            raise
        # Another player's confirmation of this address committed after the _taken check above: each confirmation
        # holds only its own player's row, so the unique key is what decides (task 39.227). Rolled back, this link is
        # not spent - following it again is answered the same way, like the _taken refusal above. The rollback expires
        # the loaded rows, so nothing of them is read after it.
        await db.rollback()
        logging.getLogger(__name__).info("Address confirmation lost a race for the address: player %s", player_id)
        raise ApiError(409, "email_taken") from exc
    if previous and normalize(previous) != row.email:
        await _tell_old_address(previous, user, "address_changed", address=masked(row.email))
    return user


async def remove_address(db: AsyncSession, user: User) -> None:
    """
    Unbind the player's address (the caller checked the password or the guardian code): the reset and confirmation
    letters already sent are spent (task 39.88), and the address hears of it (review of task 39.126) - else an intruder
    could unlink the owner's address and bind their own after it with nobody told.
    """
    await spend_unused(db, user.id, RESET, VERIFY)
    previous = user.email
    user.email = None
    if user.kid_guardian_hash is None:
        # The password proved it: a change of the sign-in secrets unlinks Google (task 39.117). On an account with a
        # guardian code the code proved it, and a child's account made with Google knows no password - unlinked, it
        # would keep no way in at all (review of 39.117), so Google stays there.
        await google_oauth.forget_identities(db, user.id)
    await db.commit()
    if previous:
        await _tell_old_address(previous, user, "address_removed")


async def _tell_old_address(previous: str, user: User, kind: mailer.Kind, **params: str) -> None:
    """The notice to an address the account no longer has (task 39.126): no link, the player's interface language."""
    subject, body = mailer.render(kind, user.language or "en", username=user.username, **params)
    await mailer.send(previous, subject, body)


async def request_reset_detached(email: str, language: str) -> None:
    """
    request_reset in its own session, run after the answer has gone (src/api/account.py, a background task - task
    43.15, P2-23): an address with an account used to answer later than one without (a token written, a letter queued),
    and the time told whether the address was registered. Now both answer at once; a failure is logged, never shown.
    """
    try:
        async with AsyncSessionLocal() as db:
            await request_reset(db, email, language)
    except Exception:
        logging.getLogger(__name__).exception("A password reset letter could not be prepared")


async def request_reset(db: AsyncSession, email: str, language: str) -> None:
    """An e-mail with a reset link if the address is confirmed on a live account; otherwise nothing (and the same response)."""
    email = normalize(email)
    user = await db.scalar(select(User).where(address_is(email), User.deleted_at.is_(None)))
    if user is None:
        return
    token = await _issue(db, user, RESET, email, settings.PASSWORD_RESET_TTL_S)
    subject, body = mailer.render(
        "reset", language, username=user.username, hours=max(1, settings.PASSWORD_RESET_TTL_S // 3600),
        link=f"{settings.PUBLIC_BASE_URL.rstrip('/')}/reset-password?token={token}",
    )
    await mailer.send(email, subject, body)


async def spend_unused(db: AsyncSession, user_id: int, *purposes: str) -> None:
    """
    Spends the player's still unused links of these purposes (without commit): a letter sent before a password change or
    before the address was unbound must not work after it (task 39.88). The player is locked first (_lock_player).
    """
    await _lock_player(db, user_id)
    await db.execute(update(EmailToken).where(
        EmailToken.user_id == user_id, EmailToken.purpose.in_(purposes), EmailToken.used_at.is_(None),
    ).values(used_at=_now()).execution_options(synchronize_session=False))


async def confirm_reset(db: AsyncSession, token: str, new_password: str) -> User:
    """
    A new password via the link from the e-mail: the hash is replaced, all the player's tokens and other reset links are
    revoked, open connections are closed. The link works only while the account still has the address it was sent to
    (task 39.88, like confirm_guardian_code): an address unbound or replaced since then makes it email_link_invalid.
    A common password or the player's own name is refused first (400 password_too_common, task 41.30) - the link is then
    not consumed and can be used again with another password.
    """
    # The link is checked first (a junk token must not take a hashing slot - independent review of #494), the read
    # ends, then the slow hash runs with no connection held, and only then the link is consumed (checked again).
    link = await _valid_link(db, token, RESET)
    owner = await db.get(User, link.user_id)
    # A common password or the player's own name is refused before the slow hash (task 41.30); the link stays unused.
    password_policy.ensure_acceptable(new_password, owner.username if owner else None)
    await end_reads(db)
    hashed = await hash_password(new_password)
    row = await _consume(db, token, RESET)
    user = await db.get(User, row.user_id)
    if user is None or user.deleted_at is not None:
        raise ApiError(400, "email_link_invalid")
    if user.email is None or normalize(user.email) != row.email:
        raise ApiError(400, "email_link_invalid")
    from src.services import auth_sessions, web_push

    user.hashed_password = hashed
    await auth_sessions.bump_token_version(db, user)  # one more than the stored version, not the read one (39.122)
    # A reset after a leak signs every device out - their push subscriptions too (task 39.63).

    await web_push.forget_all(db, user.id)
    # The player's other reset links are no longer valid, nor an address letter asked for before the reset (task 39.116,
    # as revoke_everywhere): a reset answers a leak, and an intruder's pending address must not bind afterwards.
    await spend_unused(db, user.id, RESET, VERIFY)
    # A Google account linked by an intruder's address no longer signs in (task 39.117, owner decision 22.12.2026).
    await google_oauth.forget_identities(db, user.id)
    await db.commit()
    from src.services.connection_manager import manager

    await manager.revoke_sessions(user.id)
    # The signed-in devices and their refresh keys go too, like "log out everywhere" (task 51.8).
    await auth_sessions.forget_all_after_revoke(user.id)
    return user


def masked(email: str) -> str:
    """The address as the child's page shows it, so a stranger at the screen does not read it whole: "pa***@example.org"."""
    name, _, domain = email.partition("@")
    return f"{name[:2]}***@{domain}" if domain else "***"


async def request_club_consent(db: AsyncSession, user: User, club_id: int, club: str, coach: str) -> str:
    """
    A letter to the account's confirmed address with a one-time link (on a child's account only the guardian code binds
    or changes that address, src/api/account.py, and a child's Google address is not recorded at sign-up - task 39.2)
    that confirms the child's membership of the club; returns the masked address. No confirmed address - refusal
    club_guardian_email_required (the guardian links and confirms it in the settings first). A fresh letter for the same
    club is not sent again for CLUB_CONSENT_RESEND_S, and an address gets at most CLUB_CONSENT_LETTERS_PER_DAY.
    """
    email, _ = await _guardian_letter(db, user, club_id, CLUB, "club_consent", "/clubs/guardian", club=club, coach=coach)
    return email


async def request_club_table_consent(db: AsyncSession, user: User, club_id: int, club: str, coach: str) -> bool:
    """
    The guardian's letter for the club table on an outside site (task 41.34): the same address and refusals as the
    membership consent (request_club_consent), its own purpose CLUB_TABLE, daily allowance and page
    /clubs/table-consent. Returns whether a letter went out (False - one sent recently still waits, not sent again).
    """
    _, sent = await _guardian_letter(db, user, club_id, CLUB_TABLE, "club_table_consent", "/clubs/table-consent",
                                     club=club, coach=coach)
    return sent


def address_lock_key(email: str) -> int:
    """
    The 32-bit key of an address for xact_lock (pg_advisory_xact_lock takes two integers): its CRC-32, shifted into the
    signed range. Two addresses that share a key only wait for each other; nothing is refused because of it.
    """
    return zlib.crc32(email.encode()) - 2**31


async def _guardian_letter(db: AsyncSession, user: User, club_id: int, purpose: str, kind: mailer.Kind, path: str,
                           **params: str) -> tuple[str, bool]:
    """
    A guardian's consent letter about a club (purpose CLUB or CLUB_TABLE): the masked address and whether a letter went
    out. Each purpose has its own resend window and daily allowance, so table letters never use up the membership ones.
    The address's letters are counted and issued under its lock (task 39.246: "check, then write" let a double click send
    two); the lock ends with the commit of the new link (_issue) or with the caller's transaction. A caller that asks for
    several addresses in one transaction asks in their order (club_table.ask_consents), so two never wait in a circle.
    """
    if not user.email:
        raise ApiError(409, "club_guardian_email_required")
    await xact_lock(db, GUARDIAN_LETTER_LOCK_NAMESPACE, address_lock_key(user.email))
    # A letter's issue time is its expiry minus the lifetime (expires_at is written by this module's clock).
    ttl = timedelta(seconds=settings.CLUB_CONSENT_TTL_S)
    issued_after = _now() + ttl
    recent = select(func.count(EmailToken.id)).where(EmailToken.purpose == purpose)
    if await db.scalar(recent.where(EmailToken.user_id == user.id, EmailToken.subject_id == club_id,
                                    EmailToken.used_at.is_(None),
                                    EmailToken.expires_at > issued_after - timedelta(seconds=CLUB_CONSENT_RESEND_S))):
        return masked(user.email), False
    if (await db.scalar(recent.where(EmailToken.email == user.email,
                                     EmailToken.expires_at > issued_after - timedelta(seconds=DAY_S)))
            or 0) >= CLUB_CONSENT_LETTERS_PER_DAY:
        raise ApiError(429, "too_many_emails")
    await _refuse_undeliverable(db, user.email)
    token = await _issue(db, user, purpose, user.email, settings.CLUB_CONSENT_TTL_S, subject_id=club_id)
    subject, body = mailer.render(
        kind, user.language or "en", username=user.username, days=settings.CLUB_CONSENT_TTL_S // 86400,
        link=f"{settings.PUBLIC_BASE_URL.rstrip('/')}{path}?token={token}", **params,
    )
    await mailer.send(user.email, subject, body)
    return masked(user.email), True


async def consume_club_consent(db: AsyncSession, token: str) -> EmailToken:
    """The guardian's link: marked used (without commit); unknown, used or expired - 400 email_link_invalid."""
    return await _consume(db, token, CLUB)


async def consume_club_table_consent(db: AsyncSession, token: str) -> EmailToken:
    """The guardian's club-table link (task 41.34): marked used (without commit); a bad one - 400 email_link_invalid."""
    return await _consume(db, token, CLUB_TABLE)


async def spend_club_table_links(db: AsyncSession, user_id: int) -> None:
    """
    Spends the player's still unused club-table consent links (task 39.51): a kid-mode period ended or began, and a letter
    sent in the earlier one - maybe to another guardian - must not give consent in this one. The caller commits. The
    player is locked first (_lock_player).
    """
    await _lock_player(db, user_id)
    await db.execute(update(EmailToken).where(
        EmailToken.user_id == user_id, EmailToken.used_at.is_(None), EmailToken.purpose == CLUB_TABLE,
    ).values(used_at=_now()).execution_options(synchronize_session=False))


async def forget_unguarded_address(db: AsyncSession, user: User) -> None:
    """
    A guardian code is set on an account for the first time (cold audit 04.12.2026, task 39.21): the address bound until
    now was bound with the child's password, so it may be the child's own - and from now on it receives the guardian's
    letters (a forgotten guardian code, club consent). It is forgotten, and the account's still unused
    address-confirmation and club-consent links are spent, as migration d8a4c2e6f9b3 did once for the accounts of that
    day; so are guardian links left from an earlier code. The guardian binds their own address in Settings with the
    guardian code. The caller commits. Google stays linked, as on every guardian-code account (remove_address, task
    39.117): a child made with Google knows no password and would keep no way in.

    Order and form matter (review of 39.21): the player is locked first (_lock_player, as every link writer, review of
    39.122) - a confirmation racing this request locks the player before its link too, so it either finishes before
    (and its address is erased below) or finds the link used - and the address is erased by a plain UPDATE of the row,
    not through the loaded object, which may still say None from before a confirmation that committed meanwhile (the
    ORM would then write nothing).
    """
    await _lock_player(db, user.id)
    await db.execute(update(EmailToken).where(
        EmailToken.user_id == user.id, EmailToken.used_at.is_(None), EmailToken.purpose.in_((VERIFY, CLUB, GUARDIAN)),
    ).values(used_at=_now()).execution_options(synchronize_session=False))
    await db.execute(update(User).where(User.id == user.id).values(email=None)
                     .execution_options(synchronize_session=False))
    set_committed_value(user, "email", None)


async def request_guardian_code(db: AsyncSession, user: User) -> str:
    """
    A forgotten guardian code (task 41.11): a letter with a one-time link to set a new one; returns the masked address.
    It goes only to the account's confirmed address, which on a child's account only the guardian code binds (task 39.2).
    An account without one is refused (guardian_email_required): a typed address let the child, signed in on their own
    account, send the link to their own mailbox and turn kid mode off (owner decision of 04.12.2026, task 39.21, which
    replaces decision P5). Such a code is reset by the owner (scripts/reset_guardian_code.py). No guardian code on the
    account - guardian_code_not_set.
    """
    if user.kid_guardian_hash is None:
        raise ApiError(409, "guardian_code_not_set")
    if not user.email:
        raise ApiError(409, "guardian_email_required")
    target = normalize(user.email)
    await _refuse_undeliverable(db, target)
    token = await _issue(db, user, GUARDIAN, target, settings.PASSWORD_RESET_TTL_S)
    subject, body = mailer.render(
        "guardian_code", user.language or "en", username=user.username,
        hours=max(1, settings.PASSWORD_RESET_TTL_S // 3600),
        link=f"{settings.PUBLIC_BASE_URL.rstrip('/')}/guardian-code?token={token}",
    )
    await mailer.send(target, subject, body)
    return masked(target)


async def confirm_guardian_code(db: AsyncSession, token: str, new_code: str) -> User:
    """
    The guardian's link: the new code replaces the old one, kid mode stays on, the player's other such links are spent.
    A link to an address the account no longer has (or never had: a letter to a typed address from before task 39.21) -
    refusal email_link_invalid. The slow hash runs between the check and the consumption, with no
    connection held, as in confirm_reset.
    """
    await _valid_link(db, token, GUARDIAN)
    await end_reads(db)
    hashed = await hash_password(new_code)
    row = await _consume(db, token, GUARDIAN)
    user = await db.get(User, row.user_id)
    if user is None or user.deleted_at is not None or user.kid_guardian_hash is None:
        raise ApiError(400, "email_link_invalid")
    if user.email is None or normalize(user.email) != row.email:
        raise ApiError(400, "email_link_invalid")
    kid_mode.set_guardian_code(user, hashed)
    await spend_unused(db, user.id, GUARDIAN)
    await db.commit()
    return user
