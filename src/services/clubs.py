"""
Coaching clubs (task 25.3, owner decision 28.11.2026: no tariff - the coach's tools are free for everyone): a coach
opens a club, students join it with the invite code, the coach gives homework made of the site's exercises and sees each
student's progress.

Flow. The coach creates a club (a name and a description; up to club_rules.MAX_CLUBS_COACHED clubs) and shares the
invite link /clubs/join/<code>; the coach may replace the code, so an old link stops working. A student who opens the
link sees the club and the coach and joins (up to club_rules.MAX_STUDENTS students); the coach is told (club_joined).
A student may leave, the coach may remove a student or disband the club. A homework is a title, a note, an optional due
date and up to club_rules.MAX_ITEMS exercises (lessons, puzzle themes, trainers, endgames, exams...); its students are
told (club_assignment).

Progress. Nothing new is stored: the coach's table reads the students' existing progress - the course facts of
src/services/course_progress.py (completed lessons, passed puzzle themes, trainers, exam grades), the puzzle and game
ratings from users and the games of the last ACTIVE_DAYS days from games. Whether a homework item is done is matched on
the client by the same activityDone rule as the Grand Course (services/courseProgress.ts), so the norms stay in one place.
By joining, a student agrees that the coach sees this progress (the join page says so).

Club pages (task 26.2). The coach may list the club in the public catalogue (/clubs, open to guests too): a listed club
shows everyone its public page - the name, the description, the coach and the number of students - and a signed-in
player may join it without the code. The members, the homework and the progress stay inside the club.

Privacy. An unlisted club is visible only to its coach and students (club_not_found for anyone else); the invite code
opens only the preview of the club. A block between the coach and the player closes joining (club_join_closed, or
contact_you_blocked to the one who blocked), and a guardian's consent link too (club_join_closed either way, task 39.167).

Children (task 39.162, owner decision 9.1: a child is closed to strangers). A player in kid mode does not lead a club:
opening one, changing its name or description and giving homework are refused (club_kid_mode) - all are free text read
by others. A coach whose kid mode was turned on after the club was opened is a child too: the club leaves the catalogue
and has no public page (club_not_found, as an unlisted one), a card shows a viewer the child does not follow neither the
coach's name ("coach_hidden") nor the description, the club page shows such a student the homework's exercises without
its title and note ("text_hidden" - the child's own words, hidden as the child's earlier feed posts are), and the invite
code - the child's own invitation - lets in only a player the child follows (club_join_closed), as every personal
invitation to or from a child; the guardian's confirmation of a child's request applies the same rule. The club's name
stays, as a team's does (owner decision 24.12). Nothing is deleted: turning kid mode off restores all of it.

A student whose kid mode is turned on (task 39.165, owner decision 24.12) is a child joining again: every membership
waits for the guardian's consent (pending_guardian, hold_for_kid_mode), whoever the coach, so the child leaves the
coach's list, table and homework at once. The guardian gets a letter per club (ask_guardian_for_pending) - at once, to
the address the switch left, or, when a guardian code set with it forgot that address, once the guardian confirms their
own. Nothing is deleted; with kid mode off again a membership still waiting comes back by the player's own join (the
invite link), as a join request does.

Waiting memberships (task 39.173). The player's list shows them apart (mine: "pending"), so a child sees which clubs wait
for the guardian. From there the player acts on the membership by the club's id (rejoin), not only by the invite link:
in kid mode it sends the guardian a new letter - also for an unchecked coach's club, as the guardian's answer does not
check the coach again either - and with kid mode off it brings the membership back at once. Only the player's own
membership: rejoin never adds one, so it opens no club without its code.
Accounts waiting for deletion are left out of the student lists. Tables clubs, club_members, club_assignments
(src/models/club.py); routes src/api/clubs.py; the account export and deletion handle the rows (src/services/account.py).
"""

from __future__ import annotations

import logging
from datetime import UTC, datetime, timedelta

from sqlalchemy import Select, delete, func, select
from sqlalchemy import update as sql_update  # clubs.update is the coach's edit
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import InstrumentedAttribute

from src.core.errors import ApiError, DomainError
from src.core.moments import as_utc
from src.core.types import JsonObject
from src.models.club import Club, ClubAssignment, ClubMember
from src.models.game import Game
from src.models.user import User
from src.services import (
    account_state,
    club_rules,
    contact_rules,
    course_progress,
    email_links,
    kid_mode,
    moderation,
    notifications,
)
from src.services.played_games import finished_games

# The progress table counts the games a student finished in the last ACTIVE_DAYS days.
ACTIVE_DAYS = 30
# How many times a fresh invite code is drawn before giving up (a clash of two random codes is very unlikely).
CODE_ATTEMPTS = 5
# The refusals of the account's address that stop the guardian's letters (ask_guardian_for_pending, task 39.165): its
# daily allowance of consent letters is used up, the provider reported it undeliverable, or it is gone - a parallel
# request unlinked it after the round began (review of 39.165). The memberships left keep waiting, as a join request
# without a letter does; the switch or the confirmation that called the round has committed and still succeeds.
LETTER_STOPS = ("too_many_emails", "email_undeliverable", "club_guardian_email_required")

logger = logging.getLogger(__name__)


def _now() -> datetime:
    return datetime.now(UTC)


def _iso(value: datetime | None) -> str | None:
    return value.isoformat() if value else None


async def _club(db: AsyncSession, club_id: int) -> Club:
    club = await db.get(Club, club_id)
    if club is None:
        raise DomainError("club_not_found")
    return club


async def _students(db: AsyncSession, club_id: int) -> list[User]:
    """The club's students with open accounts, by name."""
    return list((await db.execute(
        select(User).join(ClubMember, ClubMember.user_id == User.id)
        .where(ClubMember.club_id == club_id, ClubMember.pending_guardian.is_(False), *account_state.open_account())
        .order_by(func.lower(User.username)))).scalars().all())


async def _lock_club(db: AsyncSession, club_id: int) -> None:
    """
    Takes the club row's lock (SELECT ... FOR UPDATE) for the rest of the transaction: two parallel admissions count the
    students one after the other, so MAX_STUDENTS holds (task 39.20; SQLite ignores the lock, the proof is
    tests/integration/test_club_races.py).
    """
    await db.execute(select(Club.id).where(Club.id == club_id).with_for_update())


async def _member(db: AsyncSession, club_id: int, user_id: int) -> ClubMember | None:
    member: ClubMember | None = await db.scalar(
        select(ClubMember).where(ClubMember.club_id == club_id, ClubMember.user_id == user_id))
    return member


async def _inside(db: AsyncSession, club: Club, viewer: User | None) -> bool:
    """Whether the viewer is the club's coach or student (a child waiting for the guardian's consent is not yet)."""
    if viewer is None:
        return False
    if club.coach_id == viewer.id:
        return True
    member = await _member(db, club.id, viewer.id)
    return member is not None and not member.pending_guardian


async def is_inside(db: AsyncSession, club_id: int, viewer: User) -> bool:
    """Whether the player is the coach or a confirmed student of the club (a custom tournament's club audience)."""
    club = await db.get(Club, club_id)
    return club is not None and await _inside(db, club, viewer)


async def _visible(db: AsyncSession, club_id: int, viewer: User) -> Club:
    """The club if the viewer is its coach or student; otherwise club_not_found (others do not learn it exists)."""
    club = await _club(db, club_id)
    if not await _inside(db, club, viewer):
        raise DomainError("club_not_found")
    return club


async def _coached(db: AsyncSession, club_id: int, coach: User) -> Club:
    """The club if the user is its coach: club_not_found for outsiders, club_coach_only for its students."""
    club = await _visible(db, club_id, coach)
    if club.coach_id != coach.id:
        raise DomainError("club_coach_only")
    return club


async def coached_club(db: AsyncSession, club_id: int, coach: User) -> Club:
    """The club if the user is its coach (club_not_found / club_coach_only otherwise) - for src/services/club_table.py."""
    return await _coached(db, club_id, coach)


async def _fresh_code(db: AsyncSession) -> str:
    for _ in range(CODE_ATTEMPTS):
        code = club_rules.new_code()
        if await db.scalar(select(Club.id).where(Club.invite_code == code)) is None:
            return code
    raise DomainError("club_code_busy")


async def _hidden_coach(db: AsyncSession, club: Club, viewer_id: int | None) -> bool:
    """Whether the club's coach is a child (kid mode) this viewer may not see (kid_mode.hidden_kids: never the coach)."""
    return bool(await kid_mode.hidden_kids(db, viewer_id, [club.coach_id]))


async def _public(db: AsyncSession, club: Club) -> bool:
    """
    Whether the club shows its card to anyone (task 26.2): it is listed and its coach is not in kid mode - a child's club
    is never public (task 39.162), whatever the listing says, so turning the mode off brings the listing back.
    """
    if not club.listed:
        return False
    coach = await db.get(User, club.coach_id)
    return coach is not None and not kid_mode.is_kid(coach)


def _open_students(club_id: int | InstrumentedAttribute[int]) -> Select[tuple[int]]:
    """The SQL count of a club's students with open accounts."""
    return (select(func.count()).select_from(ClubMember).join(User, User.id == ClubMember.user_id)
            .where(ClubMember.club_id == club_id, ClubMember.pending_guardian.is_(False), *account_state.open_account()))


async def _card(db: AsyncSession, club: Club, viewer: User | None) -> JsonObject:
    coach = await db.get(User, club.coach_id)
    count = await db.scalar(_open_students(club.id))
    card: JsonObject = {"id": club.id, "name": club.name, "about": club.about,
                        COACH_KEY: coach.username if coach else None, "students": count or 0,
                        "is_coach": viewer is not None and club.coach_id == viewer.id, "listed": club.listed}
    if coach is not None and kid_mode.is_kid(coach) and await _hidden_coach(db, club, viewer.id if viewer else None):
        # A child coach (task 39.162): a viewer the child does not follow sees neither the name nor the description the
        # child wrote - the client shows "Hidden player", as for a hidden child in the club's own student list.
        card.update({COACH_KEY: None, COACH_HIDDEN_KEY: True, "about": ""})
    return card


def _assignment(row: ClubAssignment) -> JsonObject:
    return {"id": row.id, "title": row.title, "note": row.note, "items": row.items, "due_at": _iso(row.due_at),
            "created_at": _iso(row.created_at)}


async def _member_clubs(db: AsyncSession, user_id: int, *, waiting: bool) -> list[Club]:
    """The clubs of the player's memberships, oldest first: the real ones, or those waiting for the guardian."""
    return list((await db.execute(select(Club).join(ClubMember, ClubMember.club_id == Club.id)
                                  .where(ClubMember.user_id == user_id, ClubMember.pending_guardian.is_(waiting))
                                  .order_by(ClubMember.id))).scalars().all())


async def mine(db: AsyncSession, user: User) -> JsonObject:
    """
    The clubs the player leads, the clubs the player studies in and (task 39.173) the clubs where the player's membership
    waits for the guardian's consent - a child's request, or one kid mode turned on holds - oldest first.
    """
    coached = (await db.execute(select(Club).where(Club.coach_id == user.id).order_by(Club.id))).scalars().all()
    return {"coached": [await _card(db, club, user) for club in coached],
            "joined": [await _card(db, club, user) for club in await _member_clubs(db, user.id, waiting=False)],
            "pending": [await _card(db, club, user) for club in await _member_clubs(db, user.id, waiting=True)]}


async def _clubs_coached(db: AsyncSession, coach_id: int) -> int:
    """How many clubs the player coaches."""
    return int(await db.scalar(select(func.count()).select_from(Club).where(Club.coach_id == coach_id)) or 0)


async def create(db: AsyncSession, coach: User, *, name: str, about: str | None) -> JsonObject:
    """Open a club with a fresh invite code (not in kid mode: a club's name and description are read by others)."""
    kid_mode.ensure_not_kid(coach, "club_kid_mode")
    moderation.ensure_may_write(coach)
    clean_name, clean_about = club_rules.club_name(name), club_rules.free_text(about, club_rules.ABOUT_MAX)
    # The coach's row is locked until the commit: two clubs opened at once each counted without the other and both
    # passed MAX_CLUBS_COACHED. FOR NO KEY UPDATE leaves the foreign-key checks of other tables free.
    await db.execute(select(User.id).where(User.id == coach.id).with_for_update(key_share=True))
    if await _clubs_coached(db, coach.id) >= club_rules.MAX_CLUBS_COACHED:
        raise DomainError("club_limit", max=club_rules.MAX_CLUBS_COACHED)
    club = Club(coach_id=coach.id, name=clean_name, about=clean_about, invite_code=await _fresh_code(db))
    db.add(club)
    await db.commit()
    return await view(db, club.id, coach)


async def catalog(db: AsyncSession, viewer: User | None) -> list[JsonObject]:
    """
    The listed clubs of open-account coaches, the biggest first (then the oldest), as cards. A coach in kid mode (turned
    on after the club was opened) is left out: the card is the child's own name and text (task 39.162, _public).
    """
    students = _open_students(Club.id).scalar_subquery()
    rows = (await db.execute(
        select(Club).join(User, User.id == Club.coach_id)
        .where(Club.listed.is_(True), User.kid_mode.is_(False), *account_state.open_account())
        .order_by(students.desc(), Club.id).limit(club_rules.CATALOG_SHOWN))).scalars().all()
    return [await _card(db, club, viewer) for club in rows]


# The key of the students' names on the club page; a child the viewer may not see is None there (task 39.91).
MEMBERS_KEY = "members"
# The coach's name on a card, and the mark of a child coach this viewer may not see (task 39.162).
COACH_KEY = "coach"
COACH_HIDDEN_KEY = "coach_hidden"
# The mark on a homework whose title and note this viewer may not read (a child coach, task 39.162) - the same mark as a
# hidden question text in the study room (src/api/study.py).
TEXT_HIDDEN_KEY = "text_hidden"


async def view(db: AsyncSession, club_id: int, viewer: User | None) -> JsonObject:
    """
    The club page: the card, the students' names and the latest homework. The coach also gets the invite code; a student
    sees their classmates' names, not their progress - except a child they may not see (kid_mode.visible_clause), whose
    name is None, as in arenas and leagues (task 39.91: a listed club lets any adult in without the code). The coach sees
    every student, the child too: the guardian agreed to that coach. A student a child coach does not follow gets the
    homework without its title and note (text_hidden, task 39.162); the exercises stay. Anyone else (a guest too) gets the
    public page of a listed club - the card only, with public=True - and club_not_found for an unlisted one or a child
    coach's (_public).
    """
    club = await _club(db, club_id)
    if not await _inside(db, club, viewer):
        if not await _public(db, club):
            raise DomainError("club_not_found")
        return {**await _card(db, club, viewer), "public": True}
    homework = (await db.execute(select(ClubAssignment).where(ClubAssignment.club_id == club.id,
                                                              ClubAssignment.deleted_at.is_(None))
                                 .order_by(ClubAssignment.id.desc()).limit(club_rules.ASSIGNMENTS_SHOWN))).scalars()
    payload = {**await _card(db, club, viewer), "public": False,
               MEMBERS_KEY: [u.username for u in await _students(db, club.id)],
               "assignments": [_assignment(row) for row in homework], "max_students": club_rules.MAX_STUDENTS,
               "max_items": club_rules.MAX_ITEMS}
    if payload.get(COACH_HIDDEN_KEY):
        # A child coach this viewer may not see (task 39.162): the title and note are the child's own words, hidden as
        # the child's earlier feed posts are; the exercises are no one's words and stay, so the homework can be done.
        for assignment in payload["assignments"]:
            assignment.update({"title": "", "note": "", TEXT_HIDDEN_KEY: True})
    if viewer is not None and club.coach_id == viewer.id:
        payload["invite_code"] = club.invite_code
    else:
        await kid_mode.mask_hidden_players(db, viewer.id if viewer else None, payload, name_keys=(MEMBERS_KEY,))
    return payload


async def update(db: AsyncSession, coach: User, club_id: int, *, name: str, about: str | None,
                 listed: bool | None = None) -> JsonObject:
    """
    The coach renames the club, changes its description or lists it in the catalogue (None keeps the choice); not in kid
    mode (club_kid_mode).
    """
    kid_mode.ensure_not_kid(coach, "club_kid_mode")
    moderation.ensure_may_write(coach)
    club = await _coached(db, club_id, coach)
    club.name, club.about = club_rules.club_name(name), club_rules.free_text(about, club_rules.ABOUT_MAX)
    if listed is not None:
        club.listed = listed
    await db.commit()
    return await view(db, club.id, coach)


async def new_code(db: AsyncSession, coach: User, club_id: int) -> JsonObject:
    """The coach replaces the invite code: the old link stops working, the students stay."""
    club = await _coached(db, club_id, coach)
    club.invite_code = await _fresh_code(db)
    await db.commit()
    return await view(db, club.id, coach)


async def disband(db: AsyncSession, coach: User, club_id: int) -> None:
    """The coach closes the club; its students and homework go with it."""
    club = await _coached(db, club_id, coach)
    await db.delete(club)
    await db.commit()


async def _by_code(db: AsyncSession, code: str) -> Club:
    club = await db.scalar(select(Club).where(Club.invite_code == club_rules.normal_code(code)))
    if club is None:
        raise DomainError("club_code_invalid")
    return club


async def preview(db: AsyncSession, code: str, viewer: User) -> JsonObject:
    """What the invite link shows before joining: the card and whether the viewer is already in."""
    club = await _by_code(db, code)
    member = await _member(db, club.id, viewer.id)
    joined = club.coach_id == viewer.id or (member is not None and not member.pending_guardian)
    return {**await _card(db, club, viewer), "joined": joined,
            "pending_guardian": member is not None and member.pending_guardian}


async def join(db: AsyncSession, user: User, code: str) -> JsonObject:
    """Join a club by its invite code (a repeated join changes nothing); the coach is told."""
    return await _admit(db, await _by_code(db, code), user)


async def join_listed(db: AsyncSession, user: User, club_id: int) -> JsonObject:
    """Join a listed club from its public page, without the code (a child coach's club has none, _public)."""
    club = await _club(db, club_id)
    if not await _public(db, club):
        raise DomainError("club_not_found")
    return await _admit(db, club, user)


async def rejoin(db: AsyncSession, user: User, club_id: int) -> JsonObject:
    """
    The player acts on their own membership that waits for the guardian, from the list of the player's clubs (task
    39.173), by the rules of a join (_admit): in kid mode a new letter goes to the guardian; with kid mode off the
    membership becomes a real one and the coach is told; one already real gives the club page. No membership of the
    player - club_not_found: the club's id alone opens no club.
    """
    return await _admit(db, await _club(db, club_id), user, waiting_only=True)


async def _admit(db: AsyncSession, club: Club, user: User, *, waiting_only: bool = False) -> JsonObject:
    """
    Add the player to the club's students under the limits and blocks, and tell the coach. A player in kid mode joins
    only the club of a coach the owner has checked (club_coach_not_verified otherwise, task 41.11) and (task
    36.2b) is added as pending and a letter goes to the guardian's address instead: the answer is
    {"pending_guardian": True, "club_id", "club", "email"} (the masked address) and the coach learns nothing yet.
    A membership that already waits only asks the guardian again, whoever the coach (task 39.173): it is a request the
    check passed or one kid mode turned on holds whoever the coach (task 39.165), and the guardian's answer does not check
    the coach again either. waiting_only (rejoin): only such a membership of the player - none, or one withdrawn
    meanwhile, is club_not_found, never a new join. Whether the player is in kid mode is read under a lock (task 39.165),
    so kid mode turned on at the same moment cannot leave a membership it never saw.
    """
    if club.coach_id == user.id:
        raise DomainError("own_club")
    # Plain values: a rollback below expires the ORM objects, and touching them then fails (MissingGreenlet, task 39.20).
    club_id, user_id = club.id, user.id
    existing = await _member(db, club_id, user_id)
    if existing is not None and not existing.pending_guardian:
        return await view(db, club_id, user)
    if waiting_only and existing is None:
        raise DomainError("club_not_found")
    # The player read again, the row held FOR SHARE until the commit (task 39.165): kid mode turned on at this moment
    # either committed before - and this join takes the child's path, to the address that switch left - or waits for this
    # join and then holds the membership it adds (hold_for_kid_mode). The locks go the player, the club, the membership:
    # the order of the guardian's answer (confirm_guardian locks the player in email_links._consume, then the club), of
    # hold_for_kid_mode and of the switch's club_table.forget_consents. The club came first here before (task 39.173,
    # independent review): a join and the guardian's answer at the same moment each held the lock the other waited for,
    # and PostgreSQL aborted one of them (40P01).
    fresh = await db.scalar(select(User).where(User.id == user_id).with_for_update(read=True)
                            .execution_options(populate_existing=True))
    if fresh is None:
        raise DomainError("club_not_found")
    user = fresh
    await _lock_club(db, club_id)
    if existing is not None:
        # Read again under the locks (review of 39.93), the row itself locked (task 39.173, as confirm_guardian does, task
        # 39.98): the guardian may have confirmed it, a parallel join may have, or the player may have withdrawn it - the
        # row read above would be stale, and confirming a withdrawn one failed with StaleDataError. A withdrawal still
        # running is waited for; one that came first leaves no row.
        existing = await db.scalar(select(ClubMember).where(ClubMember.club_id == club_id, ClubMember.user_id == user_id)
                                   .with_for_update().execution_options(populate_existing=True))
        if existing is not None and not existing.pending_guardian:
            return await view(db, club_id, user)
        if existing is None and waiting_only:
            raise DomainError("club_not_found")
    if len(await _students(db, club_id)) >= club_rules.MAX_STUDENTS:
        raise DomainError("club_full", max=club_rules.MAX_STUDENTS)
    refusal = await contact_rules.block_refusal(db, user.id, club.coach_id, "club_join_closed")
    if refusal is not None:
        raise DomainError(refusal)
    if await _hidden_coach(db, club, user_id):
        # A child coach (task 39.162): the invite code is the child's own invitation, so it lets in only a player the
        # child follows - the rule of every personal invitation to or from a child (src/services/contact_rules.py).
        raise DomainError("club_join_closed")
    if user.kid_mode:
        if existing is None:
            # A child's new request goes only to the club of a coach the owner has checked (task 41.11, owner decision
            # P4); a membership that already waits only asks the guardian again (task 39.173, see the docstring).
            coach = await db.get(User, club.coach_id)
            if coach is None or coach.coach_verified_at is None:
                raise DomainError("club_coach_not_verified")
        return await _ask_guardian(db, club, user, existing)
    if existing is not None:
        # A request that waited for the guardian while kid mode was on, which is now off (the guardian's code): the
        # adult's own join confirms it. Inserting a second row hit uq_club_member and left it pending (task 39.93).
        existing.pending_guardian = False
    else:
        db.add(ClubMember(club_id=club_id, user_id=user_id))
        try:
            await db.flush()
        except IntegrityError:
            # The same player joined in a parallel request: the result is the same.
            await db.rollback()
            return await view(db, club_id, await db.get(User, user_id))
    sent = await notifications.record(db, club.coach_id, "club_joined",
                                      {"club_id": club.id, "club": club.name, "username": user.username}, commit=False,
                                      actor_id=user.id)
    await db.commit()
    await notifications.deliver(club.coach_id, sent)
    return await view(db, club.id, user)


async def _ask_guardian(db: AsyncSession, club: Club, user: User, existing: ClubMember | None) -> JsonObject:
    """The pending membership of a child and the letter with the consent link (asked again, a new letter is sent)."""
    if not user.email:
        raise DomainError("club_guardian_email_required")
    club_id, club_name, coach_id, user_id = club.id, club.name, club.coach_id, user.id
    if existing is None:
        db.add(ClubMember(club_id=club_id, user_id=user_id, pending_guardian=True))
        try:
            await db.flush()
        except IntegrityError:
            # A parallel request of the same child added it: reload what the rollback expired.
            await db.rollback()
            reloaded = await db.get(User, user_id)
            if reloaded is None:
                raise DomainError("club_not_found") from None
            user = reloaded
    coach = await db.get(User, coach_id)
    email = await email_links.request_club_consent(db, user, club_id, club_name, coach.username if coach else "?")
    # A sent letter committed the membership with its link; a letter that still waits (asked again within the resend
    # window) issues none, so the membership is committed here - else a request made again after a withdrawal was rolled
    # back with the session - and the address's lock ends with it (review of 39.246).
    await db.commit()
    return {"pending_guardian": True, "club_id": club_id, "club": club_name, "email": email}


async def hold_for_kid_mode(db: AsyncSession, user_id: int) -> None:
    """
    Kid mode was just turned on (task 39.165, owner decision 24.12): every club membership of the player waits for the
    guardian's consent again (pending_guardian), whoever the coach and whether the owner checked them. The child leaves
    the coach's list, table and homework until the guardian opens the link (ask_guardian_for_pending); nothing is deleted,
    and the coach is not told. The caller commits, in the transaction that turns the mode on.

    The player's row is locked before any membership row (FOR NO KEY UPDATE) - here, and already by the switch's first
    write, club_table.forget_consents (email_links._lock_player). A join running at the same moment (_admit) holds that
    row FOR SHARE from its kid-mode read to its commit, so either the join commits first and the membership it added or
    confirmed is held here, or it waits and then finds the player in kid mode. Both take the player before the membership
    (a join: the player, the club, the membership - task 39.173), so neither waits on the other in a cycle (review of
    39.165, proved on PostgreSQL through the route).
    """
    await db.execute(select(User.id).where(User.id == user_id).with_for_update(key_share=True))
    await db.execute(sql_update(ClubMember).where(ClubMember.user_id == user_id, ClubMember.pending_guardian.is_(False))
                     .values(pending_guardian=True).execution_options(synchronize_session=False))


async def ask_guardian_for_pending(db: AsyncSession, user: User) -> None:
    """
    The guardian's letters for a child's memberships that wait for consent (task 39.165): called after kid mode was turned
    on (hold_for_kid_mode) and after the account's address was confirmed - a guardian code set with the switch forgot the
    address, and the guardian's own one brings the letters then. One letter per club by the rules of a join request
    (email_links.request_club_consent: one link at a time and the address's daily allowance); an adult or an account
    without a confirmed address gets none. A refusal of the address (LETTER_STOPS) ends the round: the memberships left
    keep waiting and are asked for again by the next confirmed address or by the child's own request (the invite link).
    Each letter's link is committed as it is issued.
    """
    if not user.kid_mode or not user.email:
        return
    rows = (await db.execute(
        select(Club.id, Club.name, User.username).join(ClubMember, ClubMember.club_id == Club.id)
        .join(User, User.id == Club.coach_id)
        .where(ClubMember.user_id == user.id, ClubMember.pending_guardian.is_(True)).order_by(ClubMember.id))).all()
    for asked, (club_id, club_name, coach_name) in enumerate(rows):
        try:
            await email_links.request_club_consent(db, user, club_id, club_name, coach_name)
        except ApiError as refusal:
            if refusal.code not in LETTER_STOPS:
                raise
            logger.warning("club_consent_letters_stopped",
                           extra={"user_id": user.id, "code": refusal.code, "left": len(rows) - asked})
            return


async def confirm_guardian(db: AsyncSession, token: str) -> JsonObject:
    """
    The guardian's link (task 36.2b): the child's pending membership becomes a real one and the coach is told. At the
    answer the club must still take the child, by the rules of _admit:
    - a link whose membership is gone (the child left, the club was disbanded) - club_not_found;
    - a block between the child and the coach either way, set while the letter waited - club_join_closed (task 39.167),
      which tells the guardian neither who blocked nor that anyone did;
    - a coach who turned kid mode on while the letter waited and does not follow the child - club_join_closed, the rule
      of the invite code (task 39.162);
    - a full club - club_full.
    After a refusal the link stays usable, should the block be lifted, the coach follow the child or a place free up.
    The coach's check (coach_verified_at) is not asked again: a membership kid mode turned on holds waits for the
    guardian whoever the coach (task 39.165, owner decision of 24.12).
    """
    row = await email_links.consume_club_consent(db, token)
    member = await _member(db, row.subject_id or 0, row.user_id)
    club = await db.get(Club, row.subject_id) if row.subject_id else None
    child = await db.get(User, row.user_id)
    if member is None or club is None or child is None:
        await db.commit()  # the link is spent anyway
        raise DomainError("club_not_found")
    # The limit counts at the guardian's answer too: the club may have filled up while the letter waited (task 39.20).
    await _lock_club(db, club.id)
    # Read again under the lock, the row itself locked (task 39.98): the child may have withdrawn the request (leave
    # takes no club lock) since the read above - updating that row failed with StaleDataError, a 500 for the guardian.
    # A withdrawal still running is waited for; one that came first leaves no row.
    member = await db.scalar(select(ClubMember).where(ClubMember.club_id == club.id, ClubMember.user_id == child.id)
                             .with_for_update().execution_options(populate_existing=True))
    if member is None:
        await db.commit()  # the link is spent anyway
        raise DomainError("club_not_found")
    if not member.pending_guardian:
        # Already in - by another letter's link (task 39.165 may send two: the switch's and the confirmed address's) or by
        # the player's own join with kid mode off: the link is spent, and the coach is not told twice.
        await db.commit()
        return {"club": club.name, "username": child.username}
    if await contact_rules.blocked_either_way(db, child.id, club.coach_id):
        await db.rollback()  # the link stays usable should the block be lifted
        raise DomainError("club_join_closed")
    if await _hidden_coach(db, club, child.id):
        await db.rollback()  # the link stays usable should the coach follow the child or leave kid mode
        raise DomainError("club_join_closed")
    if len(await _students(db, club.id)) >= club_rules.MAX_STUDENTS:
        await db.rollback()  # the link stays usable once a place frees up
        raise DomainError("club_full", max=club_rules.MAX_STUDENTS)
    member.pending_guardian = False
    sent = await notifications.record(db, club.coach_id, "club_joined",
                                      {"club_id": club.id, "club": club.name, "username": child.username}, commit=False,
                                      actor_id=child.id)
    await db.commit()
    await notifications.deliver(club.coach_id, sent)
    return {"club": club.name, "username": child.username}


async def leave(db: AsyncSession, user: User, club_id: int) -> None:
    """A student leaves the club; a child may also withdraw a request still waiting for the guardian."""
    club = await _club(db, club_id)
    if club.coach_id == user.id:
        raise DomainError("own_club")
    member = await _member(db, club.id, user.id)
    if member is None:
        raise DomainError("club_not_found")
    await db.delete(member)
    await db.commit()


async def remove(db: AsyncSession, coach: User, club_id: int, username: str) -> JsonObject:
    """The coach removes a student (they may join again with the code until it is replaced)."""
    club = await _coached(db, club_id, coach)
    member = await db.scalar(select(ClubMember).join(User, User.id == ClubMember.user_id)
                             .where(ClubMember.club_id == club.id, func.lower(User.username) == username.lower()))
    if member is None:
        raise DomainError("club_not_member")
    await db.delete(member)
    await db.commit()
    return await view(db, club.id, coach)


async def assign(db: AsyncSession, coach: User, club_id: int, *, title: str, note: str | None,
                 due_at: datetime | None, items: list[JsonObject]) -> JsonObject:
    """
    The coach gives a homework; every student gets a notification. Not in kid mode: its title and note are free text. A
    club gets at most club_rules.ASSIGNMENTS_PER_DAY homeworks in a day (club_assignments_daily, task 39.245).
    """
    kid_mode.ensure_not_kid(coach, "club_kid_mode")
    moderation.ensure_may_write(coach)
    club = await _coached(db, club_id, coach)
    # A date without a timezone is taken as UTC, how every moment is stored (task 39.242: comparing it with the aware
    # clock raised TypeError - a 500).
    due_at = as_utc(due_at) if due_at is not None else None
    now = _now()
    if due_at is not None and due_at <= now:
        raise DomainError("club_due_past")
    # The club's row is locked before the day's homeworks are counted (task 39.245), so two at once cannot both take
    # the last place; FOR NO KEY UPDATE - the row's key does not change.
    await db.execute(select(Club.id).where(Club.id == club.id).with_for_update(key_share=True))
    # Deleted homeworks count too (task 39.248): their notifications were sent.
    given = await db.scalar(select(func.count()).select_from(ClubAssignment).where(
        ClubAssignment.club_id == club.id, ClubAssignment.created_at > now - club_rules.ASSIGNMENTS_WINDOW))
    if (given or 0) >= club_rules.ASSIGNMENTS_PER_DAY:
        raise DomainError("club_assignments_daily", max=club_rules.ASSIGNMENTS_PER_DAY)
    row = ClubAssignment(club_id=club.id, title=club_rules.title(title),
                         note=club_rules.free_text(note, club_rules.NOTE_MAX), due_at=due_at,
                         items=club_rules.items(items), created_at=now)
    db.add(row)
    await db.flush()
    payload = {"club_id": club.id, "club": club.name, "title": row.title}
    # No actor_id on purpose: a block does not stop the homework of a club the member joined (owner decision
    # 16.12.2026, contact_rules docstring); leaving the club does.
    sent = [(student.id, await notifications.record(db, student.id, "club_assignment", payload, commit=False))
            for student in await _students(db, club.id)]
    await db.commit()
    for user_id, notification in sent:
        await notifications.deliver(user_id, notification)
    return _assignment(row)


async def unassign(db: AsyncSession, coach: User, club_id: int, assignment_id: int) -> None:
    """
    The coach deletes a homework (ClubAssignment.erase): its text and exercises go at once, the emptied row stays until
    it is outside the day's window - it still counts toward club_rules.ASSIGNMENTS_PER_DAY, since its notifications were
    sent (task 39.248: a real delete let a create-delete loop notify every student without end); the title stays in the
    notifications already sent. The club's emptied rows already outside the window - this one included - are purged
    here. The row is locked: a second delete at once (a double click, two tabs) waits and is not found.
    """
    club = await _coached(db, club_id, coach)
    row = await db.scalar(select(ClubAssignment).where(ClubAssignment.id == assignment_id,
                                                       ClubAssignment.club_id == club.id).with_for_update()
                          .execution_options(populate_existing=True))
    if row is None or row.deleted_at is not None:
        raise DomainError("club_assignment_not_found")
    now = _now()
    row.erase(now)
    await db.flush()  # the purge below must see this row erased (sessions do not autoflush)
    await db.execute(delete(ClubAssignment).where(
        ClubAssignment.club_id == club.id, ClubAssignment.deleted_at.is_not(None),
        ClubAssignment.created_at <= now - club_rules.ASSIGNMENTS_WINDOW).execution_options(synchronize_session=False))
    await db.commit()


async def _games_since(db: AsyncSession, user_id: int, since: datetime) -> tuple[int, datetime | None]:
    count, last = (await db.execute(
        select(func.count(Game.id), func.max(Game.finished_at)).where(
            *finished_games(user_id), Game.finished_at >= since))).one()
    return count or 0, last


async def progress(db: AsyncSession, coach: User, club_id: int, now: datetime | None = None) -> JsonObject:
    """
    The coach's progress table: per student the ratings, the games of the last ACTIVE_DAYS days and the course facts
    (course_progress.summary), which the client matches to the homework items.
    """
    club = await _coached(db, club_id, coach)
    since = (now or _now()) - timedelta(days=ACTIVE_DAYS)
    rows = []
    for student in await _students(db, club.id):
        games, last = await _games_since(db, student.id, since)
        rows.append({
            "username": student.username, "puzzle_rating": student.puzzle_rating,
            "ratings": {"blitz": student.blitz_rating, "rapid": student.rapid_rating,
                        "classical": student.classical_rating},
            "games_recent": games, "last_game_at": _iso(last),
            "facts": await course_progress.summary(db, student.id),
        })
    return {"club_id": club.id, "active_days": ACTIVE_DAYS, "students": rows}


async def export(db: AsyncSession, user: User) -> JsonObject:
    """The account export part (src/services/account.py): the clubs the player leads with their homework, and joined ones."""
    coached = (await db.execute(select(Club).where(Club.coach_id == user.id).order_by(Club.id))).scalars().all()
    led = []
    for club in coached:
        homework = (await db.execute(select(ClubAssignment).where(ClubAssignment.club_id == club.id,
                                                                  ClubAssignment.deleted_at.is_(None))
                                     .order_by(ClubAssignment.id))).scalars()
        led.append({"name": club.name, "about": club.about, "created_at": _iso(club.created_at),
                    "assignments": [_assignment(row) for row in homework]})
    joined = (await db.execute(select(Club.name, ClubMember.joined_at).join(ClubMember, ClubMember.club_id == Club.id)
                               .where(ClubMember.user_id == user.id).order_by(ClubMember.id))).all()
    return {"coached": led, "joined": [{"name": name, "joined_at": _iso(at)} for name, at in joined]}
