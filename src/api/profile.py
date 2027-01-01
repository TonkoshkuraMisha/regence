# --- FILE: src/api/profile.py ---
"""
The player's profile and everything that pages read about games over HTTP (/profile).

* /me and /me/settings - one's own profile: ratings, the provisional rating flag, language, theme, avatar, country.
  /me also says whether a newer edition of the terms awaits the player (consent_outdated, task 36.4).
* /leaderboard - the leaderboard by time-control category: without bots and archived players, without deleted
  accounts and players with the unfair-play flag.
* /{username}, /stats, /rating-history, /games, /achievements - the public profile. The rating history is taken from
  the values saved when each game finished (games.*_initial_rating and *_rating_delta), and is not
  recomputed.
* /games/my-active - a snapshot of the game in progress (position, clocks, colour, berserk, a gone opponent's claim
  window): the client takes it on page load
  and by polling - in case the WebSocket event did not arrive. /games/{id}/summary - the game result for a client that
  missed game_over. /games/live - games in progress right now (for spectators).
* /matchmaking/* - the same lobby actions as over WebSocket (challenge, cancel, accept), in case the socket drops;
  protected from a race with the WebSocket message - the game is created by src/services/matchmaker.py. /matchmaking/queue -
  the list of open challenges.
* /games/ref/{ref} - a game link's numeric and public ids (task 35.14b).
* /games/{id}/pgn - the game record as a file. /games/{id}/blindfold - the "blindfold" mark on one's own casual game.

Login is required for /me, /me/settings, /games/my-active, /matchmaking/join, /leave, /accept and /invite/{code}/cancel
and /games/{id}/blindfold;
the rest is open to everyone. Where the data comes from: profiles and archive - tables users and games, games in progress and
the lobby - Redis.

Archived champion pages load their games on first access (src/db/seed.ensure_champion_seeded).
"""

from collections.abc import Awaitable
from datetime import datetime
from typing import Annotated, Any, Literal, cast

from fastapi import APIRouter, Depends, Path, Query
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import ColumnElement, and_, asc, case, desc, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from src.api.bots import CUSTOM_BOT_USERNAME
from src.api.deps import get_current_user, optional_user
from src.api.rate_limit import rate_limit, section_limit
from src.api.route_params import RowId
from src.api.ws_protocol import TICKET_MAX_CHARS, TICKET_PATTERN, BaseTimeMs, IncrementMs, LobbyRating
from src.core.config import settings
from src.core.errors import ApiError
from src.core.moments import as_utc
from src.core.public_ids import MAX_NUMERIC_ID, PUBLIC_ID_RE
from src.core.types import JsonObject
from src.db.seed import ensure_champion_seeded, extract_pgn_metadata, get_champion_meta
from src.db.session import get_db
from src.models.arena import ArenaGame
from src.models.game import Game, GameStatus
from src.models.game_outcome import GameResult
from src.models.rating_history import RatingHistory
from src.models.tournament import TournamentGame
from src.models.user import RatingCategory, User
from src.schemas.user import username_key
from src.services import (
    account_state,
    achievements,
    activity,
    arena_awards,
    kid_mode,
    legal,
    player_kinds,
    player_marks,
    sponsors,
)
from src.services.avatars import AVATAR_MAX_LENGTH, is_valid_avatar
from src.services.conferences import conference_of
from src.services.ladder import current_rung as ladder_current_rung
from src.services.ladder import rungs as ladder_rungs
from src.services.played_games import finished_games
from src.services.rating import (
    ESTIMATED_MOVES,
    category_duration_bounds_ms,
    classify_time_control,
    is_provisional,
    provisional_categories,
    rated_game,
)

router = APIRouter(prefix="/profile", tags=["Profile & Games"], dependencies=[Depends(section_limit("profile"))])
# The lobby's polls (task 43.12, review): every open board asks for the queue and the live games every few seconds (more
# often while searching), so they have their own, higher counter - a school class of guests on one address must not use up
# the profile section for everyone. Included before `router` (src/main.py).
lobby_router = APIRouter(prefix="/profile", tags=["Profile & Games"],
                         dependencies=[Depends(rate_limit("lobby", "RATE_LIMIT_LOBBY", "RATE_LIMIT_LOBBY_GUEST",
                                                          code="rate_limited"))])


class QueueJoinRequest(BaseModel):
    """
    A lobby challenge over HTTP: time control, the opponent rating bounds and the game type (rated by default). The
    bounds are the socket's join_queue ones (ws_protocol, audit 39.85): the same challenge, whichever channel sent it.
    """
    base_time_ms: BaseTimeMs = 180000
    increment_ms: IncrementMs = 0
    min_rating: LobbyRating | None = None
    max_rating: LobbyRating | None = None
    rated: bool = True


async def _resolve_user(db: AsyncSession, username: str, viewer: User | None) -> User | None:
    """
    The player by the name from the address; a deleted or closed account (tasks 17.5, 23.1) has no public profile or
    games, and neither has a child for a viewer the child does not follow (task 44.5, kid_mode.hidden_kids) - the
    callers answer user_not_found, exactly as for an unknown name.
    """
    user = await _find_user(db, username)
    if user is None or account_state.is_closed(user):
        return None
    if user.kid_mode and await kid_mode.hidden_kids(db, viewer.id if viewer else None, [user.id]):
        return None
    return user


async def _find_user(db: AsyncSession, username: str) -> User | None:
    """
    The users record by the name from the address. Order: a champion of the archive (their games are loaded from PGN on first
    access -
    src/db/seed.py) -> the exact name -> the name case-insensitively among accounts (username_key) -> case-insensitively
    among archived players and bots. Deleted accounts are cut off by _resolve_user.
    """
    champ_meta = get_champion_meta(username)
    if champ_meta is not None:
        champ_user = await ensure_champion_seeded(db, champ_meta["id"])
        if champ_user is not None:
            return champ_user

    result = await db.execute(select(User).where(User.username == username))
    user = result.scalars().first()
    if user:
        return user

    # Case-insensitively (/profile/Alice for alice) - only an exact name match. A substring
    # search (ILIKE '%name%') would open, for a non-existent or mistyped name, the profile and
    # games of a stranger, and "%" and "_" in the address matched anyone.
    result = await db.execute(select(User).where(User.username_key == username_key(username)))
    user = result.scalars().first()
    if user:
        return user

    # Archived players and bots without username_key.
    result = await db.execute(
        select(User).where(func.lower(User.username) == username.lower()).order_by(User.id).limit(1)
    )
    return result.scalars().first()


async def _build_active_game_payload(db: AsyncSession, game_id: int, user_id: int) -> JsonObject | None:
    """
    Builds a full snapshot of the active game for the player (colour, clocks, FEN, PGN, state version) from the game state in
    Redis; None - the game is not in progress or the player does not take part in it. The clock of the side that is thinking is
    reduced by the time that has passed since the last move. Built as the WebSocket match_found event (the event field is
    set), but without the field variant, which is in the snapshot at WebSocket connection
    (src/api/websockets._active_game_snapshot); the arena fields, arena_id among them, are the same (berserk_fields).
    """
    from src.services.game_state import (
        berserk_fields,
        is_rated_state,
        live_clock_ms,
        opponent_gone_fields,
        pending_draw_offer,
        state_manager,
    )

    state = await state_manager.get_game_state(game_id)
    if not state or state.get("status") != "in_progress":
        return None

    white_id = int(state["white_id"])
    black_id = int(state["black_id"])
    if int(user_id) not in (white_id, black_id):
        return None

    white_user = await db.get(User, white_id)
    black_user = await db.get(User, black_id)
    category = classify_time_control(int(state.get("base_time_ms", 180000)), int(state.get("increment_ms", 0)))

    now_ms = state_manager.clock.now_ms()  # the injected clock (ADR-002), as the WebSocket snapshot reads it
    # The clocks as they are now, by the one rule the WebSocket snapshot uses (game_state.live_clock_ms): the mover's
    # runs down and, in an hourglass game, the waiting side's grows by as much. The client reconciles a drifted clock
    # from this answer (task 39.71), so a waiting clock left at its stored value would be pulled back on every poll.
    clocks = {"white_time_ms": state.get("white_time_ms", 180000), "black_time_ms": state.get("black_time_ms", 180000),
              "last_move_at": state.get("last_move_at", now_ms), "turn": state.get("turn", "white"),
              "hourglass": state.get("hourglass")}
    white_time = max(0, live_clock_ms(clocks, "white", now_ms))
    black_time = max(0, live_clock_ms(clocks, "black", now_ms))

    return {
        "active": True,
        "event": "match_found",
        "game_id": int(game_id),
        "color": "white" if int(user_id) == white_id else "black",
        "opponent_id": black_id if int(user_id) == white_id else white_id,
        "white_username": white_user.username if white_user else "",
        "white_rating": white_user.rating_for(category) if white_user else 1200,
        "black_username": black_user.username if black_user else "",
        "black_rating": black_user.rating_for(category) if black_user else 1200,
        **await player_marks.pair(db, white_user, black_user, category),
        "is_rated": is_rated_state(state),
        "base_time_ms": int(state.get("base_time_ms", 180000)),
        "increment_ms": int(state.get("increment_ms", 0)),
        "white_time_ms": white_time,
        "black_time_ms": black_time,
        "fen": state.get("board_fen"),
        "pgn": state.get("pgn", ""),
        "state_version": int(state.get("state_version", 0)),
        "draw_offer_from": pending_draw_offer(state),
        # An arena game (33.3): the berserk button and marks, and the arena the board leads back to, for a client that took
        # the game by polling rather than from WebSocket.
        **berserk_fields(state),
        # The opponent dropped out (task 41.4): a client that took the game by polling gets the claim panel too (51.3).
        **opponent_gone_fields(state, "white" if int(user_id) == white_id else "black", now_ms),
    }


@router.get("/me", response_model=None)
async def get_my_profile(current_user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)) -> JsonObject:
    """
    One's own profile: ratings, the unfair-play flag (the numeric trust factor is not given out), e-mail, categories with a
    provisional
    rating, language, theme, avatar, country and conference.
    """
    return {
        "id": current_user.id,
        "username": current_user.username,
        "bullet_rating": current_user.bullet_rating,
        "blitz_rating": current_user.blitz_rating,
        "rapid_rating": current_user.rapid_rating,
        "classical_rating": current_user.classical_rating,
        # The player sees their own flag; the numeric trust factor is not given out, so that it cannot be
        # used to calibrate bypassing anti-cheat.
        "is_cheater": current_user.is_cheater,
        "created_at": current_user.created_at,
        # The confirmed e-mail (task 17.5) - only to the player themselves.
        "email": current_user.email,
        # Re-acceptance of the terms (task 36.4, src/services/legal.py): true when a newer edition awaits the answer.
        "consent_outdated": legal.consent_outdated(current_user, settings.REQUIRE_TERMS_CONSENT),
        "terms_version": legal.TERMS_VERSION,
        # Provisional rating (task 17.8): categories where fewer than PROVISIONAL_GAMES games were played (K = 40).
        "provisional": provisional_categories(current_user),
        # Languages (task 17.7): the interface language from the profile and the "translation helper" mode.
        "language": current_user.language,
        "translation_helper": current_user.translation_helper,
        # Appearance (task 18.3): the theme set.
        "theme_preset": current_user.theme_preset,
        "avatar": current_user.avatar,
        # Whether others see my status dot (task 44.1).
        "show_presence": current_user.show_presence,
        # The sponsor badge (task 25.4) and since when.
        "sponsor": sponsors.badge(current_user),
        # Today's best tournament place (player_marks.py): a cup next to the name.
        "podium": (await player_marks.of_user(db, current_user))["podium"],
        "sponsor_since": current_user.sponsor_since.isoformat() if current_user.sponsor_since else None,
        # Conference (task 33.6): the country from the profile and its conference; chosen via PUT /conferences/me.
        "country": current_user.country,
        "conference": conference_of(current_user.country),
        # Kid mode (task 23.1, src/services/kid_mode.py) and whether turning it off needs the guardian code.
        "kid_mode": current_user.kid_mode,
        "kid_guardian_code": current_user.kid_guardian_hash is not None,
    }


class SettingsIn(BaseModel):
    language: Literal["en", "uk"] | None = None
    translation_helper: bool | None = None
    theme_preset: str | None = Field(None, min_length=1, max_length=32, pattern=r"^[a-z0-9_]+$")
    avatar: str | None = Field(None, max_length=AVATAR_MAX_LENGTH)
    show_presence: bool | None = None

    @field_validator("avatar")
    @classmethod
    def _known_avatar(cls, value: str | None) -> str | None:
        """Only a picture of a set bundled with the site (src/services/avatars.py); anything else is a 422, as before."""
        if value is not None and not is_valid_avatar(value):
            raise ValueError("unknown avatar")
        return value


@router.patch("/me/settings", response_model=None)
async def update_my_settings(payload: SettingsIn, db: AsyncSession = Depends(get_db),
                             current_user: User = Depends(get_current_user)) -> JsonObject:
    """
    Settings of one's own profile: the interface language and the "translation helper" mode (task 17.7), the theme set
    (18.3), the avatar (18.4) and whether others see my status dot (44.1, src/services/presence.py). Only the sent fields
    are changed; the response has all five values. The country is changed separately - PUT /conferences/me.
    """
    if payload.language is not None:
        current_user.language = payload.language
    if payload.translation_helper is not None:
        current_user.translation_helper = payload.translation_helper
    if payload.theme_preset is not None:
        current_user.theme_preset = payload.theme_preset
    if payload.avatar is not None:
        current_user.avatar = payload.avatar
    if payload.show_presence is not None:
        current_user.show_presence = payload.show_presence
    await db.commit()
    return {"language": current_user.language, "translation_helper": current_user.translation_helper,
            "theme_preset": current_user.theme_preset, "avatar": current_user.avatar,
            "show_presence": current_user.show_presence}


_LEADERBOARD_RATING_COLUMN: dict[RatingCategory, Any] = {
    "bullet": User.bullet_rating,
    "blitz": User.blitz_rating,
    "rapid": User.rapid_rating,
    "classical": User.classical_rating,
}


@router.get("/leaderboard", response_model=None)
async def get_leaderboard(
        category: RatingCategory = Query("blitz", description="Time-control category"),
        limit: int = Query(50, ge=1, le=100, description="Number of players in the top"),
        db: AsyncSession = Depends(get_db),
        viewer: User | None = Depends(optional_user),
) -> list[JsonObject]:
    """
    The leaderboard of a category: without bots and archived players, without deleted accounts and players with the unfair-play
    flag, and without a child for a viewer the child does not follow (task 44.5). Open to everyone. The order is by the
    current rating of the category (users.<category>_rating); equal ratings - more games played in the category first,
    then the earlier account (task 46.6, R-11: without a second key the order of equal ratings changed from one request
    to the next). Players with a provisional rating and those who have not yet played in the category are not excluded
    from the table: their row says ``provisional`` and the table shows "?" after the rating (task 46.6).
    """
    rating_column = _LEADERBOARD_RATING_COLUMN[category]
    games_column = getattr(User, f"{category}_games_played")
    query = (
        select(User)
        .where(*player_kinds.ranked_players(),  # the partial indexes ix_users_ranked_* (models/user.py)
               kid_mode.visible_clause(viewer.id if viewer else None))
        .order_by(desc(rating_column), desc(games_column), User.id)
        .limit(limit)
    )
    result = await db.execute(query)
    top_users = result.scalars().all()

    marks = await player_marks.of_users(db, top_users)
    return [
        {"rank": index + 1, "username": user.username, "avatar": user.avatar, **marks[user.id],
         "rating": user.rating_for(category), "provisional": is_provisional(user, category)}
        for index, user in enumerate(top_users)
    ]


@lobby_router.get("/games/my-active", response_model=None)
async def get_my_active_game(
        current_user: User = Depends(get_current_user),
        db: AsyncSession = Depends(get_db),
) -> JsonObject:
    """
    Returns the current active game of the authorised player (to synchronise the start and moves): the game id is from
    the Redis key user:{id}:current_game, the state is from there too. No game - {"active": false}.
    """
    from src.services.game_state import state_manager

    gid_str = await state_manager.redis.get(f"user:{current_user.id}:current_game")
    if not gid_str:
        return {"active": False}

    payload = await _build_active_game_payload(db, int(gid_str), current_user.id)
    if not payload:
        return {"active": False}
    return payload


async def _active_game_payload_or_none(db: AsyncSession, user_id: int) -> JsonObject | None:
    """A snapshot of the player's game in progress, if there is one - for a lobby request that lost the race with WebSocket."""
    from src.services.game_state import state_manager

    game_id = await state_manager.get_active_game_id(user_id)
    if game_id is None:
        return None
    return await _build_active_game_payload(db, game_id, user_id)


@router.post(
    "/matchmaking/join", response_model=None,
    dependencies=[Depends(rate_limit("matchmaking_join", "RATE_LIMIT_MATCHMAKING_JOIN", code="rate_limited"))],
)
async def join_matchmaking_http(
        req: QueueJoinRequest,
        current_user: User = Depends(get_current_user),
        db: AsyncSession = Depends(get_db),
) -> JsonObject:
    """Publishes a challenge to the lobby over HTTP (or starts a match immediately if an opponent is already waiting)."""
    from src.services.matchmaker import MatchmakingError, matchmaker

    # A plain value: join_queue may refuse after it rolled this session back (a lost players_busy race), which expires
    # current_user, and reading it then would be a lazy load (MissingGreenlet; cold audit 16.12).
    user_id = current_user.id
    try:
        matched_gid = await matchmaker.join_queue(
            user_id=user_id,
            username=current_user.username,
            rating=current_user.rating_for(classify_time_control(req.base_time_ms, req.increment_ms)),
            base_time_ms=req.base_time_ms,
            increment_ms=req.increment_ms,
            min_rating=req.min_rating,
            max_rating=req.max_rating,
            db=db,
            rated=rated_game(req.rated, current_user),
            provisional=is_provisional(current_user, classify_time_control(req.base_time_ms, req.increment_ms)),
        )
    except MatchmakingError as err:
        # The frontend duplicates the action over WS and HTTP: if WS has already started the game, we return it.
        payload = await _active_game_payload_or_none(db, user_id) if err.code == "self_in_game" else None
        if payload:
            return payload
        raise err.to_http(409) from err
    if matched_gid is not None:
        payload = await _build_active_game_payload(db, int(matched_gid), user_id)
        if payload:
            return payload
    return {"active": False, "queued": True}


@router.post("/matchmaking/leave", response_model=None)
async def leave_matchmaking_http(current_user: User = Depends(get_current_user)) -> JsonObject:
    """Removes the player's challenge from the lobby queue."""
    from src.services.matchmaker import matchmaker
    await matchmaker.withdraw(current_user.id)
    return {"status": "left"}


@router.post(
    "/matchmaking/invite/{code}/cancel", response_model=None,
    # Each call may write a short-lived withdrawal mark: bounded like the lobby join it pairs with.
    dependencies=[Depends(rate_limit("invite_cancel", "RATE_LIMIT_MATCHMAKING_JOIN", code="rate_limited"))],
)
async def cancel_invite_http(code: str = Path(..., min_length=4, max_length=16),
                             current_user: User = Depends(get_current_user),
                             db: AsyncSession = Depends(get_db)) -> JsonObject:
    """
    The author withdraws their invitation by link or direct challenge (direct_challenge.withdraw: the link goes, and so
    does the challenge notification of its addressees). A code that is gone, already accepted or someone else's - 404
    challenge_gone: the client drops its card either way.
    """
    from src.services import direct_challenge
    if not await direct_challenge.withdraw(db, current_user.id, code):
        raise ApiError(404, "challenge_gone")
    return {"status": "cancelled"}


@router.post("/matchmaking/accept/{target_user_id}", response_model=None)
async def accept_challenge_http(
        target_user_id: RowId,
        current_user: User = Depends(get_current_user),
        db: AsyncSession = Depends(get_db),
) -> JsonObject:
    """
    Accepts an opponent's challenge from the lobby over HTTP and returns the data of the game that has started.
    Safe against races with the WebSocket message accept_challenge. Kept for clients loaded before task 39.214a; the
    lobby now accepts by ticket (accept_ticket_http).
    """
    from src.services.connection_manager import manager
    from src.services.game_state import state_manager
    from src.services.matchmaker import matchmaker

    user_id = current_user.id
    if int(target_user_id) == user_id:
        raise ApiError(400, "own_challenge")
    return await _accept_and_reply(db, user_id, matchmaker.accept_by_id(
        int(target_user_id), user_id, connection_manager=manager, state_manager=state_manager, db=db))


@router.post("/matchmaking/accept-ticket/{ticket}", response_model=None)
async def accept_ticket_http(
        ticket: Annotated[str, Path(min_length=1, max_length=TICKET_MAX_CHARS, pattern=TICKET_PATTERN)],
        current_user: User = Depends(get_current_user),
        db: AsyncSession = Depends(get_db),
) -> JsonObject:
    """
    Accepts the lobby challenge a ticket names (task 39.214a: a hidden child's row carries no user id) and returns the
    data of the game that has started; the same races and answers as accept_challenge_http.
    """
    from src.services.connection_manager import manager
    from src.services.game_state import state_manager
    from src.services.matchmaker import matchmaker

    user_id = current_user.id
    return await _accept_and_reply(db, user_id, matchmaker.accept_ticket(
        ticket, user_id, connection_manager=manager, state_manager=state_manager, db=db))


async def _accept_and_reply(db: AsyncSession, user_id: int, accepting: Awaitable[int]) -> JsonObject:
    """
    Runs a lobby acceptance and answers with the started game. user_id is a plain value: players_busy is refused after
    the matchmaker rolled this session back, which expires the current user, and reading it then would be a lazy load
    (MissingGreenlet).
    """
    from src.services.matchmaker import MatchmakingError

    try:
        game_id = await accepting
    except MatchmakingError as err:
        # The frontend duplicates the action over WS and HTTP: the request that lost the race returns the
        # already started game of the player rather than an error.
        if err.code in ("self_in_game", "challenge_gone", "players_busy"):
            payload = await _active_game_payload_or_none(db, user_id)
            if payload:
                return payload
        status_code = {"challenge_gone": 404, "own_challenge": 400}.get(err.code, 409)
        raise err.to_http(status_code) from err

    payload = await _build_active_game_payload(db, int(game_id), user_id)
    if not payload:
        raise ApiError(404, "game_init_failed")

    return payload


@lobby_router.get("/games/live", response_model=None)
async def get_live_games(db: AsyncSession = Depends(get_db),
                         viewer: User | None = Depends(optional_user)) -> list[JsonObject]:
    """
    Returns the list of active games in progress right now (for the Live tab and spectator mode). Open to everyone, but a
    child's game is listed only for the players the child follows (kid_mode.hidden_kids, task 44.4): a guest or a
    stranger does not learn that the child is playing.
    The source is the Redis set active_games and the state of each game; names and ratings - from users, the number of
    spectators - from connection_manager; ``category`` (bullet/blitz/rapid/classical) feeds the lobby filter, and a side's
    ``<color>_provisional`` says its rating in that category is still provisional (task 46.6). New games first.
    """
    from src.services.connection_manager import manager
    from src.services.game_state import is_rated_state, state_manager

    game_ids = await state_manager.redis.smembers("active_games")
    if not game_ids:
        return []

    active_states: list[tuple[int, JsonObject]] = []
    user_ids: set[int] = set()

    for gid_raw in game_ids:
        try:
            gid = int(gid_raw)
        except ValueError:
            continue
        state = await state_manager.get_game_state(gid)
        if not state or state.get("status") != "in_progress":
            continue

        white_id = int(state["white_id"])
        black_id = int(state["black_id"])
        user_ids.add(white_id)
        user_ids.add(black_id)
        active_states.append((gid, state))

    if not active_states:
        return []

    users_res = await db.execute(select(User).where(User.id.in_(user_ids)))
    users_map = {u.id: u for u in users_res.scalars().all()}
    hidden = await kid_mode.hidden_kids(db, viewer.id if viewer else None, user_ids)
    active_states = [(gid, state) for gid, state in active_states
                     if int(state["white_id"]) not in hidden and int(state["black_id"]) not in hidden]

    live_list: list[dict[str, Any]] = []
    for gid, state in active_states:
        white_id = int(state["white_id"])
        black_id = int(state["black_id"])
        white_user = users_map.get(white_id)
        black_user = users_map.get(black_id)
        spectators_set = await manager.get_spectator_ids(gid)
        category = classify_time_control(int(state.get("base_time_ms", 180000)), int(state.get("increment_ms", 0)))

        live_list.append({
            "game_id": gid,
            "white_id": white_id,
            "black_id": black_id,
            "white_username": white_user.username if white_user else "",
            "white_rating": white_user.rating_for(category) if white_user else 1200,
            "black_username": black_user.username if black_user else "",
            "black_rating": black_user.rating_for(category) if black_user else 1200,
            # A side whose rating in the game's category is still provisional: "?" after it (task 46.6).
            "white_provisional": bool(white_user and is_provisional(white_user, category)),
            "black_provisional": bool(black_user and is_provisional(black_user, category)),
            # A bot side is marked (house bots in arenas, task 41.36), so a game of bots is not taken for people's.
            "white_bot": bool(white_user and white_user.is_bot),
            "black_bot": bool(black_user and black_user.is_bot),
            "is_rated": is_rated_state(state),
            "category": category,
            "base_time_ms": int(state.get("base_time_ms", 180000)),
            "increment_ms": int(state.get("increment_ms", 0)),
            "state_version": int(state.get("state_version", 0)),
            "spectators_count": len(spectators_set),
        })

    live_list.sort(key=lambda x: x["game_id"], reverse=True)
    return live_list


@router.get("/{username}/activity", response_model=None)
async def get_user_activity(username: str, db: AsyncSession = Depends(get_db),
                            viewer: User | None = Depends(optional_user)) -> JsonObject:
    """
    The activity calendar of the last year (src/services/activity.py): games by day for everyone; the days the player
    was on the site - only to the player themselves.
    """
    user = await _resolve_user(db, username, viewer)
    if not user:
        raise ApiError(404, "user_not_found", username=username)
    return await activity.calendar(db, user, include_visits=viewer is not None and viewer.id == user.id)


@router.get("/{username}/achievements", response_model=None)
async def get_user_achievements(username: str, db: AsyncSession = Depends(get_db),
                                viewer: User | None = Depends(optional_user)) -> JsonObject:
    """Achievements and the club title (task 17.6): progress for each, newly unlocked ones are recorded."""
    user = await _resolve_user(db, username, viewer)
    if not user:
        raise ApiError(404, "user_not_found", username=username)
    return await achievements.evaluate(db, user)


@router.get("/{username}", response_model=None)
async def get_user_profile(username: str, db: AsyncSession = Depends(get_db),
                           viewer: User | None = Depends(optional_user)) -> JsonObject:
    """The public profile of a player: ratings, avatar, ladder. There is nothing personal (e-mail, settings) in it."""
    user = await _resolve_user(db, username, viewer)
    if not user:
        raise ApiError(404, "user_not_found", username=username)

    return {
        "id": user.id,
        "username": user.username,
        "avatar": user.avatar,
        **await player_marks.of_user(db, user),
        # Kid mode (task 23.1): the client hides "Message" and the feed; the server refuses them anyway.
        "kid_mode": user.kid_mode,
        "bullet_rating": user.bullet_rating,
        "blitz_rating": user.blitz_rating,
        "rapid_rating": user.rapid_rating,
        "classical_rating": user.classical_rating,
        # The categories still provisional (task 46.6): the page marks their rating with "?".
        "provisional": provisional_categories(user),
        "created_at": user.created_at,
        # The club title code (task 17.6, the same rule as /achievements): the profile header shows it as a chip (task
        # 44.2). A pure rule over the ratings, so this read records nothing - /achievements also unlocks achievements.
        "title": achievements.title(user),
        # The club ladder - separate from the rating of games between people (src/services/ladder.py).
        "ladder": {
            "rating": user.ladder_rating,
            "games": user.ladder_games,
            "step": (await ladder_current_rung(db, user))[0],
            "total": len(ladder_rungs()),
        },
        # Arena cups (task 33.5): first, second and third places (src/services/arena_awards.py).
        "arena_trophies": await arena_awards.trophies(db, user.id),
    }


def _archive_conditions(user_id: int) -> list[ColumnElement[bool]]:
    """
    The player's games with a move record: finished, with a PGN. The open API (public.py) lists exactly these; the
    profile's history and statistics add arena no-shows to them (_history_conditions).
    """
    # The player's played games (played_games.finished_games) that have a move record to show.
    return [*finished_games(user_id), Game.pgn.is_not(None), Game.pgn != ""]


# The decisive results an arena gives a first-move no-show (arena.on_game_aborted): the side that moved wins.
_NO_SHOW_RESULTS = (GameResult.WHITE_WINS, GameResult.BLACK_WINS)


def _arena_result() -> Any:
    """arena_games.result of the game in the query: what the arena counted for it (one row per game, unique game_id)."""
    return select(ArenaGame.result).where(ArenaGame.game_id == Game.id).scalar_subquery()


def _is_no_show() -> ColumnElement[bool]:
    """
    An arena no-show (task 42.17, owner's decision of 12.12): the game was aborted because a side did not make its
    first move, and the arena counted it as a win for the other side. games keeps ABORTED and "*"; the arena row says
    who won. An ordinary abort (no arena, or an arena abort with no known side) is not one.
    """
    return and_(Game.status == GameStatus.ABORTED, _arena_result().in_(_NO_SHOW_RESULTS))


def _effective_result() -> Any:
    """The result the player sees: the arena's for a no-show, the game's own otherwise."""
    return case((Game.status == GameStatus.ABORTED, _arena_result()), else_=Game.result)


def _history_conditions(user_id: int) -> list[ColumnElement[bool]]:
    """
    The player's games in the profile's history and statistics: the archive (with a move record) and arena no-shows,
    shown as a win or a loss by no-show, as the arena counted them (task 42.17).
    """
    side, *archive = _archive_conditions(user_id)
    return [side, Game.is_simulation.is_(False), or_(and_(*archive), _is_no_show())]


@router.get("/{username}/stats", response_model=None)
async def get_user_stats(username: str, db: AsyncSession = Depends(get_db),
                         viewer: User | None = Depends(optional_user)) -> JsonObject:
    """
    Totals over all of the player's games (the same ones as in the history): total, wins, draws, losses.
    Computed with one DB query - the profile page used to count them over the last 30 games. An arena no-show counts
    as the arena counted it (_effective_result, task 42.17).
    """
    user = await _resolve_user(db, username, viewer)
    if not user:
        raise ApiError(404, "user_not_found", username=username)

    is_white = Game.white_player_id == user.id
    result = _effective_result()
    won = or_(and_(is_white, result == GameResult.WHITE_WINS), and_(~is_white, result == GameResult.BLACK_WINS))
    lost = or_(and_(is_white, result == GameResult.BLACK_WINS), and_(~is_white, result == GameResult.WHITE_WINS))
    row = (await db.execute(
        select(
            func.count(Game.id),
            func.coalesce(func.sum(case((won, 1), else_=0)), 0),
            func.coalesce(func.sum(case((result == GameResult.DRAW, 1), else_=0)), 0),
            func.coalesce(func.sum(case((lost, 1), else_=0)), 0),
        ).where(*_history_conditions(user.id))
    )).one()

    return {
        "total": int(row[0]),
        "wins": int(row[1]),
        "draws": int(row[2]),
        "losses": int(row[3]),
        # Rated games per category - the page uses them to choose which chart to show first.
        "rated_games": {category: user.games_played_for(category) for category in _LEADERBOARD_RATING_COLUMN},
    }


@router.get("/{username}/rating-history", response_model=None)
async def get_rating_history(
        username: str,
        category: RatingCategory = Query("blitz", description="Time-control category"),
        limit: int = Query(200, ge=1, le=1000, description="How many latest games to return"),
        db: AsyncSession = Depends(get_db),
        viewer: User | None = Depends(optional_user),
) -> JsonObject:
    """
    The player's rating after each rated game of the category - in chronological order.
    Taken from the values saved when the game finished (rating before the game + change),
    rather than approximately reconstructed on the client. A game counts when the player's own side is stored - a
    tournament game against a bot stores only the player's side (task 46.7, R-4); the refunds after a cheater (the
    "compensation" rows of the rating ledger, src/services/rating_ledger.py) are points too, and so are the forfeits in
    tournaments with bots (kind "forfeit": no game row, game_id null, tournament_id names the tournament; cold audit
    16.12.2026, item 5), so the line ends at the current rating. Each point says its kind: "game", "compensation" or
    "forfeit".
    """
    user = await _resolve_user(db, username, viewer)
    if not user:
        raise ApiError(404, "user_not_found", username=username)

    estimated_ms = Game.base_time_ms + ESTIMATED_MOVES * Game.increment_ms
    lower, upper = category_duration_bounds_ms(category)
    conditions = [
        # The player's own side must be stored, not both: a tournament bot game has no bot side (task 46.7).
        or_(and_(Game.white_player_id == user.id, Game.white_initial_rating.is_not(None),
                 Game.white_rating_delta.is_not(None)),
            and_(Game.black_player_id == user.id, Game.black_initial_rating.is_not(None),
                 Game.black_rating_delta.is_not(None))),
        Game.status == GameStatus.COMPLETED,
        Game.is_rated == True,  # noqa: E712
        Game.finished_at.is_not(None),
    ]
    if lower is not None:
        conditions.append(estimated_ms >= lower)
    if upper is not None:
        conditions.append(estimated_ms < upper)

    rows = (await db.execute(
        select(
            Game.id, Game.finished_at, Game.white_player_id, Game.result,
            Game.white_initial_rating, Game.white_rating_delta,
            Game.black_initial_rating, Game.black_rating_delta,
        )
        .where(*conditions)
        .order_by(desc(Game.finished_at), desc(Game.id))
        .limit(limit)
    )).all()

    points: list[JsonObject] = []
    for game_id, finished_at, white_id, result, w_initial, w_delta, b_initial, b_delta in reversed(rows):
        played_white = white_id == user.id
        # The conditions above keep only games with a finish and the player's own side stored.
        initial, delta = cast(tuple[int, int], (w_initial, w_delta) if played_white else (b_initial, b_delta))
        finished_at = cast(datetime, finished_at)
        points.append({
            "game_id": game_id,
            "finished_at": finished_at.isoformat(),
            "rating": initial + delta,
            "delta": delta,
            "color": "white" if played_white else "black",
            "result": result,
            "kind": "game",
        })
    # The refunds and the forfeits of the ledger within the span of the games shown (all of them when no game is shown).
    entries = (select(RatingHistory, TournamentGame.tournament_id)
               .outerjoin(TournamentGame, TournamentGame.id == RatingHistory.tournament_game_id)
               .where(RatingHistory.user_id == user.id, RatingHistory.kind.in_(("compensation", "forfeit")),
                      RatingHistory.category == category))
    if rows:
        entries = entries.where(RatingHistory.created_at >= rows[-1][1])
    # The newest entries (review of 17.12: oldest-first with the limit dropped the latest ones, and the line no longer
    # ended at the current rating); then the newest `limit` points of both kinds together.
    for entry, tournament_id in (await db.execute(
            entries.order_by(desc(RatingHistory.created_at), desc(RatingHistory.id)).limit(limit))).all():
        points.append({"game_id": entry.game_id, "finished_at": entry.created_at.isoformat(),
                       "rating": entry.rating_after, "delta": entry.delta, "color": None, "result": None,
                       "kind": entry.kind, **({"tournament_id": tournament_id} if entry.kind == "forfeit" else {})})
    points.sort(key=lambda point: as_utc(datetime.fromisoformat(point["finished_at"])))
    points = points[-limit:]

    return {"category": category, "current_rating": user.rating_for(category), "points": points}


@router.get("/{username}/games", response_model=None)
async def get_user_games(
        username: str,
        limit: int = Query(25, ge=1, le=2000),
        offset: int = Query(0, ge=0, le=MAX_NUMERIC_ID),
        sort: str = Query("desc"),
        db: AsyncSession = Depends(get_db),
        viewer: User | None = Depends(optional_user),
) -> JsonObject:
    """
    The player's game history, paginated: finished games with a move record - with humans, with bots and archived, with
    the opponents' names and the rating change - and arena no-shows (no_show true, the result the arena counted; task
    42.17). A child opponent the viewer may not see (task 44.5) comes as username/rating null with <side>_hidden true,
    unless the viewer played that game.
    """
    user = await _resolve_user(db, username, viewer)
    if not user:
        raise ApiError(404, "user_not_found", username=username)

    WhiteUser = aliased(User)
    BlackUser = aliased(User)

    conditions = _history_conditions(user.id)

    count_query = select(func.count(Game.id)).where(*conditions)
    total_count = (await db.execute(count_query)).scalar() or 0

    null_date_flag = case(
        (or_(Game.pgn_date.is_(None), Game.pgn_date == "", Game.pgn_date.like("?%")), 1),
        else_=0,
    )

    if sort == "asc":
        order_clauses = [
            asc(null_date_flag),
            asc(Game.pgn_date),
            asc(Game.finished_at),
            asc(Game.id),
        ]
    else:
        order_clauses = [
            asc(null_date_flag),
            desc(Game.pgn_date),
            desc(Game.finished_at),
            desc(Game.id),
        ]

    games_query = (
        select(
            Game.id,
            Game.status,
            Game.is_rated,
            _effective_result(),
            Game.pgn_date,
            Game.site,
            Game.eco,
            Game.finished_at,
            Game.pgn,
            Game.base_time_ms,
            Game.increment_ms,
            Game.personality_name,
            Game.assisted,
            Game.blindfold_level,
            Game.blindfold_peeks,
            WhiteUser.username,
            WhiteUser.bullet_rating,
            WhiteUser.blitz_rating,
            WhiteUser.rapid_rating,
            WhiteUser.classical_rating,
            BlackUser.username,
            BlackUser.bullet_rating,
            BlackUser.blitz_rating,
            BlackUser.rapid_rating,
            BlackUser.classical_rating,
            WhiteUser.id,
            BlackUser.id,
        )
        .join(WhiteUser, Game.white_player_id == WhiteUser.id)
        .join(BlackUser, Game.black_player_id == BlackUser.id)
        .where(*conditions)
        .order_by(*order_clauses)
        .limit(limit)
        .offset(offset)
    )

    rows = (await db.execute(games_query)).all()
    viewer_id = viewer.id if viewer else None
    players = {uid for *_, white_id, black_id in rows for uid in (white_id, black_id)}
    hidden = await kid_mode.hidden_kids(db, viewer_id, players)

    items = []
    for (
            game_id,
            status_val,
            is_rated,
            result_val,
            pgn_date,
            site,
            eco,
            finished_at,
            pgn_text,
            base_time_ms,
            increment_ms,
            personality_name,
            assisted,
            blindfold_level,
            blindfold_peeks,
            w_name,
            w_bullet,
            w_blitz,
            w_rapid,
            w_classical,
            b_name,
            b_bullet,
            b_blitz,
            b_rapid,
            b_classical,
            w_id,
            b_id,
    ) in rows:
        # The opponent's current rating in the category of exactly this game (bullet/blitz/rapid/classical),
        # not a general one - there are no separate "general" ratings in the system any more.
        category = classify_time_control(base_time_ms, increment_ms)
        w_rating = {"bullet": w_bullet, "blitz": w_blitz, "rapid": w_rapid, "classical": w_classical}[category]
        b_rating = {"bullet": b_bullet, "blitz": b_blitz, "rapid": b_rapid, "classical": b_classical}[category]
        if (not pgn_date or not site or not eco or not result_val or result_val == "*") and pgn_text:
            fallback_meta = extract_pgn_metadata(pgn_text, fallback_result=result_val or "*")
            result_val = result_val if (result_val and result_val != "*") else fallback_meta["result"]
            pgn_date = pgn_date or fallback_meta["pgn_date"]
            site = site or fallback_meta["site"]
            eco = eco or fallback_meta["eco"]

        # An arena no-show (task 42.17): aborted in games, a win for the side that moved in the arena's count.
        no_show = status_val == GameStatus.ABORTED
        # A workshop opponent is stored as a shared bot - in the archive we show the personality name.
        if personality_name:
            w_name = personality_name if w_name == CUSTOM_BOT_USERNAME else w_name
            b_name = personality_name if b_name == CUSTOM_BOT_USERNAME else b_name

        # A child the viewer may not see is hidden unless the viewer played this game (task 44.5).
        played = viewer_id in (w_id, b_id)
        w_hidden = w_id in hidden and not played
        b_hidden = b_id in hidden and not played
        items.append({
            "game_id": game_id,
            "white_username": None if w_hidden else w_name,
            "white_rating": None if w_hidden else w_rating,
            "white_hidden": w_hidden,
            "black_username": None if b_hidden else b_name,
            "black_rating": None if b_hidden else b_rating,
            "black_hidden": b_hidden,
            "status": status_val.value if hasattr(status_val, "value") else str(status_val),
            "is_rated": is_rated,
            "assisted": bool(assisted),
            # Blindfold play (task 19.5): the tier and the number of peeks.
            "blindfold": blindfold_level,
            "peeks": blindfold_peeks,
            "result": result_val or "*",
            "no_show": no_show,
            "pgn_date": pgn_date,
            "site": site,
            "eco": eco,
            "finished_at": finished_at.isoformat() if finished_at else None,
        })

    return {
        "total": total_count,
        "items": items,
    }


class BlindfoldIn(BaseModel):
    level: int = Field(..., ge=1, le=4)
    peeks: int = Field(0, ge=0, le=10_000)


@router.post("/games/{game_id}/blindfold", response_model=None)
async def mark_blindfold(game_id: RowId, payload: BlindfoldIn, db: AsyncSession = Depends(get_db),
                         current_user: User = Depends(get_current_user)) -> JsonObject:
    """The "blindfold" mark for a casual game with a human (task 19.5): a participant, the game is finished and unrated."""
    game = await db.get(Game, game_id)
    if not game or current_user.id not in (game.white_player_id, game.black_player_id):
        raise ApiError(404, "game_not_found", game_id=game_id)
    if game.is_rated or game.status != GameStatus.COMPLETED:
        raise ApiError(400, "blindfold_not_allowed")
    game.blindfold_level = max(game.blindfold_level or 0, payload.level)
    game.blindfold_peeks = (game.blindfold_peeks or 0) + payload.peeks
    await db.commit()
    return {"blindfold": game.blindfold_level, "peeks": game.blindfold_peeks}


async def _live_game_hidden(db: AsyncSession, viewer: User | None, game: Game) -> bool:
    """
    A child's game in progress is not shown to a viewer the child has not let see it (kid_mode.live_game_hidden, task
    44.4): the link, the summary and the PGN answer as for an unknown game.
    """
    return await kid_mode.live_game_hidden(db, viewer.id if viewer else None, game)


@router.get("/games/ref/{ref}", response_model=None)
async def resolve_game_ref(ref: str = Path(..., max_length=20, pattern=r"^[a-z0-9]+$"),
                           db: AsyncSession = Depends(get_db),
                           viewer: User | None = Depends(optional_user)) -> JsonObject:
    """
    A game link's id (task 35.14b): an old numeric one or a new random public one -> {"id", "public_id"}. The game page
    loads by the numeric id and shows the public one in the address bar. Unknown - 404 game_not_found.
    """
    if ref.isascii() and ref.isdigit():
        # games.id is a 32-bit integer: a longer number is no game, not a database error (cold audit, task 39.18).
        game = await db.get(Game, int(ref)) if int(ref) <= MAX_NUMERIC_ID else None
    elif PUBLIC_ID_RE.match(ref):
        game = await db.scalar(select(Game).where(Game.public_id == ref))
    else:
        game = None
    if game is None or await _live_game_hidden(db, viewer, game):
        raise ApiError(404, "game_not_found", game_id=ref)
    return {"id": game.id, "public_id": game.public_id}


@router.get("/games/{game_id}/summary", response_model=None)
async def get_game_summary(game_id: RowId, db: AsyncSession = Depends(get_db),
                           viewer: User | None = Depends(optional_user)) -> JsonObject:
    """
    The status and result of a game. Needed by a client that missed game_over (a WebSocket drop at the moment
    of finishing): by this response it finishes the game on its side instead of staying in an "eternal" game. A child's
    game in progress is unknown to a stranger (_live_game_hidden).
    """
    game = await db.get(Game, game_id)
    if not game or await _live_game_hidden(db, viewer, game):
        raise ApiError(404, "game_not_found", game_id=game_id)
    return {
        "game_id": game.id,
        "status": game.status.value,
        "result": game.result,
        "termination": game.termination,
        "white_delta": game.white_rating_delta,
        "black_delta": game.black_rating_delta,
    }


@router.get("/games/{game_id}/pgn", response_model=None)
async def download_pgn(game_id: RowId, db: AsyncSession = Depends(get_db),
                       viewer: User | None = Depends(optional_user)) -> PlainTextResponse:
    """
    The game record as a PGN file (games.pgn as is). Open to everyone; for a game in progress what is already written to
    the database is returned - except a child's game in progress to a stranger (_live_game_hidden, task 44.4); in a
    finished game such a child's name and rating are "?" (kid_mode.hide_in_pgn, task 44.5).
    """
    game = await db.get(Game, game_id)
    if not game or not game.pgn or await _live_game_hidden(db, viewer, game):
        raise ApiError(404, "pgn_not_found", game_id=game_id)
    pgn_text = game.pgn
    viewer_id = viewer.id if viewer else None
    if viewer_id not in (game.white_player_id, game.black_player_id):
        # A finished game against a child the viewer may not see: the child's name and rating become "?" (task 44.5).
        hidden = await kid_mode.hidden_kids(db, viewer_id, (game.white_player_id, game.black_player_id))
        names = (await db.scalars(select(User.username).where(User.id.in_(hidden)))).all() if hidden else []
        pgn_text = kid_mode.hide_in_pgn(pgn_text, {side for side, uid in (("white", game.white_player_id),
                                                                          ("black", game.black_player_id))
                                                   if uid in hidden}, names)

    headers = {"Content-Disposition": f"attachment; filename=regence_game_{game_id}.pgn"}
    return PlainTextResponse(content=pgn_text, media_type="application/x-chess-pgn", headers=headers)


@lobby_router.get("/matchmaking/queue", response_model=None)
async def get_matchmaking_queue(db: AsyncSession = Depends(get_db),
                                viewer: User | None = Depends(optional_user)) -> list[JsonObject]:
    """
    Open lobby challenges (from Redis, src/services/matchmaker.get_queue_players). Open to everyone; a child's challenge
    stays open to accept (the openness rule) but without the child's name or rating for a viewer the child does not
    follow (task 44.5). A signed-in viewer also sees what each rated challenge of another player would give them for a
    win, a draw and a loss (task 53.13, matchmaker.add_lobby_stakes).
    """
    from src.services.matchmaker import add_lobby_stakes, matchmaker
    # A hidden child's row loses its user id with the rest of the masked fields (task 39.214a): the challenge is
    # accepted by its ticket, which is new with every challenge, so no number follows the child from one to the next.
    rows = await kid_mode.mask_hidden_players(db, viewer.id if viewer else None, await matchmaker.get_queue_players())
    # After the masking: a hidden child's row has no rating left, so no stakes give it away.
    return add_lobby_stakes(rows, viewer) if viewer else rows
