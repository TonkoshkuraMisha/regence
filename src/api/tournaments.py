# --- FILE: src/api/tournaments.py ---
"""
Tournaments with historical masters (task 15.1): creation, the list of one's own and the tournament state. Game results
are not sent here - they are brought by saving the player's game (15.3) and by simulating bot games (15.2).
"""

import json
from typing import Any, Literal

from fastapi import APIRouter, Depends, Query, Request, status
from pydantic import BaseModel, Field
from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from src.api.deps import get_current_user
from src.api.fair_play import optional_user_id
from src.api.rate_limit import rate_limit, section_limit
from src.api.route_params import BodyInt, RowId
from src.core.errors import ApiError, DomainError
from src.core.types import JsonObject
from src.db.session import get_db
from src.models.tournament import Tournament, TournamentGame, TournamentPlayer
from src.models.user import User
from src.services import kid_mode, legends_season, time_machine
from src.services import legends_week as legends_week_service
from src.services import tournament_career as career
from src.services import tournament_rules as rules
from src.services import tournaments as service
from src.services.bots import selfplay as bot_selfplay
from src.services.bots.archetypes import ARCHETYPES_BY_KEY
from src.services.league import SEASON_PATTERN
from src.services.rating import classify_time_control
from src.services.task_dispatch import schedule_tournament_simulations_in_background

router = APIRouter(dependencies=[Depends(section_limit("tournaments"))])

# Errors that mean a conflict with the state rather than an invalid request.
_CONFLICTS = {"tournament_active_exists", "tournament_game_closed"}


class ParticipantIn(BaseModel):
    kind: Literal["bot", "archetype", "personality"]
    id: str | BodyInt = Field(..., description="Bot id, archetype id or the player's personality id")


class TournamentCreate(BaseModel):
    format: Literal["round_robin", "knockout", "swiss"]
    size: int = Field(..., ge=4, le=8)
    participants: list[ParticipantIn] = Field(default_factory=list, max_length=7)
    # Random opponents from a strength range (task 15.4) instead of the chosen ones: participants is then not needed.
    random: Literal["my_level", "stronger", "weaker"] | None = None
    base_time_ms: int = Field(300_000, ge=60_000, le=3_600_000)
    increment_ms: int = Field(0, ge=0, le=60_000)


class PlayerOut(BaseModel):
    """
    A tournament participant for the client: the seed number, who it is (a player, a bot, a personality), rating, place and the
    character settings
    of a workshop opponent.
    """
    seat: int
    kind: str
    user_id: int | None
    bot_key: str | None
    personality_name: str | None
    rating: int
    place: int | None
    eliminated_round: int | None
    # The character of a workshop opponent (an archetype or a personality) - the client plays with it via /bots/custom-move.
    config: dict[str, Any] | None = None  # not the JsonObject alias: it would become a named OpenAPI schema


class GameOut(BaseModel):
    """A tournament game for the client: round, board, stage, participants by seed numbers, time control and result."""
    id: int
    round: int
    board: int
    stage: str
    white_seat: int
    black_seat: int
    base_time_ms: int
    increment_ms: int
    result: str | None
    game_id: int | None


class StandingOut(BaseModel):
    seat: int
    points: float
    head_to_head: float
    sonneborn_berger: float
    place: int
    buchholz: float = 0.0


class TournamentOut(BaseModel):
    """The whole tournament: parameters, participants, games, the table and the player's place."""
    id: int
    format: str
    size: int
    status: str
    base_time_ms: int
    increment_ms: int
    current_round: int
    created_at: str
    finished_at: str | None
    my_seat: int | None
    # The player withdrew from the tournament (task A.3): bots finish playing, the player no longer plays.
    withdrawn: bool = False
    career_stage: str | None = None
    # "Time Machine": the key of the famous tournament and the number of rounds.
    event_key: str | None = None
    players: list[PlayerOut]
    games: list[GameOut]
    standings: list[StandingOut]
    # How equal points are decided, in order (tournament_rules.TIEBREAKS); empty for a knockout (task 46.6).
    tiebreaks: list[str] = []


class TournamentSummary(BaseModel):
    """
    A row of the player's tournament list: format, status, place, career stage or historical event and whether their game
    of the current round is ready.
    """
    id: int
    format: str
    size: int
    status: str
    created_at: str
    my_place: int | None
    career_stage: str | None = None
    event_key: str | None = None
    # Tournament navigation: the current round and whether the player's game in it is ready ("Continue tournament" on the main
    # page).
    current_round: int = 1
    my_game_ready: bool = False


def _player(p: TournamentPlayer) -> PlayerOut:
    config = None
    if p.kind == "personality" and p.config_json:
        config = json.loads(p.config_json)
    elif p.kind == "archetype" and p.bot_key in ARCHETYPES_BY_KEY:
        config = bot_selfplay.tuned_config(ARCHETYPES_BY_KEY[p.bot_key]).model_dump()
    return PlayerOut(
        seat=p.seat, kind=p.kind, user_id=p.user_id, bot_key=p.bot_key, personality_name=p.personality_name,
        rating=p.rating, place=p.place, eliminated_round=p.eliminated_round, config=config,
    )


def _game(g: TournamentGame) -> GameOut:
    return GameOut(
        id=g.id, round=g.round, board=g.board, stage=g.stage, white_seat=g.white_seat, black_seat=g.black_seat,
        base_time_ms=g.base_time_ms, increment_ms=g.increment_ms, result=g.result, game_id=g.game_id,
    )


async def view(db: AsyncSession, tournament: Tournament, user: User) -> TournamentOut:
    """
    Builds a tournament for the client: participants, games and the table (for round-robin and Swiss - by the rules
    tournament_rules).
    """
    await bot_selfplay.refresh(db)
    players = await service.players_of(db, tournament.id)
    games = await service.games_of(db, tournament.id)
    standings: list[StandingOut] = []
    if tournament.format in ("round_robin", "swiss"):
        played = [rules.GameRecord(g.white_seat, g.black_seat, g.result) for g in games if g.result]  # type: ignore[arg-type]
        table = rules.round_robin_standings if tournament.format == "round_robin" else rules.swiss_standings
        standings = [StandingOut(**s.__dict__) for s in table([p.seat for p in players], played)]
    return TournamentOut(
        id=tournament.id, format=tournament.format, size=tournament.size, status=tournament.status,
        base_time_ms=tournament.base_time_ms, increment_ms=tournament.increment_ms,
        current_round=tournament.current_round, created_at=tournament.created_at.isoformat(),
        finished_at=tournament.finished_at.isoformat() if tournament.finished_at else None,
        my_seat=next((p.seat for p in players if p.user_id == user.id), None),
        withdrawn=tournament.withdrawn_at is not None, career_stage=tournament.career_stage,
        event_key=tournament.event_key,
        players=[_player(p) for p in players], games=[_game(g) for g in games], standings=standings,
        tiebreaks=list(rules.TIEBREAKS.get(tournament.format, ())),
    )


async def owned(db: AsyncSession, tournament_id: int, user: User) -> Tournament:
    tournament = await db.get(Tournament, tournament_id)
    if tournament is None or tournament.owner_id != user.id:
        raise ApiError(status.HTTP_404_NOT_FOUND, "tournament_not_found")
    return tournament


async def owned_game(db: AsyncSession, tournament_id: int, game_id: int, user: User) -> Tournament:
    """
    The player's own tournament and one of its games, checked before anything acts on the game (task 39.160): a game id
    of another tournament - even another of the player's own - is refused as an unknown tournament is (404
    tournament_not_found). The start used to check only after starting, so such a request started the game and opened
    its fair-play session, then answered 404; the cancel did not check at all. Whether the player sits at this game (a
    game of their tournament between two bots is not theirs to play) the services check, in player_game.
    """
    tournament = await owned(db, tournament_id, user)
    if await db.scalar(select(TournamentGame.tournament_id).where(TournamentGame.id == game_id)) != tournament_id:
        raise ApiError(status.HTTP_404_NOT_FOUND, "tournament_not_found")
    return tournament


@router.post("", response_model=TournamentOut, status_code=status.HTTP_201_CREATED,
             dependencies=[Depends(rate_limit("tournament_create", "RATE_LIMIT_TOURNAMENT_CREATE", code="rate_limited",
                                              window_setting="RATE_LIMIT_TOURNAMENT_CREATE_WINDOW_S"))])
async def create_tournament(
        payload: TournamentCreate, db: AsyncSession = Depends(get_db), user: User = Depends(get_current_user),
) -> TournamentOut:
    """
    Creates the player's tournament: the opponents are given as a list or chosen randomly near their rating; the bot games of
    the first
    round are queued for simulation at once.
    """
    try:
        if payload.random is not None:
            category = classify_time_control(payload.base_time_ms, payload.increment_ms)
            participants = career.random_opponents(user.rating_for(category), payload.random, payload.size - 1)
        else:
            participants = [service.ParticipantSpec(p.kind, p.id) for p in payload.participants]
        tournament = await service.create_tournament(
            db, user, payload.format, payload.size, participants, payload.base_time_ms, payload.increment_ms,
        )
    except DomainError as exc:
        raise exc.to_http(status.HTTP_409_CONFLICT if exc.code in _CONFLICTS else status.HTTP_400_BAD_REQUEST) from None
    await _schedule_bot_games(db, tournament)
    return await view(db, tournament, user)


@router.get("", response_model=list[TournamentSummary])
async def list_tournaments(db: AsyncSession = Depends(get_db),
                           user: User = Depends(get_current_user)) -> list[TournamentSummary]:
    """The player's tournaments, new first, with a mark of where their game of the current round waits for a move."""
    rows = (await db.execute(
        select(Tournament, TournamentPlayer.place)
        .join(TournamentPlayer, (TournamentPlayer.tournament_id == Tournament.id) & (TournamentPlayer.user_id == user.id))
        .where(Tournament.owner_id == user.id)
        .order_by(Tournament.id.desc())
    )).all()
    # Tournaments where the player's game of the current round has not been played yet (the same logic as myPendingGame on the
    # client).
    me = TournamentPlayer
    ready = set((await db.execute(
        select(TournamentGame.tournament_id)
        .join(Tournament, Tournament.id == TournamentGame.tournament_id)
        .join(me, (me.tournament_id == Tournament.id) & (me.user_id == user.id))
        .where(Tournament.owner_id == user.id, Tournament.status == "active", Tournament.withdrawn_at.is_(None),
               TournamentGame.result.is_(None), TournamentGame.round == Tournament.current_round,
               or_(TournamentGame.white_seat == me.seat, TournamentGame.black_seat == me.seat))
    )).scalars().all())
    return [
        TournamentSummary(id=t.id, format=t.format, size=t.size, status=t.status,
                          created_at=t.created_at.isoformat(), my_place=place, career_stage=t.career_stage,
                          event_key=t.event_key, current_round=t.current_round, my_game_ready=t.id in ready)
        for t, place in rows
    ]


@router.get("/formats")
async def tournament_formats() -> dict[str, list[int]]:
    """
    Allowed tournament sizes of the player by format (service.SIZES, including the player). The client builds the size choice
    from them
    so as not to keep its own list. Open without login: these are rules, not the player's data.
    """
    return {fmt: list(sizes) for fmt, sizes in service.SIZES.items()}


@router.get("/career", response_model=None)
async def career_overview(db: AsyncSession = Depends(get_db), user: User = Depends(get_current_user)) -> JsonObject:
    """Career (task 15.4): the ladder stages - whether open, the best place; hidden invitations without details."""
    return {"stages": await career.overview(db, user)}


@router.post("/career/{stage_key}", response_model=TournamentOut, status_code=status.HTTP_201_CREATED)
async def start_career_stage(stage_key: str, db: AsyncSession = Depends(get_db),
                             user: User = Depends(get_current_user)) -> TournamentOut:
    """Starts a career stage tournament; a closed stage - 403, an unknown one - 404."""
    try:
        tournament = await career.start_stage(db, user, stage_key)
    except DomainError as exc:
        code = {"career_stage_unknown": status.HTTP_404_NOT_FOUND, "career_stage_locked": status.HTTP_403_FORBIDDEN}
        raise exc.to_http(code.get(exc.code, status.HTTP_409_CONFLICT if exc.code in _CONFLICTS
                                   else status.HTTP_400_BAD_REQUEST)) from None
    await _schedule_bot_games(db, tournament)
    return await view(db, tournament, user)


class TimeMachineStart(BaseModel):
    base_time_ms: int = Field(600_000, ge=60_000, le=3_600_000)
    increment_ms: int = Field(0, ge=0, le=60_000)


@router.get("/time-machine", response_model=None)
async def time_machine_overview(request: Request, db: AsyncSession = Depends(get_db)) -> JsonObject:
    """
    "Time Machine" (task 28.2): famous tournaments by year - the line-up, the real result. The feed is open to a guest too;
    for a logged-in player their history is added (a tournament in progress, the best place). Only a player can enter a
    tournament.
    """
    return {"events": await time_machine.overview(db, await optional_user_id(request, db))}


@router.get("/legends-week", response_model=None)
async def legends_week(request: Request, db: AsyncSession = Depends(get_db)) -> JsonObject:
    """
    Weekly tournament against the legends (task 26.1): this week's Time Machine event and the table of the best runs. Open to a
    guest too (a logged-in player also gets their own row); entering is the ordinary time-machine start of the announced event.
    """
    viewer_id = await optional_user_id(request, db)
    return await kid_mode.mask_hidden_players(db, viewer_id, await legends_week_service.standings(db, viewer_id))


@router.get("/legends-week/season", response_model=None)
async def legends_season_table(request: Request, season: str | None = Query(None, pattern=SEASON_PATTERN),
                               db: AsyncSession = Depends(get_db)) -> JsonObject:
    """
    Season table of the legends weeks (task 26.1): a calendar month (current by default, or season=YYYY-MM), points for the
    weekly places (src/services/legends_season.py). Open to a guest too; a logged-in player also gets their own row.
    """
    viewer_id = await optional_user_id(request, db)
    return await kid_mode.mask_hidden_players(db, viewer_id, await legends_season.standings(db, viewer_id, season))


@router.post("/time-machine/{event_key}", response_model=TournamentOut, status_code=status.HTTP_201_CREATED)
async def start_time_machine(event_key: str, payload: TimeMachineStart, db: AsyncSession = Depends(get_db),
                             user: User = Depends(get_current_user)) -> TournamentOut:
    """The player enters a tournament with the full historical line-up; games of masters between themselves are played by the
    server."""
    try:
        tournament = await time_machine.start(db, user, event_key, payload.base_time_ms, payload.increment_ms)
    except DomainError as exc:
        code = {"time_machine_event_unknown": status.HTTP_404_NOT_FOUND}
        raise exc.to_http(code.get(exc.code, status.HTTP_409_CONFLICT if exc.code in _CONFLICTS
                                   else status.HTTP_400_BAD_REQUEST)) from None
    await _schedule_bot_games(db, tournament)
    return await view(db, tournament, user)


@router.get("/{tournament_id}", response_model=TournamentOut)
async def get_tournament(tournament_id: RowId, db: AsyncSession = Depends(get_db),
                         user: User = Depends(get_current_user)) -> TournamentOut:
    tournament = await owned(db, tournament_id, user)
    # Bot games that nobody is counting (the broker was unavailable, the worker crashed) are queued again.
    await _schedule_bot_games(db, tournament)
    return await view(db, tournament, user)


async def _schedule_bot_games(db: AsyncSession, tournament: Tournament) -> None:
    # Only not started ones and those not queued for a long time (or never) - see service.mark_for_queue (task A.1).
    schedule_tournament_simulations_in_background(await service.mark_for_queue(db, tournament))


class StartGameOut(BaseModel):
    # The game had been started before: without forfeit nothing changed - the client resumes it from its snapshot or asks
    # the player to confirm the loss (task 41.41).
    already_started: bool
    forfeited: bool
    game: GameOut


@router.post("/{tournament_id}/games/{game_id}/start", response_model=StartGameOut)
async def start_my_game(
        tournament_id: RowId, game_id: RowId, if_started: Literal["report", "forfeit"] = "forfeit",
        db: AsyncSession = Depends(get_db), user: User = Depends(get_current_user),
) -> StartGameOut:
    """
    Start one's own tournament game (task A.2). A repeated start of an already started game is a loss (if_started=forfeit -
    the player confirmed it): a game being lost cannot be abandoned and replayed. With if_started=report it answers
    already_started and changes nothing, so the client resumes the game or asks the player first (task 41.41). The default
    is forfeit: a client from before 41.41 knows nothing of already_started and would start a fresh game the server accepts
    - it keeps the old rule instead. A game that is not one of this tournament's is 404 tournament_not_found before
    anything starts (task 39.160).
    """
    await owned_game(db, tournament_id, game_id, user)
    try:
        started = await service.start_player_game(db, user, game_id, forfeit=if_started == "forfeit")
    except DomainError as exc:
        not_found = exc.code == "tournament_not_found"
        raise exc.to_http(status.HTTP_404_NOT_FOUND if not_found else status.HTTP_409_CONFLICT) from None
    if started.forfeited:
        await _schedule_bot_games(db, started.played.tournament)
    await db.refresh(started.played.game)
    return StartGameOut(already_started=started.already_started, forfeited=started.forfeited,
                        game=_game(started.played.game))


@router.post("/{tournament_id}/games/{game_id}/abort", response_model=None)
async def abort_my_game(tournament_id: RowId, game_id: RowId, db: AsyncSession = Depends(get_db),
                        user: User = Depends(get_current_user)) -> JsonObject:
    """
    Cancel one's own tournament game before one's first move (task 44.7): it becomes unstarted again - no result, no
    rating. 409 abort_too_late once the player has moved; when there is nothing to cancel (task 39.156)
    tournament_game_not_started (never started), tournament_game_abort_unavailable (started, its session gone) or
    tournament_game_closed - a 200 always means the game was cancelled. A game that is not one of this tournament's is
    404 tournament_not_found before anything is cancelled (task 39.160).
    """
    await owned_game(db, tournament_id, game_id, user)
    try:
        await service.abort_unstarted_game(db, user, game_id)
    except DomainError as exc:
        raise exc.to_http(status.HTTP_409_CONFLICT) from None
    return {"aborted": True}                      # always True now; kept for clients that read it (task 39.156)


@router.post("/{tournament_id}/withdraw", response_model=TournamentOut)
async def withdraw_from_tournament(
        tournament_id: RowId, db: AsyncSession = Depends(get_db), user: User = Depends(get_current_user),
) -> TournamentOut:
    """Withdraw from the tournament (task A.3): the player's unplayed games are losses, bots finish their games."""
    tournament = await owned(db, tournament_id, user)
    try:
        await service.withdraw(db, user, tournament)
    except DomainError as exc:
        raise exc.to_http(status.HTTP_409_CONFLICT) from None
    await db.refresh(tournament)
    await _schedule_bot_games(db, tournament)
    return await view(db, tournament, user)

