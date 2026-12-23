# --- FILE: src/api/ladder.py ---
"""Club ladder: the player's progress and the start of a game with the next opponent (src/services/ladder.py)."""

import random
from typing import Literal

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from src.api.deps import get_current_user
from src.api.fair_play import optional_user_id
from src.api.rate_limit import section_limit
from src.core.errors import DomainError
from src.db.session import end_reads, get_db
from src.models.user import User
from src.services import ladder
from src.services.bots.personality import BotPersonalityConfig

router = APIRouter(dependencies=[Depends(section_limit("ladder"))])


class RungOut(BaseModel):
    key: str
    kind: str
    id: str
    rating: int
    measured: bool
    # skipped - weaker than the current rung but not beaten (an opponent was added below an already beaten one).
    status: ladder.RungStatus


class LadderState(BaseModel):
    rating: int
    games: int
    step: int
    total: int
    rungs: list[RungOut]
    active_opponent: str | None


class LadderStartRequest(BaseModel):
    color: Literal["white", "black", "random"] = "random"
    # The hall's time control (task 39.141): kept in the session - the save must carry the same, and a win on the bot's
    # time is judged by this base. A client from before the release sends none: its game counts, a win on time never.
    base_time_ms: int | None = Field(None, ge=ladder.LADDER_MIN_BASE_MS, le=ladder.LADDER_MAX_BASE_MS)
    increment_ms: int = Field(0, ge=0, le=ladder.LADDER_MAX_INCREMENT_MS)


class LadderOpponent(BaseModel):
    """A rung opponent: the name and description in the player's language are taken by the client from the catalogue by id."""
    key: str
    kind: str
    id: str
    rating: int
    bot_id: str | None = None
    config: BotPersonalityConfig | None = None


class LadderStartResponse(BaseModel):
    opponent: LadderOpponent
    color: Literal["white", "black"]
    step: int
    forfeited: ladder.LadderOutcome | None = None
    # The id of this game's fair-play session (task 39.158): "Cancel" sends it back, so it cancels only this game.
    session_id: str | None = None


async def _state(db: AsyncSession, user: User, active: str | None) -> LadderState:
    """The player's ladder: rating, the current rung number (step) and the status of each rung (ladder.rung_status)."""
    items = ladder.rungs()
    beaten = await ladder.beaten_keys(db, user.id)
    current = ladder.current_index(items, beaten)
    return LadderState(
        rating=user.ladder_rating,
        games=user.ladder_games,
        step=current,
        total=len(items),
        rungs=[
            RungOut(key=r.key, kind=r.kind, id=r.id, rating=r.rating, measured=r.measured,
                    status=ladder.rung_status(i, r, current, beaten))
            for i, r in enumerate(items)
        ],
        active_opponent=active,
    )


async def note_engine_help(request: Request, db: AsyncSession) -> None:
    """
    Notes an engine-help request in the session of the player's ladder or tournament game with a bot, if one is open
    (ladder.note_analysis, reason engine_analysis; a request without a token is not noted). The token is read first
    and the read transaction ends before the Redis round trips, so no pool connection is held while they run - nor
    while the engine works after it (task 39.157).
    """
    user_id = await optional_user_id(request, db)
    await end_reads(db)
    await ladder.note_analysis(user_id)


async def note_ladder_analysis(request: Request, db: AsyncSession = Depends(get_db)) -> None:
    """
    The dependency of every engine-help endpoint (note_engine_help), placed after forbid_engine_help_during_game: a
    request the guard refuses notes nothing. It runs before the handler, so a request the handler then refuses (an
    unknown id, a malformed body) or answers with nothing yet (a review not ready) is noted too: the mark is for asking
    the engine during the game, and the site's own client sends none of those. tests/test_engine_marks.py finds every
    route the guard is on and holds it to this mark (task 39.157).
    """
    await note_engine_help(request, db)


@router.get("", response_model=LadderState)
async def get_ladder(db: AsyncSession = Depends(get_db), user: User = Depends(get_current_user)) -> LadderState:
    """The player's progress on the ladder and the opponent of the open game, if there is one."""
    session = await ladder.get_session(user.id)
    return await _state(db, user, session.rung_key if session else None)


class LadderAbortResponse(BaseModel):
    """
    Always True: a cancel that cancels nothing is refused with a code (task 39.158) - the board shows any 200 as a
    cancelled game. The field stays for the clients that read it.
    """
    aborted: bool


@router.post("/abort", response_model=LadderAbortResponse)
async def abort_ladder_game(
        session_id: str | None = Query(None, pattern=ladder.SESSION_ID_PATTERN),
        db: AsyncSession = Depends(get_db), user: User = Depends(get_current_user),
) -> LadderAbortResponse:
    """
    Cancel the open ladder game before the player's first move (task 44.7): no result, no rating, the next start forfeits
    nothing. 409 abort_too_late once the player has moved. The game is named by the session_id its start returned (task
    39.158): when its session is gone - another ladder game started since, in another tab, or it outlived its lifetime -
    nothing is cancelled and the answer is 409 ladder_game_abort_unavailable, the same as when no game is open at all.
    Without session_id (a client from before 39.158) the open game is cancelled, whichever it is. The read of the user
    ends before the session's WATCH, so no pool connection waits on Redis.
    """
    await end_reads(db)
    try:
        if await ladder.abort_unstarted(user.id, session_id=session_id) is None:
            raise DomainError("ladder_game_abort_unavailable")
    except DomainError as exc:
        raise exc.to_http(409) from None
    return LadderAbortResponse(aborted=True)


@router.post("/start", response_model=LadderStartResponse)
async def start_ladder_game(
        payload: LadderStartRequest, db: AsyncSession = Depends(get_db), user: User = Depends(get_current_user),
) -> LadderStartResponse:
    """
    Opens a game with the next opponent. An abandoned game with a move of the player counts as a loss; one without is
    cancelled (ladder.forfeit_abandoned, task 44.7).
    """
    forfeited = await ladder.forfeit_abandoned(db, user)

    index, rung = await ladder.current_rung(db, user)
    color = payload.color if payload.color != "random" else random.choice(("white", "black"))
    control_given = payload.base_time_ms is not None
    session = await ladder.open_session(user.id, rung, color, base_time_ms=payload.base_time_ms,
                                        increment_ms=payload.increment_ms if control_given else None)
    archetype = ladder.archetype_for(rung)
    return LadderStartResponse(
        opponent=LadderOpponent(
            key=rung.key, kind=rung.kind, id=rung.id, rating=rung.rating,
            bot_id=rung.key if rung.kind == "historical" else None,
            config=archetype.config if archetype else None,
        ),
        color=color,
        step=index,
        forfeited=forfeited,
        session_id=session.session_id,
    )
