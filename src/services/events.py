"""
Custom tournaments (sprint 47; concept - docs/owner-decisions/README.md, section 15): announcing one and its card.

A tournament is an Event row (organiser, name, audience, cap; src/models/event.py) over an arena row of its own that
runs the games with the engine of src/services/arena.py - pairs, clocks, points, the Swiss rounds and their catch-up
after a restart. The site's schedule (arena.ensure_schedule) touches only arenas with a schedule key, so a custom
tournament's arena is never removed or duplicated by it, and the site's arena lists leave it out (src/api/arenas.py).

Creation (task 47.1): the rules and the organiser's limits are src/services/event_rules.py. The organiser's row is
locked until the commit, so two announcements at once cannot both pass the limit of tournaments ahead. The whole
feature is behind CUSTOM_EVENTS_ENABLED (src/core/config.py) until stage 1 is complete: entry by audience (47.2), the
pairing and rounds (47.3, 47.4) and the wizard (47.5).
"""

from dataclasses import replace
from datetime import UTC, datetime, timedelta

from sqlalchemy import and_, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from src.core.config import settings
from src.core.errors import DomainError
from src.core.types import JsonObject
from src.models.arena import Arena
from src.models.event import Event
from src.models.user import User
from src.services import arena, club_rules, event_rules, matchmaker, moderation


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
    event_rules.check_new_event(spec, games_played(organizer), await _upcoming(db, organizer.id, now), now,
                                await _created_since(db, organizer.id, now - timedelta(days=1)))
    row = Arena(schedule_key=None, base_time_ms=base_ms, increment_ms=inc_ms, starts_at=spec.starts_at,
                format=spec.format, rounds=spec.rounds if spec.format == "swiss" else 0)
    row.ends_at = event_rules.ends_at(spec, arena.game_length(row))
    db.add(row)
    await db.flush()
    event = Event(arena_id=row.id, organizer_id=organizer.id, title=title, description=description,
                  audience="open", max_players=spec.max_players)
    db.add(event)
    await db.commit()
    return _view(event, row, now)


def _view(event: Event, row: Arena, now: datetime, open_games: int = 0, players: int = 0) -> JsonObject:
    """The tournament card: its own fields and its arena's (format, control, start, end, status)."""
    return {"id": event.id, "title": event.title, "description": event.description, "audience": event.audience,
            "max_players": event.max_players, "players": players, "organizer_id": event.organizer_id,
            "cancelled": event.cancelled_at is not None, "arena": arena.view(row, now, open_games)}


async def view(db: AsyncSession, event_id: int, now: datetime | None = None) -> JsonObject:
    """The card of a tournament; event_not_found if there is none."""
    ensure_enabled()
    now = now or _now()
    event = await db.get(Event, event_id)
    if event is None:
        raise DomainError("event_not_found")
    row = await db.get(Arena, event.arena_id)
    if row is None:
        raise DomainError("event_not_found")
    players, unfinished = await arena.counts(db, [row.id])
    return _view(event, row, now, unfinished.get(row.id, 0), players.get(row.id, 0))
