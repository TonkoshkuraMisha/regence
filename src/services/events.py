"""
Custom tournaments (sprint 47; concept - docs/owner-decisions/README.md, section 15): announcing one and its card.

A tournament is an Event row (organiser, name, audience, cap; src/models/event.py) over an arena row of its own that
runs the games with the engine of src/services/arena.py - pairs, clocks, points, the Swiss rounds and their catch-up
after a restart. The site's schedule (arena.ensure_schedule) touches only arenas with a schedule key, so a custom
tournament's arena is never removed or duplicated by it, and the site's arena lists leave it out (src/api/arenas.py).

Creation (task 47.1): the rules and the organiser's limits are src/services/event_rules.py. The organiser's row is
locked until the commit, so two announcements at once cannot both pass the limit of tournaments ahead.

Entry (task 47.2): the audience says who may enter - anyone, a club's coach and students, a league team, the invited
players or whoever has the entry code (AUDIENCE_CHECKS; never by strength, CLAUDE.md rule 7); the organiser always may.
The arena is then joined through arena.join(admitted=True): the participant cap is counted under the arena's row lock,
and the site's own join route refuses a custom tournament (event_entry_only), so the audience cannot be bypassed.

The whole feature is behind CUSTOM_EVENTS_ENABLED (src/core/config.py) until stage 1 is complete: the pairing and
rounds (47.3, 47.4) and the wizard (47.5).
"""

import secrets
from collections.abc import Awaitable, Callable
from dataclasses import replace
from datetime import UTC, datetime, timedelta

from sqlalchemy import and_, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from src.core.config import settings
from src.core.errors import DomainError
from src.core.types import JsonObject
from src.models.arena import Arena, ArenaPlayer
from src.models.club import Club
from src.models.event import Event, EventInvite
from src.models.user import User
from src.services import account_state, arena, club_rules, clubs, event_rules, league, matchmaker, moderation


def _now() -> datetime:
    return datetime.now(UTC)


def games_played(user: User) -> int:
    """The organiser's games for the level (event_rules.LEVELS): rated games of every control and club-ladder games."""
    return (user.bullet_games_played + user.blitz_games_played + user.rapid_games_played
            + user.classical_games_played + user.ladder_games)


def ensure_enabled() -> None:
    """events_off while the feature is not switched on (CUSTOM_EVENTS_ENABLED)."""
    if not settings.CUSTOM_EVENTS_ENABLED:
        raise DomainError("events_off")


async def _upcoming(db: AsyncSession, organizer_id: int, now: datetime) -> int:
    """
    The organiser's tournaments ahead or running, not cancelled: an arena until its end, a round tournament until its
    last round is played (finished_at) - its announced end is only an estimate, it may run over or finish early.
    """
    not_over = or_(and_(Arena.format.in_(arena.ROUND_FORMATS), Arena.finished_at.is_(None)),
                   and_(Arena.format.not_in(arena.ROUND_FORMATS), Arena.ends_at > now))
    return int(await db.scalar(
        select(func.count()).select_from(Event).join(Arena, Arena.id == Event.arena_id)
        .where(Event.organizer_id == organizer_id, Event.cancelled_at.is_(None), not_over)) or 0)


async def _created_since(db: AsyncSession, organizer_id: int, since: datetime) -> int:
    """The organiser's tournaments created since the moment, cancelled ones too (the daily limit)."""
    return int(await db.scalar(select(func.count()).select_from(Event).where(
        Event.organizer_id == organizer_id, Event.created_at >= since)) or 0)


async def create(db: AsyncSession, organizer: User, spec: event_rules.EventSpec,
                 now: datetime | None = None) -> JsonObject:
    """
    Announce a tournament. Refusals: events_off, event_fair_play (the fair-play flag), writing_banned (a communication
    ban - the name and description are read by others), text_flagged, invalid_time_control and the codes of
    event_rules.check_new_event (the limits of tournaments ahead and created in a day among them).
    """
    ensure_enabled()
    now = now or _now()
    # The organiser's row is locked until the commit and read afresh: two announcements at once each counted the
    # tournaments ahead without the other and both passed the limit, and a fair-play flag or a ban set a moment ago
    # must count. FOR NO KEY UPDATE leaves the foreign-key checks of other tables free.
    organizer = (await db.execute(select(User).where(User.id == organizer.id).with_for_update(key_share=True)
                                  .execution_options(populate_existing=True))).scalar_one()
    if organizer.is_cheater:
        raise DomainError("event_fair_play")
    moderation.ensure_may_write(organizer)
    base_ms, inc_ms = matchmaker.validate_time_control(spec.base_time_ms, spec.increment_ms)
    title = club_rules.clean(spec.title)
    description = club_rules.free_text(spec.description, event_rules.DESCRIPTION_MAX)
    club_rules.free_text(title, event_rules.TITLE_LENGTH[1])  # only the civility check (text_flagged) of the name
    spec = replace(spec, title=title, description=description, base_time_ms=base_ms, increment_ms=inc_ms)
    games = await _organiser_games(db, organizer, spec)
    event_rules.check_new_event(spec, games, await _upcoming(db, organizer.id, now), now,
                                await _created_since(db, organizer.id, now - timedelta(days=1)))
    invited = await _invited_ids(db, spec.invites, organizer.id) if spec.audience == "invited" else []
    row = Arena(schedule_key=None, base_time_ms=base_ms, increment_ms=inc_ms, starts_at=spec.starts_at,
                format=spec.format, rounds=spec.rounds if spec.format == "swiss" else 0)
    row.ends_at = event_rules.ends_at(spec, arena.game_length(row))
    db.add(row)
    await db.flush()
    event = Event(arena_id=row.id, organizer_id=organizer.id, title=title, description=description,
                  audience=spec.audience, max_players=spec.max_players,
                  audience_ref=spec.audience_ref if spec.audience in ("club", "team") else None,
                  entry_code=club_rules.new_code() if spec.audience == "code" else None)
    db.add(event)
    await db.flush()
    db.add_all(EventInvite(event_id=event.id, user_id=user_id) for user_id in invited)
    await db.commit()
    return await view(db, event.id, organizer, now)


async def _organiser_games(db: AsyncSession, organizer: User, spec: event_rules.EventSpec) -> int:
    """
    The games that set the organiser's level, after the audience's own conditions: a club tournament is announced by
    the club's coach (club_coach_only), who has at least event_rules.COACH_GAMES; a team tournament by a member of the
    team (event_team_only).
    """
    games = games_played(organizer)
    if spec.audience == "club" and spec.audience_ref is not None:
        club = await db.get(Club, spec.audience_ref)
        if club is None:
            raise DomainError("club_not_found")
        if club.coach_id != organizer.id:
            raise DomainError("club_coach_only")
        games = max(games, event_rules.COACH_GAMES)
    if spec.audience == "team":
        team = await league.team_of(db, organizer.id)
        if team is None or team.id != spec.audience_ref:
            raise DomainError("event_team_only")
    return games


async def _invited_ids(db: AsyncSession, names: tuple[str, ...], organizer_id: int) -> list[int]:
    """The invited players by username (any case), open accounts only; event_invite_unknown names the first one missing."""
    wanted = event_rules.invite_names(names)
    found = dict((await db.execute(select(func.lower(User.username), User.id).where(
        func.lower(User.username).in_(wanted), *account_state.open_account()))).tuples().all())
    missing = [shown for low, shown in wanted.items() if low not in found]
    if missing:
        raise DomainError("event_invite_unknown", name=missing[0])
    invited = sorted(user_id for user_id in set(found.values()) if user_id != organizer_id)
    if not invited:  # only the organiser on the list: an invitation tournament nobody else could enter
        raise DomainError("event_invites_invalid", max=len(names))
    return invited


# --- entry (task 47.2) --------------------------------------------------------------------------------------------

AudienceCheck = Callable[[AsyncSession, Event, User, str | None], Awaitable[bool]]


async def _anyone(db: AsyncSession, event: Event, user: User, code: str | None) -> bool:
    return True


async def _in_club(db: AsyncSession, event: Event, user: User, code: str | None) -> bool:
    return event.audience_ref is not None and await clubs.is_inside(db, event.audience_ref, user)


async def _in_team(db: AsyncSession, event: Event, user: User, code: str | None) -> bool:
    team = await league.team_of(db, user.id)
    return team is not None and team.id == event.audience_ref


async def _is_invited(db: AsyncSession, event: Event, user: User, code: str | None) -> bool:
    return await db.scalar(select(EventInvite.id).where(EventInvite.event_id == event.id,
                                                        EventInvite.user_id == user.id)) is not None


async def _has_code(db: AsyncSession, event: Event, user: User, code: str | None) -> bool:
    return (event.entry_code is not None and code is not None
            and secrets.compare_digest(club_rules.normal_code(code), event.entry_code))


# Each audience: the check and the refusal of a player it leaves out (None - it leaves nobody out). A new audience is
# one entry here, one in event_rules.AUDIENCES and in the model's tuple (with a migration of the check constraint).
AUDIENCE_CHECKS: dict[str, tuple[AudienceCheck, Callable[[], DomainError] | None]] = {
    "open": (_anyone, None),
    "club": (_in_club, lambda: DomainError("event_club_only")),
    "team": (_in_team, lambda: DomainError("event_team_only")),
    "invited": (_is_invited, lambda: DomainError("event_invite_only")),
    "code": (_has_code, lambda: DomainError("event_code_invalid")),
}


async def _may_enter(db: AsyncSession, event: Event, user: User, code: str | None) -> bool:
    check, _ = AUDIENCE_CHECKS[event.audience]
    return user.id == event.organizer_id or await check(db, event, user, code)


async def _event(db: AsyncSession, event_id: int) -> tuple[Event, Arena]:
    event = await db.get(Event, event_id)
    row = await db.get(Arena, event.arena_id) if event is not None else None
    if event is None or row is None:
        raise DomainError("event_not_found")
    return event, row


async def join(db: AsyncSession, event_id: int, user: User, code: str | None = None) -> JsonObject:
    """
    Enter a tournament: the audience's check (its refusal code), then the arena's own admission - fair play, a
    finished arena, the last start - and the cap (event_full); event_cancelled for a cancelled one. A repeat returns
    the same entry.
    """
    ensure_enabled()
    event, row = await _event(db, event_id)
    if event.cancelled_at is not None:
        raise DomainError("event_cancelled")
    refusal = AUDIENCE_CHECKS[event.audience][1]
    if refusal is not None and not await _may_enter(db, event, user, code):
        raise refusal()
    await arena.join(db, row, user, admitted=True)
    return await view(db, event.id, user)


def _view(event: Event, row: Arena, now: datetime, viewer: User | None, *, open_games: int = 0, players: int = 0,
          joined: bool = False, admitted: bool = False) -> JsonObject:
    """
    The tournament card: its own fields and its arena's (format, control, start, end, status). For a signed-in viewer:
    joined; may_enter - "Enter" would work now (the audience lets them in, the tournament is not cancelled, full or
    closed, no fair-play flag); needs_code - the audience is a code they have not given yet (the client asks for it).
    The club or team id only for those the audience lets in (others do not learn a private club's id), the entry code
    only for the organiser.
    """
    out: JsonObject = {
        "id": event.id, "title": event.title, "description": event.description, "audience": event.audience,
        "max_players": event.max_players, "players": players, "organizer_id": event.organizer_id,
        "cancelled": event.cancelled_at is not None, "arena": arena.view(row, now, open_games)}
    if viewer is None:
        return out
    entry_open = (event.cancelled_at is None and not viewer.is_cheater and out["arena"]["status"] != "finished"
                  and (row.format != "arena" or now < arena.last_start(row)))
    organizer = viewer.id == event.organizer_id
    out["me"] = {"joined": joined, "may_enter": entry_open and not joined and admitted and players < event.max_players,
                 "needs_code": event.audience == "code" and not (joined or organizer)}
    if admitted or joined:
        out["audience_ref"] = event.audience_ref
    if organizer:
        out["entry_code"] = event.entry_code
    return out


async def view(db: AsyncSession, event_id: int, viewer: User | None = None, now: datetime | None = None) -> JsonObject:
    """The card of a tournament; event_not_found if there is none."""
    ensure_enabled()
    now = now or _now()
    event, row = await _event(db, event_id)
    players, unfinished = await arena.counts(db, [row.id])
    joined = admitted = False
    if viewer is not None:
        joined = await db.scalar(select(ArenaPlayer.id).where(ArenaPlayer.arena_id == row.id,
                                                              ArenaPlayer.user_id == viewer.id)) is not None
        admitted = await _may_enter(db, event, viewer, None)
    return _view(event, row, now, viewer, open_games=unfinished.get(row.id, 0), players=players.get(row.id, 0),
                 joined=joined, admitted=admitted)
