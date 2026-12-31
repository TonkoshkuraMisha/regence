"""
The club table for an outside site (task 41.34, owner's decision of 06.12.2026 - an exception to the feature freeze): a
school or a club shows its students' results on its own website. The coach makes a secret key on the club page; the
site asks GET /api/v1/public/clubs/{club_id}/table with the header X-Club-Key and gets, per student, the name, the four
ratings and the games, wins, draws and losses of the last TABLE_DAYS days - nothing else (no e-mail, messages, course
progress).

Children: a student in kid mode is in the table only after the guardian allowed it by an e-mailed link
(ClubMember.table_consent_at; the letter - src/services/email_links.request_club_table_consent, the same address and
limits as the membership consent of task 36.2b). The public API otherwise never shows children (owner decision 9.1); the
key keeps this table to the site the coach gave it to.

A consent is withdrawn by the coach (withdraw - at the guardian's request), by the child leaving the club (the membership
row goes), and by a new kid-mode period - the mode turned on or off, or a guardian code set (forget_consents), which also
spends the consent letters not yet opened.

The key: "rct_" + 32 random bytes (urlsafe); only its SHA-256 is stored (Club.table_key_hash) and it is shown to the
coach once. A new key replaces the old one; revoking it stops the table. A wrong key, no key or an unknown club answer
the same 404 club_table_unavailable, so the address does not reveal which clubs exist.
"""

from __future__ import annotations

import hashlib
import secrets
from datetime import UTC, datetime, timedelta

from sqlalchemy import or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from src.core import constant_time
from src.core.errors import ApiError, DomainError
from src.core.types import JsonObject
from src.db.session import end_reads
from src.models.club import Club, ClubMember
from src.models.game import Game
from src.models.game_outcome import GameResult
from src.models.user import User
from src.services import account_state, clubs, email_links
from src.services.played_games import finished

# The results window of the table, days (the same as the coach's progress table, clubs.ACTIVE_DAYS).
TABLE_DAYS = clubs.ACTIVE_DAYS
# The key's prefix, so a key pasted somewhere is recognisable; the random part - KEY_BYTES bytes.
KEY_PREFIX = "rct_"
KEY_BYTES = 32
# The four rating categories the table shows (User.<category>_rating).
CATEGORIES = ("bullet", "blitz", "rapid", "classical")


def _now() -> datetime:
    return datetime.now(UTC)


def key_hash(key: str) -> str:
    """The stored form of a key (SHA-256, hex)."""
    return hashlib.sha256(key.encode("utf-8")).hexdigest()


def key_matches(stored_hash: str | None, key: str | None) -> bool:
    """Whether a presented key is the club's current one (constant-time; no stored key - never)."""
    if not stored_hash or not key:
        return False
    return constant_time.same(stored_hash, key_hash(key))


async def _members(db: AsyncSession, club_id: int) -> list[tuple[User, ClubMember]]:
    """The club's students (not waiting for the membership consent, open accounts) with their membership rows."""
    rows = await db.execute(
        select(User, ClubMember).join(ClubMember, ClubMember.user_id == User.id)
        .where(ClubMember.club_id == club_id, ClubMember.pending_guardian.is_(False), *account_state.open_account())
        .order_by(User.username))
    return [(user, member) for user, member in rows.tuples().all()]


def shown(user: User, member: ClubMember) -> bool:
    """Whether a student is in the outside table: an adult always, a child only with the guardian's consent."""
    return not user.kid_mode or member.table_consent_at is not None


async def issue_key(db: AsyncSession, coach: User, club_id: int) -> JsonObject:
    """A new key for the club (the old one stops working); the key is returned once and only its hash is kept."""
    club = await clubs.coached_club(db, club_id, coach)
    key = KEY_PREFIX + secrets.token_urlsafe(KEY_BYTES)
    club.table_key_hash = key_hash(key)
    club.table_key_created_at = _now()
    created = club.table_key_created_at
    await db.commit()
    return {"key": key, "created_at": created.isoformat()}


async def revoke_key(db: AsyncSession, coach: User, club_id: int) -> None:
    """The coach stops the table: the key no longer works."""
    club = await clubs.coached_club(db, club_id, coach)
    club.table_key_hash = None
    club.table_key_created_at = None
    await db.commit()


async def status(db: AsyncSession, coach: User, club_id: int) -> JsonObject:
    """For the coach: whether a key is set and how many children the table may show."""
    club = await clubs.coached_club(db, club_id, coach)
    members = await _members(db, club.id)
    kids = [(user, member) for user, member in members if user.kid_mode]
    return {
        "allowed": [user.username for user, member in kids if member.table_consent_at is not None],
        "key_set": club.table_key_hash is not None,
        "key_created_at": club.table_key_created_at.isoformat() if club.table_key_created_at else None,
        "students": len(members),
        "kids": len(kids),
        "kids_allowed": sum(1 for _, member in kids if member.table_consent_at is not None),
        "kids_without_email": sum(1 for user, member in kids if member.table_consent_at is None and not user.email),
    }


async def ask_consents(db: AsyncSession, coach: User, club_id: int) -> JsonObject:
    """
    Letters to the guardians of the club's children not yet allowed in the table. Counted apart: letters sent, letters
    still waiting from earlier (not sent again within the resend window), children without a confirmed address (the
    guardian links one first), addresses the mail provider refused before, and letters held by the daily allowance.
    """
    club = await clubs.coached_club(db, club_id, coach)
    club_name = club.name
    waiting = [user for user, member in await _members(db, club.id) if user.kid_mode and member.table_consent_at is None]
    # In the order of the addresses' lock keys: a letter holds its address's lock (email_links._guardian_letter) until the
    # transaction commits, so two requests that ask for several addresses take them in one order (task 39.246).
    waiting.sort(key=lambda child: (email_links.address_lock_key(child.email) if child.email else -2**31 - 1, child.id))
    counts = {"asked": 0, "pending": 0, "no_email": 0, "undeliverable": 0, "limited": 0}
    for child in waiting:
        if not child.email:
            counts["no_email"] += 1
            continue
        try:
            sent = await email_links.request_club_table_consent(db, child, club_id, club_name, coach.username)
            counts["asked" if sent else "pending"] += 1
        except ApiError as exc:
            if exc.code == "club_guardian_email_required":
                counts["no_email"] += 1
            elif exc.code == "email_undeliverable":
                counts["undeliverable"] += 1
            else:
                counts["limited"] += 1
    # A pending or held letter issues no link, so its address's lock would wait for the session's end (review of 39.246).
    await end_reads(db)
    return counts


async def withdraw(db: AsyncSession, coach: User, club_id: int, username: str) -> None:
    """
    The coach takes a child out of the table - at the guardian's request, say: the consent is cleared, and a new one
    needs a new letter. Not a member - club_not_member.
    """
    club = await clubs.coached_club(db, club_id, coach)
    member = await db.scalar(select(ClubMember).join(User, User.id == ClubMember.user_id).where(
        ClubMember.club_id == club.id, User.username == username))
    if member is None:
        raise DomainError("club_not_member")
    member.table_consent_at = None
    await db.commit()


async def forget_consents(db: AsyncSession, user_id: int) -> None:
    """
    A new kid-mode period began (src/api/account.py: the mode was turned on or off, or a guardian code was set): every
    table consent of the player is cleared and the consent letters still unused are spent (without commit), so a child
    is never shown on a consent - or a letter - of an earlier period (tasks 41.34, 39.51). A reset of a forgotten guardian
    code (the guardian's own e-mail link, the owner's script) keeps the period: the same guardian goes on.
    The letters are spent before the memberships are cleared: confirm_consent locks the letter first and the membership
    second, and the same order here means the two never wait on each other (a deadlock). Either the consent commits
    first and is cleared here, or the letter is spent first and the guardian's link answers email_link_invalid.
    """
    await email_links.spend_club_table_links(db, user_id)
    await db.execute(update(ClubMember).where(ClubMember.user_id == user_id).values(table_consent_at=None))


async def confirm_consent(db: AsyncSession, token: str) -> JsonObject:
    """
    The guardian's link: the child's results may be in the club table. A link whose membership is gone - club_not_found.
    The link names the child and the club, not one membership row: a child who left and joined again is allowed by a
    still valid letter, which the guardian did open.
    """
    row = await email_links.consume_club_table_consent(db, token)
    member: ClubMember | None = await db.scalar(
        select(ClubMember).where(ClubMember.club_id == (row.subject_id or 0), ClubMember.user_id == row.user_id))
    club = await db.get(Club, row.subject_id) if row.subject_id else None
    child = await db.get(User, row.user_id)
    if member is None or club is None or child is None:
        await db.commit()  # the link is spent anyway
        raise DomainError("club_not_found")
    member.table_consent_at = _now()
    result = {"club": club.name, "username": child.username}
    await db.commit()
    return result


def _score(result: str | None, white: bool) -> str | None:
    """win / draw / loss of the player who had white (white=True) or black; None - no result."""
    if result == GameResult.DRAW:
        return "draw"
    if result == GameResult.WHITE_WINS:
        return "win" if white else "loss"
    if result == GameResult.BLACK_WINS:
        return "loss" if white else "win"
    return None


async def table(db: AsyncSession, club_id: int, key: str | None, now: datetime | None = None) -> JsonObject:
    """The table for the outside site; a wrong or missing key, or an unknown club - 404 club_table_unavailable."""
    club = await db.get(Club, club_id)
    if club is None or not key_matches(club.table_key_hash, key):
        raise DomainError("club_table_unavailable")
    since = (now or _now()) - timedelta(days=TABLE_DAYS)
    players = [user for user, member in await _members(db, club.id) if shown(user, member)]
    ids = [user.id for user in players]
    counts: dict[int, dict[str, int]] = {uid: {"games": 0, "win": 0, "draw": 0, "loss": 0} for uid in ids}
    if ids:
        games = await db.execute(
            select(Game.white_player_id, Game.black_player_id, Game.result).where(
                or_(Game.white_player_id.in_(ids), Game.black_player_id.in_(ids)),
                finished(), Game.finished_at >= since))
        for white_id, black_id, result in games.tuples().all():
            for uid, as_white in ((white_id, True), (black_id, False)):
                if uid in counts:
                    counts[uid]["games"] += 1
                    outcome = _score(result, as_white)
                    if outcome:
                        counts[uid][outcome] += 1
    return {
        "club": club.name,
        "period_days": TABLE_DAYS,
        "generated_at": (now or _now()).isoformat(),
        "players": [{
            "username": user.username,
            "ratings": {category: getattr(user, f"{category}_rating") for category in CATEGORIES},
            "games": counts[user.id]["games"], "wins": counts[user.id]["win"],
            "draws": counts[user.id]["draw"], "losses": counts[user.id]["loss"],
        } for user in players],
    }
