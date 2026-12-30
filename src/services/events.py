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

The organiser's log (task 47.5; section 15.7 - the players see what the organiser did): announcing, cancelling and
removing a player with a reason code (EventAction, written in the same transaction as the action). A removed player
cannot enter again; their games and results so far stay - a result is the server's, never the organiser's. A player
the site withdraws after two no-shows is logged by arena.on_game_finished ("withdrawn", no actor; task 47.5e).

Forbidden pairs (task 47.3c; section 15.2): the organiser of a Swiss keeps up to event_rules.FORBIDDEN_PAIRS_MAX pairs
of entered players apart (forbid_pair, allow_pair; never with the organiser's own entry). arena.py reads them, with the
blocks inside the field, when it opens a round. The log shows that the pairing was changed, not whom it concerns.

The whole feature is behind the CUSTOM_EVENTS_ENABLED switch (src/core/config.py), on since the owner's decision of
15.12.2026.
"""

from collections.abc import Awaitable, Callable
from dataclasses import replace
from datetime import UTC, datetime, timedelta

from sqlalchemy import ColumnElement, and_, delete, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from src.core import constant_time
from src.core.config import settings
from src.core.errors import DomainError
from src.core.moments import as_utc
from src.core.types import JsonObject
from src.models.arena import Arena, ArenaPlayer, ArenaReminder
from src.models.club import Club, ClubMember
from src.models.event import REMOVE_REASONS, Event, EventAction, EventForbiddenPair, EventInvite
from src.models.team import TeamMember
from src.models.user import User
from src.services import (
    account_state,
    arena,
    club_rules,
    clubs,
    contact_rules,
    event_rules,
    kid_mode,
    league,
    matchmaker,
    moderation,
    notifications,
    tiebreaks,
)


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
    ban - the name and description are read by others), text_offensive, invalid_time_control and the codes of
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
    if kid_mode.is_kid(organizer):
        # A child organises without free text (owner decision of 10.12.2026, section 15.4): no description, and the
        # name is the server's - a chess sign and the control, words in no language and never the child's nickname
        # (a hidden child's name must not reach strangers through the title) - whatever the client sent.
        if spec.description.strip():
            raise DomainError("event_kid_mode_text")
        spec = replace(spec, title=kid_title(base_ms, inc_ms))
    title = club_rules.clean(spec.title)
    description = club_rules.free_text(spec.description, event_rules.DESCRIPTION_MAX)
    club_rules.free_text(title, event_rules.TITLE_LENGTH[1])  # only the civility check (text_offensive) of the name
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
                  entry_code=club_rules.new_code() if spec.audience == "code" else None,
                  checkin_minutes=spec.checkin_minutes, late_rounds=event_rules.late_rounds(spec),
                  round_gap_s=spec.round_gap_s,
                  tiebreaks=",".join(event_rules.check_tiebreaks(spec.format, spec.tiebreaks)))
    db.add(event)
    await db.flush()
    db.add_all(EventInvite(event_id=event.id, user_id=user_id) for user_id in invited)
    db.add(EventAction(event_id=event.id, actor_id=organizer.id, kind="created", created_at=now))
    await db.commit()
    await _notify(db, invited, "event_invite", {"event_id": event.id, "title": title}, actor_id=organizer.id)
    return await view(db, event.id, organizer, now)


# The sign that starts a child's tournament name (kid_title): a chess knight, the same in every language.
KID_TITLE_SIGN = "♞"


def kid_title(base_ms: int, inc_ms: int) -> str:
    """The name of a child's tournament: the sign and the control ("♞ 3+2", minutes and seconds of increment)."""
    return f"{KID_TITLE_SIGN} {base_ms / 60_000:g}+{inc_ms // 1000}"


def _hide_masked_ids(payload: JsonObject) -> JsonObject:
    """A card whose organiser's name was masked (a hidden child) loses the organiser's id too: an id links tables."""
    for card in payload.get("events", [payload]):
        if card.get("organizer_hidden"):
            card["organizer_id"] = None
    return payload


async def _notify(db: AsyncSession, user_ids: list[int], kind: str, payload: JsonObject,
                  actor_id: int | None = None) -> None:
    """
    The same notification to many players (an invitation list, a cancelled tournament's field): every row is recorded
    and committed first, then delivered - the network is never awaited with the database work open. ``actor_id`` names
    the organiser for a contact kind (event_invite), so notifications.record's last filter drops it across a block.
    """
    if not user_ids:
        return
    sent = [(user_id, await notifications.record(db, user_id, kind, payload, commit=False, actor_id=actor_id))
            for user_id in user_ids]
    await db.commit()
    for user_id, notification in sent:
        await notifications.deliver(user_id, notification)


async def cancel(db: AsyncSession, event_id: int, organizer: User, now: datetime | None = None) -> JsonObject:
    """
    The organiser cancels a tournament before its start (task 47.5): no entry or pairing any more - the arena's last
    start and its end are set to the start, a Swiss is marked finished, its start reminders are deleted (task 39.233) -
    and every player who entered is told (event_cancelled). Refusals: event_organizer_only, event_cancel_closed (started
    or cancelled already).
    """
    ensure_enabled()
    now = now or _now()
    event, row = await _event(db, event_id)
    if event.organizer_id != organizer.id:
        raise DomainError("event_organizer_only")
    row = (await db.execute(select(Arena).where(Arena.id == row.id).with_for_update()
                            .execution_options(populate_existing=True))).scalar_one()
    await db.refresh(event)          # read again under the lock: a cancel a moment ago counts
    closed = event.cancelled_at is not None or row.finished_at is not None or row.current_round > 0
    if closed or now >= as_utc(row.starts_at):
        raise DomainError("event_cancel_closed")
    event.cancelled_at = now
    db.add(EventAction(event_id=event.id, actor_id=organizer.id, kind="cancelled", created_at=now))
    row.ends_at = row.starts_at
    row.finished_at = now
    # Nobody is reminded of a start that will not come (task 39.233): the "remind me" rows of the tournament and of any
    # division go in the same commit; arena.send_reminders also skips a finished arena, for a row a request wrote late.
    await db.execute(delete(ArenaReminder).where(ArenaReminder.arena_id.in_(
        select(Arena.id).where(or_(Arena.id == row.id, Arena.parent_id == row.id)))))
    entered = list((await db.execute(select(ArenaPlayer.user_id).where(
        ArenaPlayer.arena_id == row.id, ArenaPlayer.withdrawn_at.is_(None)))).scalars())
    await db.commit()
    await _notify(db, [uid for uid in entered if uid != organizer.id], "event_cancelled",
                  {"event_id": event.id, "title": event.title})
    return await view(db, event.id, organizer, now)


# --- lists (task 47.5) --------------------------------------------------------------------------------------------

# How many tournaments one list shows; how long a finished one stays in "mine".
LIST_SIZE = 50
MINE_KEEP = timedelta(days=30)
# The lists a player can ask for: "open" - anyone may enter; "for_me" - the clubs, teams and invitations that let the
# player in; "mine" - organised or entered. A code tournament is never listed but to its organiser and players.
SCOPES = ("open", "for_me", "mine")


def _not_over(now: datetime) -> ColumnElement[bool]:
    """A tournament still ahead or running (the same rule as _upcoming), not cancelled."""
    return and_(Event.cancelled_at.is_(None),
                or_(and_(Arena.format.in_(arena.ROUND_FORMATS), Arena.finished_at.is_(None)),
                    and_(Arena.format.not_in(arena.ROUND_FORMATS), Arena.ends_at > now)))


async def listing(db: AsyncSession, scope: str, viewer: User | None, now: datetime | None = None) -> JsonObject:
    """A list of tournament cards (without the viewer's own fields), the nearest start first ("mine": newest first)."""
    ensure_enabled()
    now = now or _now()
    query = select(Event, Arena).join(Arena, Arena.id == Event.arena_id)
    if scope == "open":
        query = query.where(Event.audience == "open", _not_over(now)).order_by(Arena.starts_at, Event.id)
    elif viewer is None:
        return {"events": []}
    elif scope == "for_me":
        clubs_in = select(ClubMember.club_id).where(ClubMember.user_id == viewer.id, ClubMember.pending_guardian.is_(False))
        coached = select(Club.id).where(Club.coach_id == viewer.id)
        teams_in = select(TeamMember.team_id).where(TeamMember.user_id == viewer.id)
        invited = select(EventInvite.event_id).where(EventInvite.user_id == viewer.id)
        query = query.where(_not_over(now), or_(
            and_(Event.audience == "club", or_(Event.audience_ref.in_(clubs_in), Event.audience_ref.in_(coached))),
            and_(Event.audience == "team", Event.audience_ref.in_(teams_in)),
            and_(Event.audience == "invited", Event.id.in_(invited)))).order_by(Arena.starts_at, Event.id)
    else:
        entered = select(ArenaPlayer.arena_id).where(ArenaPlayer.user_id == viewer.id)
        query = query.where(or_(Event.organizer_id == viewer.id, Event.arena_id.in_(entered)),
                            Arena.starts_at > now - MINE_KEEP).order_by(Arena.starts_at.desc(), Event.id.desc())
    rows = (await db.execute(query.limit(LIST_SIZE))).tuples().all()
    players, unfinished = await arena.counts(db, [row.id for _, row in rows])
    names = await _organizer_names(db, [event.organizer_id for event, _ in rows])
    cards = [_view(event, row, now, None, open_games=unfinished.get(row.id, 0), players=players.get(row.id, 0),
                   organizer=names.get(event.organizer_id or 0)) for event, row in rows]
    return _hide_masked_ids(await kid_mode.mask_hidden_players(db, viewer.id if viewer else None, {"events": cards},
                                                               name_keys=("organizer",)))


async def _organizer_names(db: AsyncSession, ids: list[int | None]) -> dict[int, str]:
    wanted = {i for i in ids if i is not None}
    if not wanted:
        return {}
    return dict((await db.execute(select(User.id, User.username).where(User.id.in_(wanted)))).tuples().all())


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
    """
    The invited players by username (any case), open accounts only; event_invite_unknown names the first one missing -
    a child hidden from the organiser (kid_mode.hidden_kids) counts as missing, exactly like a name that does not exist.
    A player with a block between them and the organiser, either way, is left off the list without a word (owner
    decision 15.12.2026): no invitation row, so no notice and no place in their "for me" list - and the organiser, who
    never sees the list back, does not learn of the block.
    """
    wanted = event_rules.invite_names(names)
    found = dict((await db.execute(select(func.lower(User.username), User.id).where(
        func.lower(User.username).in_(wanted), *account_state.open_account()))).tuples().all())
    # A child hidden from the organiser is an unknown name (task 44.5): naming one must not confirm the child exists.
    hidden = await kid_mode.hidden_kids(db, organizer_id, found.values())
    found = {low: user_id for low, user_id in found.items() if user_id not in hidden}
    missing = [shown for low, shown in wanted.items() if low not in found]
    if missing:
        raise DomainError("event_invite_unknown", name=missing[0])
    invited = sorted(user_id for user_id in set(found.values()) if user_id != organizer_id)
    if not invited:  # only the organiser on the list: an invitation tournament nobody else could enter
        raise DomainError("event_invites_invalid", max=len(names))
    blocked = await contact_rules.blocked_among(db, organizer_id, invited)
    return [user_id for user_id in invited if user_id not in blocked]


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
            and constant_time.same(event.entry_code, club_rules.normal_code(code)))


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


async def audience_may_read(db: AsyncSession, arena_id: int, user: User) -> bool:
    """
    Whether the audience of the custom tournament on this arena (the root row) lets this player read what is said in it
    (audit 39.79): a site arena or an open tournament - anyone; a closed one - its organiser and whom its audience lets
    in (club, team, invited). A code tournament checks no code here: its readers are its participants, whom the caller
    checks by their entry.
    """
    event = await db.scalar(select(Event).where(Event.arena_id == arena_id))
    return event is None or event.audience == "open" or await _may_enter(db, event, user, None)


async def _event(db: AsyncSession, event_id: int) -> tuple[Event, Arena]:
    event = await db.get(Event, event_id)
    row = await db.get(Arena, event.arena_id) if event is not None else None
    if event is None or row is None:
        raise DomainError("event_not_found")
    return event, row


async def join(db: AsyncSession, event_id: int, user: User, code: str | None = None) -> JsonObject:
    """
    Enter a tournament: the audience's check (its refusal code), then the arena's own admission - fair play, a
    finished arena, the last start - and the cap (event_full); event_cancelled for a cancelled one, event_removed for a
    player the organiser removed (task 47.5). A repeat returns the same entry.
    """
    ensure_enabled()
    event, row = await _event(db, event_id)
    if event.cancelled_at is not None:
        raise DomainError("event_cancelled")
    refusal = AUDIENCE_CHECKS[event.audience][1]
    if refusal is not None and not await _may_enter(db, event, user, code):
        raise refusal()
    swiss = row.format == "swiss"
    if swiss and not event_rules.late_entry_open(row.current_round, event.late_rounds):
        raise DomainError("event_late_entry_closed", round=event.late_rounds)
    # The arena row's lock - the one remove holds, and arena.join's root lock (this tournament's arena has no parent) -
    # before asking whether the organiser removed this player: a removal at the same moment either commits before the
    # question or waits until this entry is done, so a removed player never slips back in. Taken after the cheap
    # refusals, so a wrong code typed again and again does not hold up the tournament's rounds.
    await db.execute(select(Arena.id).where(Arena.id == row.id).with_for_update())
    if await _removed(db, event.id, user.id):
        raise DomainError("event_removed")
    player = await arena.join(db, row, user, admitted=True, late_rounds=event.late_rounds if swiss else None)
    now = _now()
    # Back after leaving, while entry is still open: paired again. Entering after the start is being here: with
    # check-in, a late entrant or one who missed it counts as present from the next round.
    came_back = arena.come_back(player)
    checking_in = event.checkin_minutes > 0 and player.checked_in_at is None and now >= as_utc(row.starts_at)
    if came_back or checking_in:
        player.missed_in_row = 0             # back by choice: the no-shows that withdrew them start again from zero
        if event.checkin_minutes and now >= as_utc(row.starts_at):
            player.checked_in_at = player.checked_in_at or now
        await db.commit()
    return await view(db, event.id, user)


async def _joined(db: AsyncSession, event_id: int, user: User) -> tuple[Event, Arena, ArenaPlayer]:
    """The tournament, its arena and the player's entry (arena_not_joined without one) - the entry under a row lock."""
    ensure_enabled()
    event, row = await _event(db, event_id)
    player = (await db.execute(select(ArenaPlayer).where(ArenaPlayer.arena_id == row.id,
                                                         ArenaPlayer.user_id == user.id).with_for_update()
                               .execution_options(populate_existing=True))).scalar_one_or_none()
    if player is None:
        raise DomainError("arena_not_joined")
    return event, row, player


async def check_in(db: AsyncSession, event_id: int, user: User, now: datetime | None = None) -> JsonObject:
    """Confirm presence in the minutes before the start (event_checkin_closed outside them); a repeat changes nothing."""
    now = now or _now()
    event, row, player = await _joined(db, event_id, user)
    if not event_rules.checkin_open(as_utc(row.starts_at), event.checkin_minutes, now):
        raise DomainError("event_checkin_closed")
    if player.checked_in_at is None:
        player.checked_in_at = now
        await db.commit()
    return await view(db, event.id, user, now)


async def skip(db: AsyncSession, event_id: int, user: User, wanted: bool) -> JsonObject:
    """
    Ask to sit out the next round of a Swiss for half a point (task 47.4b), or take the request back. Under the arena
    row, then the entry - the order of advance_swiss - so a request and the round's opening never cross: the request
    names the round that is next at that moment. Refusals: event_skip_closed (an arena, or no round left),
    event_byes_used, event_withdrawn, arena_not_joined.
    """
    ensure_enabled()
    event, row = await _event(db, event_id)
    row = (await db.execute(select(Arena).where(Arena.id == row.id).with_for_update()
                            .execution_options(populate_existing=True))).scalar_one()
    player = (await db.execute(select(ArenaPlayer).where(ArenaPlayer.arena_id == row.id,
                                                         ArenaPlayer.user_id == user.id).with_for_update()
                               .execution_options(populate_existing=True))).scalar_one_or_none()
    if player is None:
        raise DomainError("arena_not_joined")
    if player.skip_round is not None and player.skip_round <= row.current_round:
        player.skip_round = None             # a request whose round passed without granting it (not paired then)
    if wanted:
        if row.format != "swiss" or row.finished_at is not None:
            raise DomainError("event_skip_closed")
        if player.withdrawn_at is not None:
            raise DomainError("event_withdrawn")
        player.skip_round = event_rules.check_skip(row.current_round, row.rounds, player.requested_byes,
                                                   player.skip_round is not None)
    else:
        player.skip_round = None
    await db.commit()
    return await view(db, event.id, user)


async def leave(db: AsyncSession, event_id: int, user: User, now: datetime | None = None) -> JsonObject:
    """
    Leave a tournament. Before the start the entry is removed and the seat freed (under the arena's root lock, as join
    counts the cap under it); after the start the player gets no new pairing - the lobby refuses them, a Swiss round
    leaves them out - and keeps the results so far.
    """
    now = now or _now()
    ensure_enabled()
    event, row = await _event(db, event_id)
    # The rules and the lock order are the arena's own (arena.withdraw): every arena can be left the same way.
    entry_arena_id = await arena.withdraw(db, row, user.id, now)
    await db.commit()
    await arena.leave_waiting(entry_arena_id, user.id)   # Redis after the commit: no row lock held across the network
    return await view(db, event.id, user, now)


# --- the organiser's tools and log (task 47.5) ----------------------------------------------------------------------

# How many entries the log shows, newest first.
LOG_SIZE = 200


async def _removed(db: AsyncSession, event_id: int, user_id: int) -> bool:
    """The organiser removed this player from the tournament (they may not enter it again)."""
    return await db.scalar(select(EventAction.id).where(
        EventAction.event_id == event_id, EventAction.kind == "removed", EventAction.target_id == user_id)
        .limit(1)) is not None


async def removed_from(db: AsyncSession, arena_id: int, user_id: int) -> bool:
    """
    Whether the organiser of the custom tournament on this arena (its root row) removed this player. After the start such
    a player keeps the entry, for the results, but is no longer a participant: they do not write in its chat (cold audit
    24.12.2026, task 39.169). A site arena has no organiser, so no one is removed from it.
    """
    event_id = await db.scalar(select(Event.id).where(Event.arena_id == arena_id))
    return event_id is not None and await _removed(db, event_id, user_id)


async def remove(db: AsyncSession, event_id: int, organizer: User, entry_id: int, reason: str,
                 now: datetime | None = None) -> JsonObject:
    """
    The organiser removes a player with a reason code (REMOVE_REASONS). Before the start the entry is deleted and the
    seat freed; after it the player is withdrawn - no new pairing, a game in play is played out and every result stays
    (only the server decides a result). The action is logged in the same transaction and the player is told
    (event_removed); they cannot enter again; a repeat changes nothing. Under the arena row, then the entry - the order
    of advance_swiss and leave. The entry is named by its own id, not the player's: a hidden child's account id never
    reaches the organiser.
    Refusals: event_organizer_only, event_reason_invalid, event_cancelled, arena_finished, event_remove_self,
    arena_not_joined (no such entry in this tournament, or it was removed a moment ago).
    """
    ensure_enabled()
    now = now or _now()
    event, row = await _event(db, event_id)
    if event.organizer_id != organizer.id:
        raise DomainError("event_organizer_only")
    if reason not in REMOVE_REASONS:
        raise DomainError("event_reason_invalid")
    row = await _lock_running(db, event, row, now)
    player = (await db.execute(select(ArenaPlayer).where(ArenaPlayer.id == entry_id, ArenaPlayer.arena_id == row.id)
                               .with_for_update().execution_options(populate_existing=True))).scalar_one_or_none()
    if player is None:
        raise DomainError("arena_not_joined")
    if player.user_id == organizer.id:
        raise DomainError("event_remove_self")
    target_id = player.user_id
    if await _removed(db, event.id, target_id):
        # Removed already (a double click, a second tab, a retry): after the start the entry stays, so the repeat
        # finds it - one entry in the log and one notification, whatever the second reason.
        return await view(db, event.id, organizer, now)
    if now < as_utc(row.starts_at) and row.current_round == 0:
        await db.execute(delete(ArenaReminder).where(ArenaReminder.arena_id == row.id,
                                                     ArenaReminder.user_id == target_id))
        await db.delete(player)
    else:
        player.withdrawn_at = player.withdrawn_at or now
        player.skip_round = None
    db.add(EventAction(event_id=event.id, actor_id=organizer.id, kind="removed", target_id=target_id, reason=reason,
                       created_at=now))
    await db.commit()
    await arena.leave_waiting(row.id, target_id)     # Redis after the commit: no row lock held across the network
    await _notify(db, [target_id], "event_removed", {"event_id": event.id, "title": event.title, "reason": reason})
    return await view(db, event.id, organizer, now)


async def _lock_running(db: AsyncSession, event: Event, row: Arena, now: datetime) -> Arena:
    """
    The arena row of a tournament the organiser changes, locked until the commit (the order of advance_swiss, then any
    entry), with the event read again under it. Refusals: event_cancelled, arena_finished.
    """
    row = (await db.execute(select(Arena).where(Arena.id == row.id).with_for_update()
                            .execution_options(populate_existing=True))).scalar_one()
    await db.refresh(event)
    if event.cancelled_at is not None:
        raise DomainError("event_cancelled")
    if row.finished_at is not None or (row.format not in arena.ROUND_FORMATS and now >= as_utc(row.ends_at)):
        raise DomainError("arena_finished")
    return row


async def roster(db: AsyncSession, event_id: int, organizer: User) -> JsonObject:
    """
    The organiser's list of the players who entered, to remove one: the entry id (the handle of remove), the name,
    withdrawn and checked in; and a Swiss's forbidden pairs as pairs of those entry ids (task 47.3c). A hidden child's
    name is masked as everywhere (kid_mode). Refusal: event_organizer_only.
    """
    ensure_enabled()
    event, row = await _event(db, event_id)
    if event.organizer_id != organizer.id:
        raise DomainError("event_organizer_only")
    rows = (await db.execute(select(ArenaPlayer.id, User.username, ArenaPlayer.withdrawn_at, ArenaPlayer.checked_in_at)
                             .join(User, User.id == ArenaPlayer.user_id)
                             .where(ArenaPlayer.arena_id == row.id, ArenaPlayer.user_id != organizer.id)
                             .order_by(func.lower(User.username)))).tuples().all()
    pairs = await _forbidden_pairs(db, event.id)
    out: JsonObject = {"players": [{"entry": entry, "username": name, "withdrawn": withdrawn is not None,
                                    "checked_in": checked is not None}
                                   for entry, name, withdrawn, checked in rows],
                       "forbidden_pairs": [[first, second] for first, second in pairs],
                       "forbidden_max": event_rules.FORBIDDEN_PAIRS_MAX}
    return await kid_mode.mask_hidden_players(db, organizer.id, out)


async def _forbidden_pairs(db: AsyncSession, event_id: int) -> list[tuple[int, int]]:
    """A tournament's forbidden pairs as stored (smaller entry first), in the order the organiser added them."""
    return list((await db.execute(select(EventForbiddenPair.first_entry, EventForbiddenPair.second_entry)
                                  .where(EventForbiddenPair.event_id == event_id)
                                  .order_by(EventForbiddenPair.id))).tuples())


async def _pair_request(db: AsyncSession, event_id: int, organizer: User, first: int, second: int,
                        now: datetime) -> tuple[Event, tuple[int, int]]:
    """
    The common part of forbid_pair and allow_pair: the organiser check, then the arena row locked (_lock_running),
    then the pair checked against the organiser's own entry and both entries found in this tournament. Returns the
    event and the pair as stored. Refusals: event_organizer_only, event_cancelled, arena_finished,
    event_pairs_swiss_only, event_pair_invalid, event_pair_self, arena_not_joined (an entry not in this tournament, or
    deleted a moment ago).
    """
    ensure_enabled()
    event, row = await _event(db, event_id)
    if event.organizer_id != organizer.id:
        raise DomainError("event_organizer_only")
    row = await _lock_running(db, event, row, now)
    # The organiser's own entry is read under the lock, so it cannot be replaced between the check and the write.
    own = await db.scalar(select(ArenaPlayer.id).where(ArenaPlayer.arena_id == row.id,
                                                       ArenaPlayer.user_id == organizer.id))
    pair = event_rules.check_forbidden_pair(row.format, first, second, own)
    found = await db.scalar(select(func.count()).select_from(ArenaPlayer).where(
        ArenaPlayer.arena_id == row.id, ArenaPlayer.id.in_(pair)))
    if found != 2:
        raise DomainError("arena_not_joined")
    return event, pair


async def _pair_changes(db: AsyncSession, event_id: int) -> int:
    """How many times the organiser changed this tournament's forbidden pairs (the log's pair_* lines)."""
    return await db.scalar(select(func.count()).select_from(EventAction).where(
        EventAction.event_id == event_id, EventAction.kind.in_(("pair_forbidden", "pair_allowed")))) or 0


async def forbid_pair(db: AsyncSession, event_id: int, organizer: User, first: int, second: int,
                      now: datetime | None = None) -> JsonObject:
    """
    The organiser keeps two entered players of their Swiss apart (task 47.3c; section 15.2 of the owner's decisions):
    from the next round the pairing does not put them together while another complete pairing exists. At most
    event_rules.FORBIDDEN_PAIRS_MAX, counted under the arena lock, so two requests at once cannot pass the limit; a
    repeat changes nothing. The log records the action without names (pair_forbidden); at most
    event_rules.PAIR_CHANGES_MAX changes a tournament. Returns the organiser's list.
    Refusals: those of _pair_request, event_pairs_limit, event_pairs_changes.
    """
    now = now or _now()
    event, (low, high) = await _pair_request(db, event_id, organizer, first, second, now)
    stored = await _forbidden_pairs(db, event.id)
    if (low, high) not in stored:
        event_rules.check_forbidden_count(len(stored))
        event_rules.check_pair_changes(await _pair_changes(db, event.id))
        db.add(EventForbiddenPair(event_id=event.id, first_entry=low, second_entry=high))
        db.add(EventAction(event_id=event.id, actor_id=organizer.id, kind="pair_forbidden", created_at=now))
    await db.commit()
    return await roster(db, event.id, organizer)


async def allow_pair(db: AsyncSession, event_id: int, organizer: User, first: int, second: int,
                     now: datetime | None = None) -> JsonObject:
    """
    The organiser lets two players of their Swiss meet again (task 47.3c): the forbidden pair is deleted and logged
    (pair_allowed); a pair that was not forbidden changes nothing. A change counts towards
    event_rules.PAIR_CHANGES_MAX like a forbidden pair. Returns the organiser's list.
    Refusals: those of _pair_request, event_pairs_changes.
    """
    now = now or _now()
    event, (low, high) = await _pair_request(db, event_id, organizer, first, second, now)
    if (low, high) in await _forbidden_pairs(db, event.id):
        event_rules.check_pair_changes(await _pair_changes(db, event.id))
    gone = await db.execute(delete(EventForbiddenPair).where(
        EventForbiddenPair.event_id == event.id, EventForbiddenPair.first_entry == low,
        EventForbiddenPair.second_entry == high))
    if gone.rowcount:  # type: ignore[attr-defined]
        db.add(EventAction(event_id=event.id, actor_id=organizer.id, kind="pair_allowed", created_at=now))
    await db.commit()
    return await roster(db, event.id, organizer)


async def log(db: AsyncSession, event_id: int, viewer: User) -> JsonObject:
    """
    The organiser's log, newest first: the action, when, the player it was about and the reason. Shown to the
    organiser, to whoever has an entry (withdrawn too - one who left before the start has none any more) and to a
    removed player - the people the actions concern (section 15.7); others get event_log_closed. Names of hidden
    children are masked (kid_mode).
    """
    ensure_enabled()
    event, row = await _event(db, event_id)
    concerned = viewer.id == event.organizer_id or await _removed(db, event.id, viewer.id) or await db.scalar(
        select(ArenaPlayer.id).where(ArenaPlayer.arena_id == row.id, ArenaPlayer.user_id == viewer.id)) is not None
    if not concerned:
        raise DomainError("event_log_closed")
    rows = (await db.execute(select(EventAction.kind, EventAction.created_at, User.username, EventAction.reason)
                             .outerjoin(User, User.id == EventAction.target_id)
                             .where(EventAction.event_id == event.id)
                             .order_by(EventAction.created_at.desc(), EventAction.id.desc())
                             .limit(LOG_SIZE))).tuples().all()
    out: JsonObject = {"entries": [{"kind": kind, "at": as_utc(at).isoformat(), "username": name, "reason": reason}
                                   for kind, at, name, reason in rows]}
    return await kid_mode.mask_hidden_players(db, viewer.id, out)


def _view(event: Event, row: Arena, now: datetime, viewer: User | None, *, open_games: int = 0, players: int = 0,
          entry: ArenaPlayer | None = None, admitted: bool = False, organizer: str | None = None,
          removed: bool = False) -> JsonObject:
    """
    The tournament card: its own fields and its arena's (format, control, start, end, status). For a signed-in viewer:
    joined; may_enter - "Enter" would work now (the audience lets them in, the tournament is not cancelled, full or
    closed, no fair-play flag, not removed by the organiser); needs_code - the audience is a code they have not given
    yet (the client asks for it); removed - the organiser removed them (task 47.5).
    The club or team id only for those the audience lets in (others do not learn a private club's id), the entry code
    only for the organiser.
    """
    out: JsonObject = {
        "id": event.id, "title": event.title, "description": event.description, "audience": event.audience,
        "max_players": event.max_players, "players": players, "organizer_id": event.organizer_id,
        "organizer": organizer,
        "checkin_minutes": event.checkin_minutes, "late_rounds": event.late_rounds, "round_gap_s": event.round_gap_s,
        "tiebreaks": list(tiebreaks.stored_order(event.tiebreaks, row.format)),
        "next_round_at": as_utc(row.next_round_at).isoformat() if row.next_round_at else None,
        "cancelled": event.cancelled_at is not None, "arena": arena.view(row, now, open_games)}
    if viewer is None:
        return out
    entry_open = (event.cancelled_at is None and not viewer.is_cheater and out["arena"]["status"] != "finished"
                  and (row.format != "arena" or now < arena.last_start(row))
                  and (row.format != "swiss" or event_rules.late_entry_open(row.current_round, event.late_rounds)))
    is_organizer = viewer.id == event.organizer_id
    joined = entry is not None
    withdrawn = entry is not None and entry.withdrawn_at is not None
    returning = withdrawn and entry_open and not removed   # one who left may come back while entry is open
    out["me"] = {"joined": joined, "organizer": is_organizer, "may_enter": returning or (entry_open and not joined and admitted
                                                            and players < event.max_players),
                 "needs_code": event.audience == "code" and not (joined or is_organizer),
                 "checked_in": entry is not None and entry.checked_in_at is not None,
                 "withdrawn": withdrawn,
                 "skip_round": entry.skip_round if entry is not None and (entry.skip_round or 0) > row.current_round
                 else None,
                 "requested_byes": entry.requested_byes if entry is not None else 0,
                 "removed": removed,
                 "checkin_open": joined and event_rules.checkin_open(as_utc(row.starts_at), event.checkin_minutes, now)}
    if admitted or joined:
        out["audience_ref"] = event.audience_ref
    if is_organizer:
        out["entry_code"] = event.entry_code
    return out


async def view(db: AsyncSession, event_id: int, viewer: User | None = None, now: datetime | None = None) -> JsonObject:
    """The card of a tournament; event_not_found if there is none."""
    ensure_enabled()
    now = now or _now()
    event, row = await _event(db, event_id)
    players, unfinished = await arena.counts(db, [row.id])
    entry: ArenaPlayer | None = None
    admitted = removed = False
    if viewer is not None:
        entry = await db.scalar(select(ArenaPlayer).where(ArenaPlayer.arena_id == row.id,
                                                          ArenaPlayer.user_id == viewer.id))
        removed = await _removed(db, event.id, viewer.id)
        admitted = not removed and await _may_enter(db, event, viewer, None)
    names = await _organizer_names(db, [event.organizer_id])
    card = _view(event, row, now, viewer, open_games=unfinished.get(row.id, 0), players=players.get(row.id, 0),
                 entry=entry, admitted=admitted, organizer=names.get(event.organizer_id or 0), removed=removed)
    return _hide_masked_ids(await kid_mode.mask_hidden_players(db, viewer.id if viewer else None, card,
                                                               name_keys=("organizer",)))
