# --- FILE: src/api/arenas.py ---
"""
Arenas - tournaments between people (task 17.2): schedule, joining, "Play", table, start reminder. Rules -
src/services/arena.py, schedule by conference - src/services/arena_schedule.py.

Lists and the arena page are open to everyone; joining, "Play" and reminders - only for logged-in users. Arenas, participants
and games
live in the tables arenas, arena_players, arena_games, arena_reminders; who is waiting for a pairing now - in Redis
(arena:{id}:waiting). The arena games themselves go through the shared game WebSocket (src/api/websockets.py).
Monthly arena league (GET /arenas/league) - src/services/arena_league.py. GET /arenas/mine - the running arena the
player is in, for the warning before another game (task 48.24).
"""

from datetime import datetime, timedelta

from fastapi import APIRouter, Depends, HTTPException, Path, Query, Request, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from src.api.conferences import SEASON
from src.api.deps import get_current_user
from src.api.fair_play import optional_user_id
from src.api.rate_limit import rate_limit, section_limit
from src.api.route_params import RowId
from src.core.errors import DomainError
from src.core.types import JsonObject
from src.db.session import end_reads, get_db
from src.models.arena import Arena
from src.models.user import USERNAME_COLUMN_LENGTH, RatingCategory, User
from src.services import arena as service
from src.services import (
    arena_awards,
    arena_chat,
    arena_league,
    arena_live,
    civility,
    conferences,
    contact_rules,
    events,
    kid_mode,
    moderation,
)
from src.services.matchmaker import MatchmakingError
from src.services.switches import switch_guard

router = APIRouter(dependencies=[Depends(section_limit("arenas"))])
# The top boards poll (task 48.34): every open arena page reads it every 3 s, so it has its own counter, as the lobby polls
# do - a school class of guests on one address must not use up the arenas section, the page included. Included before
# `router` (src/main.py).
boards_router = APIRouter(dependencies=[Depends(rate_limit("arena_boards", "RATE_LIMIT_ARENA_BOARDS",
                                                           "RATE_LIMIT_ARENA_BOARDS_GUEST", code="rate_limited"))])

# How long a finished arena stays visible in the list.
RECENT = timedelta(hours=6)
# HTTP statuses for service refusal codes; all other refusals are 409 (conflict with the arena state).
_CODES = {"arena_not_found": status.HTTP_404_NOT_FOUND, "arena_player_not_found": status.HTTP_404_NOT_FOUND,
          "arena_fair_play": status.HTTP_403_FORBIDDEN,
          "match_wrong_conference": status.HTTP_403_FORBIDDEN, "match_no_conference": status.HTTP_403_FORBIDDEN,
          "event_entry_only": status.HTTP_403_FORBIDDEN, "arena_chat_participants_only": status.HTTP_403_FORBIDDEN,
          "arena_chat_audience_only": status.HTTP_403_FORBIDDEN,
          "arena_chat_kid_mode": status.HTTP_403_FORBIDDEN, "writing_banned": status.HTTP_403_FORBIDDEN,
          "arena_chat_empty": status.HTTP_422_UNPROCESSABLE_CONTENT,
          "arena_chat_flagged": status.HTTP_422_UNPROCESSABLE_CONTENT,
          "arena_chat_unavailable": status.HTTP_503_SERVICE_UNAVAILABLE}


def _http(exc: DomainError) -> HTTPException:
    return exc.to_http(_CODES.get(exc.code, status.HTTP_409_CONFLICT))


async def _views(db: AsyncSession, rows: list[Arena], now: datetime) -> list[JsonObject]:
    """Arena cards of the list: the number of participants and games in progress - two queries for the whole list."""
    players, unfinished = await service.counts(db, [a.id for a in rows])
    return [{**service.view(a, now, unfinished.get(a.id, 0)), "players": players.get(a.id, 0)} for a in rows]


@router.get("", response_model=None)
async def list_arenas(request: Request, db: AsyncSession = Depends(get_db)) -> JsonObject:
    """
    Arenas in progress, upcoming (6 hours ahead) and recently finished; the schedule is topped up on request.
    Finished arenas that nobody joined are not shown: with a schedule of five conferences they would clutter the list.
    """
    await service.ensure_schedule(db)
    now = service._now()
    rows = list((await db.execute(
        select(Arena).where(Arena.ends_at > now - RECENT, Arena.starts_at < now + service.LOOKAHEAD,
                            service.site_arena())
        .order_by(Arena.starts_at, Arena.id)
    )).scalars().all())
    views = await _views(db, rows, now)
    shown = {"arenas": [v for v in views if v["status"] != "finished" or v["players"] > 0]}
    return await kid_mode.mask_hidden_players(db, await optional_user_id(request, db), shown)


@router.get("/league", response_model=None)
async def arena_league_table(request: Request, category: RatingCategory = Query("blitz"),
                             season: str | None = Query(None, pattern=SEASON),
                                                        db: AsyncSession = Depends(get_db)) -> JsonObject:
    """
    Monthly arena league: players by the sum of arena points of the season (the current month by default) in a time-control
    category. It does not affect
    the rating. Open to everyone; for a logged-in user - their row (me), even if they are below the first rows of the table.
    """
    viewer_id = await optional_user_id(request, db)
    return await kid_mode.mask_hidden_players(db, viewer_id, await arena_league.league(db, category, season, viewer_id))


@router.get("/current", response_model=None)
async def current_arena(db: AsyncSession = Depends(get_db)) -> JsonObject:
    """
    For the lobby: an arena that can be joined and played right now (pairings are still being created) - the one with more
    players;
    otherwise the nearest by start time. An arena that is only finishing its games does not go into the announcement.
    """
    await service.ensure_schedule(db)
    now = service._now()
    rows = list((await db.execute(
        select(Arena).where(Arena.ends_at > now, Arena.starts_at < now + service.LOOKAHEAD, service.site_arena())
        .order_by(Arena.starts_at, Arena.id)
    )).scalars().all())
    views = await _views(db, rows, now)
    running = [v for v in views if v["status"] == "running"]
    if running:
        return {"arena": max(running, key=lambda v: (v["players"], -v["id"]))}
    upcoming = [v for v in views if v["status"] == "scheduled"]
    return {"arena": upcoming[0] if upcoming else None}


@router.get("/mine", response_model=None)
async def my_running_arena(user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)) -> JsonObject:
    """
    The running arena the player has joined and not left (service.running_entry), as a card, or null: the New game window
    and the bot tournament pages warn that another game pauses it (task 48.24, owner decision 16.12.2026).
    """
    arena = await service.running_entry(db, user.id)
    return {"arena": None if arena is None else service.view(arena)}


@router.get("/{arena_id}", response_model=None)
async def get_arena(arena_id: RowId, request: Request, db: AsyncSession = Depends(get_db)) -> JsonObject:
    """
    Arena page: card, table, conference standings and - for a logged-in player - their state (participating or not, left
    after the start, waiting for a pairing, game in progress, the score against the latest opponent, reminder, prize place
    after the results). The board polls it too during and after an arena game (its arena panel). It also advances the
    Swiss: a round may have finished.
    """
    user_id = await optional_user_id(request, db)
    try:
        arena = await service.get(db, arena_id)
    except DomainError as exc:
        raise _http(exc) from None
    if arena.format in service.ROUND_FORMATS:  # a round may have finished and the tournament may have started
        await service.advance_swiss(db, arena)
        await db.commit()
    me = None
    if user_id is not None:
        entry = await service._player(db, arena.id, user_id)
        joined = entry is not None
        # The player may be in another division of this arena (33.2) - the client will go there.
        division_id = None
        if not joined:
            for item in await service.divisions(db, arena):
                if item.id != arena.id and await service._player(db, item.id, user_id) is not None:
                    division_id = item.id
        me = {"username": getattr(await db.get(User, user_id), "username", None),  # the results find the player's row by name
              "joined": joined, "waiting": user_id in await service.waiting_ids(arena.id),
              # Left the tournament after its start (the entry stays for the results): no new pairing, no "Leave" button.
              "withdrawn": entry is not None and entry.withdrawn_at is not None,
              "current_game_id": await service.current_game(db, arena.id, user_id) if joined else None,
              # The score against the opponent of the latest game here (owner request 19.12.2026), beside the board.
              "versus": await service.versus(db, arena.id, user_id) if joined else None,
              "division_arena_id": division_id,
              "reminder": await service.has_reminder(db, arena.id, user_id),
              # Prize place (33.5) - only when awards are handed out, i.e. the results are final.
              "podium_place": await arena_awards.place_of(db, arena.id, user_id) if joined else None}
    card = service.view(arena, None, await service.open_games(db, arena.id))
    # One read of the arena's games for the table and, once the arena is over, the numbers under the podium (task 33.7,
    # src/services/arena_results.py); a running arena gets none - the page polls it every few seconds (task 39.13).
    # A guest reads a table at most a couple of seconds old (task 43.12, service.guest_results).
    read_results = service.results if user_id is not None else service.guest_results
    table, numbers = await read_results(db, arena.id, with_summary=card["status"] == "finished")
    page = {**card, "standings": table, "summary": numbers,
            # How equal points are decided, in order (task 46.6): named under the table.
            "tiebreaks": await service.tiebreak_codes(db, arena.id),
            # Conference standings of the arena (33.6): the sum of points of the best participants of each conference.
            "conferences": await conferences.arena_table(db, arena.id), "me": me,
            # Conference match: the score of the sides and boards (src/services/conference_match_rules.py).
            "match": await service.match_view(db, arena) if arena.format == "match" else None,
            # The custom tournament this arena runs (sprint 47): entered from its own page, /events/{id}.
            "event_id": await service.event_of(db, arena)}
    # A child the viewer may not see stays in the table and on the boards, anonymous (task 44.5).
    return await kid_mode.mask_hidden_players(db, user_id, page)


@router.post("/{arena_id}/join", response_model=None, dependencies=[Depends(switch_guard("arenas"))])
async def join_arena(arena_id: RowId, db: AsyncSession = Depends(get_db),
                     user: User = Depends(get_current_user)) -> JsonObject:
    """
    Joining an arena - any registered player without the unfair-play flag; on overflow the player goes into
    another division - its id is in the response. One who left after the start comes back the same way, while entry is
    open (service.come_back, under join's lock).
    """
    try:
        player = await service.join(db, await service.get(db, arena_id), user)
    except DomainError as exc:
        raise _http(exc) from None
    if service.come_back(player):
        await db.commit()
    return {"joined": True, "arena_id": player.arena_id}


@router.post("/{arena_id}/leave", response_model=None)
async def leave_arena(arena_id: RowId, db: AsyncSession = Depends(get_db),
                      user: User = Depends(get_current_user)) -> JsonObject:
    """
    Leave an arena (owner report 13.12.2026: a player can always get out): before the start the entry is gone, after it the
    results stay and no new game comes (service.withdraw). A player tournament is left from its own page
    (POST /events/{id}/leave, event_entry_only here); a finished arena and a conference match (a team's board) cannot be.
    """
    try:
        arena = await service.get(db, arena_id)
        if await service.event_of(db, arena) is not None:
            raise DomainError("event_entry_only")
        if arena.format == "match":
            raise DomainError("arena_match_no_leave")
        if service.status(arena) == "finished":
            raise DomainError("arena_finished")
        entry_arena_id = await service.withdraw(db, arena, user.id)
    except DomainError as exc:
        raise _http(exc) from None
    await db.commit()
    await service.leave_waiting(entry_arena_id, user.id)   # Redis after the commit: no row lock across the network
    return {"left": True}


@router.post("/{arena_id}/remind", response_model=None)
async def remind(arena_id: RowId, db: AsyncSession = Depends(get_db), user: User = Depends(get_current_user)) -> JsonObject:
    """"Remind me": shortly before the arena starts the player gets a notification (33.4). Only before it starts."""
    try:
        return {"reminder": await service.set_reminder(db, await service.get(db, arena_id), user.id, True)}
    except DomainError as exc:
        raise _http(exc) from None


@router.delete("/{arena_id}/remind", response_model=None)
async def forget_reminder(arena_id: RowId, db: AsyncSession = Depends(get_db),
                          user: User = Depends(get_current_user)) -> JsonObject:
    """Cancel one's own reminder about the arena start."""
    try:
        return {"reminder": await service.set_reminder(db, await service.get(db, arena_id), user.id, False)}
    except DomainError as exc:
        raise _http(exc) from None


@router.post("/{arena_id}/ready", response_model=None, dependencies=[Depends(switch_guard("arenas"))])
async def ready(arena_id: RowId, db: AsyncSession = Depends(get_db), user: User = Depends(get_current_user)) -> JsonObject:
    """
    "Play": a pairing with another waiting player or waiting (the client repeats the request). The waiting mark in Redis is
    considered
    valid for arena.WAIT_TTL_S seconds - whoever stops repeating the request no longer waits.
    """
    try:
        return await service.ready(db, await service.get(db, arena_id), user)
    except MatchmakingError as exc:
        raise exc.to_http(status.HTTP_409_CONFLICT) from None
    except DomainError as exc:
        raise _http(exc) from None


@router.post("/{arena_id}/leave-waiting", response_model=None)
async def leave_waiting(arena_id: RowId, db: AsyncSession = Depends(get_db),
                        user: User = Depends(get_current_user)) -> JsonObject:
    """Stop waiting for a pairing: removes the player from the arena waiting list in Redis (and remembers it for a
    moment, so a failed pair start does not put them back - arena.cancel_waiting). Only a player of the arena leaves a
    mark (task 39.217): anyone else - or any arena id - has nothing to cancel, and writes nothing."""
    joined = await service.is_player(db, arena_id, user.id)
    await end_reads(db)                                  # no database connection held across the Redis calls
    if joined:
        await service.cancel_waiting(arena_id, user.id)
    return {"waiting": False}


class ChatIn(BaseModel):
    """A line for the tournament chat; the service collapses spaces and cuts it to arena_chat.MAX_TEXT."""
    text: str = Field(..., max_length=1000)


async def _chat_view(db: AsyncSession, user: User, root_id: int, since: str | None) -> list[JsonObject]:
    """
    The tournament chat as this player may see it: no lines from a player with a block between them (either way), the
    name of a child the viewer may not see masked, the writer's id never sent (mine marks the viewer's own lines).
    """
    await end_reads(db)                  # no pool connection held across the Redis read (task 39.236)
    found = await arena_chat.lines(root_id, since)
    hidden = await contact_rules.blocked_among(db, user.id, {int(line["from_id"]) for line in found} - {user.id})
    shown = [{"id": line["id"], "from": line["from"], "text": line["text"], "at": line["at"],
              "mine": line["from_id"] == user.id} for line in found if line["from_id"] not in hidden]
    await kid_mode.mask_hidden_players(db, user.id, shown, name_keys=("from",))
    return shown


async def _may_write(db: AsyncSession, arena: Arena, user: User) -> None:
    """
    Who writes in the tournament chat: a participant (any division; one who left by themselves too, but not one the
    organiser of a custom tournament removed, task 39.169), not a child, not chat-banned.
    """
    if kid_mode.is_kid(user):
        raise DomainError("arena_chat_kid_mode")
    moderation.ensure_may_write(user)
    if (not await service.has_entry(db, arena, user.id)
            or await events.removed_from(db, arena.parent_id or arena.id, user.id)):
        raise DomainError("arena_chat_participants_only")


@boards_router.get("/{arena_id}/boards", response_model=None)
async def get_top_boards(arena_id: RowId, request: Request, db: AsyncSession = Depends(get_db)) -> JsonObject:
    """
    The arena's top boards live (task 48.34): the leaders' games in progress, best first, each with its position, last
    move and clocks, read by the arena page every few seconds (src/services/arena_live.py). The viewer gets only the games
    the main board would let them watch (a hidden child or a block takes a game off).
    """
    viewer_id = await optional_user_id(request, db)
    try:
        await service.get(db, arena_id)          # arena_not_found; the answer names only what arena_live lets through
    except DomainError as exc:
        raise _http(exc) from None
    return {"boards": await arena_live.top_boards(db, arena_id, viewer_id)}


@router.get("/{arena_id}/players/{username}", response_model=None)
async def get_player_games(arena_id: RowId, request: Request,
                           username: str = Path(..., min_length=1, max_length=USERNAME_COLUMN_LENGTH),
                           db: AsyncSession = Depends(get_db)) -> JsonObject:
    """
    One player's games in this arena (task 48.34): the opponents, colours, outcomes and points, oldest first - the card a
    click on a name in the table opens. A child the viewer may not see is masked as on the table
    (src/services/arena_live.py); arena_player_not_found - nobody of that name plays here.
    """
    viewer_id = await optional_user_id(request, db)
    try:
        await service.get(db, arena_id)          # arena_not_found; player_games masks a hidden child itself
        return await arena_live.player_games(db, arena_id, username, viewer_id)
    except DomainError as exc:
        raise _http(exc) from None


@router.get("/{arena_id}/chat", response_model=None)
async def get_chat(arena_id: RowId, since: str | None = Query(None, pattern=arena_chat.LINE_ID_PATTERN),
                   db: AsyncSession = Depends(get_db),
                   user: User = Depends(get_current_user)) -> JsonObject:
    """
    The tournament chat (owner request 13.12.2026): lines newer than `since`, oldest first, read by any signed-in player
    on the arena page; can_write says whether this player may add one. A child gets no chat (kid_mode true): free text
    from strangers is what kid mode keeps away. A custom tournament with a closed audience is read only by that audience,
    its participants and its organiser (audit 39.79); anyone else gets arena_chat_audience_only.
    """
    try:
        arena = await service.get(db, arena_id)
        if kid_mode.is_kid(user):
            return {"lines": [], "can_write": False, "kid_mode": True}
        root_id = arena.parent_id or arena.id
        if not (await events.audience_may_read(db, root_id, user) or await service.has_entry(db, arena, user.id)):
            raise DomainError("arena_chat_audience_only")
        try:
            await _may_write(db, arena, user)
            can_write = True
        except DomainError:
            can_write = False
        return {"lines": await _chat_view(db, user, root_id, since), "can_write": can_write, "kid_mode": False}
    except DomainError as exc:
        raise _http(exc) from None


@router.post("/{arena_id}/chat", response_model=None,
             dependencies=[Depends(rate_limit("arena_chat", "RATE_LIMIT_ARENA_CHAT", code="rate_limited"))])
async def post_chat(arena_id: RowId, payload: ChatIn, db: AsyncSession = Depends(get_db),
                    user: User = Depends(get_current_user)) -> JsonObject:
    """
    A line in the tournament chat - the same rules as every other chat (task 39.15): a moderator's chat ban, no insult
    (refused with arena_chat_flagged, so it can be rewritten), no child; only a participant writes. The answer is the
    line as the others see it.
    """
    try:
        arena = await service.get(db, arena_id)
        await _may_write(db, arena, user)
        if civility.offensive(payload.text):
            raise DomainError("arena_chat_flagged")
        await end_reads(db)              # no pool connection held across the Redis write (task 39.236)
        line = await arena_chat.post(arena.parent_id or arena.id, user.id, user.username, payload.text)
    except DomainError as exc:
        raise _http(exc) from None
    return {"id": line["id"], "from": line["from"], "text": line["text"], "at": line["at"], "mine": True}

