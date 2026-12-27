# --- FILE: src/api/game_import.py ---
"""
Import of games from lichess, chess.com and PGN (task 24.1): list, review with the mentor, personal puzzles.

Only for logged-in users: games are bound to the player. During a game with a human import and review are closed
(forbid_engine_help_during_game): otherwise the PGN of a game in progress could be pasted into the "import" and an engine
evaluation obtained. During a ladder or tournament game with a bot they are noted in that game's session for the same
reason (note_ladder_analysis, task 39.157). A game whose main line passes the player's off-book correspondence position
is neither imported nor reviewed while that game stands there (409 engine_locked_correspondence, task 39.194:
fair_play.correspondence_locked_keys, game_import.refuse_locked). The import frequency is RATE_LIMIT_GAME_IMPORT per
RATE_LIMIT_GAME_IMPORT_WINDOW_S per player; the review has the shared game analysis limit. /subscriptions - the opt-in
daily import (game_import_schedule.py): no foreign request is made here, the scheduled task does the import.
/games/{id}/chess960 - the positions of an imported Fischer random game for the 960 viewer: the client chess library has
no 960 castling, so the server replays the game.
"""

import asyncio
import io
from typing import Literal

import chess.pgn
from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from src.api.analysis import GAME_ANALYSIS_QUOTA, _engine_busy, _game_analysis_lock
from src.api.deps import get_current_user
from src.api.fair_play import correspondence_locked_keys, forbid_engine_help_during_game
from src.api.ladder import note_ladder_analysis
from src.api.rate_limit import enforce_rate_limit, rate_limit, section_limit
from src.api.route_params import RowId
from src.core.config import settings
from src.core.errors import DomainValueError
from src.core.public_ids import MAX_NUMERIC_ID
from src.core.types import JsonObject
from src.db.session import get_db
from src.models.imported_game import ImportedGame
from src.models.user import User
from src.schemas.analysis import FullGameAnalysisResponse
from src.services import chess960, game_import, game_import_schedule, personal_puzzles
from src.services.analysis_service import is_fallback_review
from src.services.engine_pool import EngineBusyError, engine_work
from src.services.game_summary import summarize
from src.services.switches import switch_guard
from src.services.task_dispatch import schedule_imported_analyses_in_background

router = APIRouter(dependencies=[Depends(section_limit("game_import"))])


class SiteImportRequest(BaseModel):
    source: Literal["lichess", "chesscom"]
    username: str = Field(..., min_length=2, max_length=30, pattern=r"^[A-Za-z0-9_-]+$")
    max: int = Field(10, ge=1, le=50)


class PgnImportRequest(BaseModel):
    pgn: str = Field(..., min_length=1, max_length=game_import.MAX_PGN_CHARS)
    player: str = Field("", max_length=game_import.NAME_MAX, description="Your name in the PGN headers")
    max: int = Field(10, ge=1, le=50)


async def import_rate_limit(user: User = Depends(get_current_user)) -> None:
    await enforce_rate_limit("game_import", f"user:{user.id}", settings.RATE_LIMIT_GAME_IMPORT,
                             settings.RATE_LIMIT_GAME_IMPORT_WINDOW_S, "import_rate_limited")


def _limit(requested: int) -> int:
    return max(1, min(requested, settings.GAME_IMPORT_MAX_GAMES))


async def _finish(db: AsyncSession, user: User, result: JsonObject) -> JsonObject:
    """New games go to the background review (and puzzles from mistakes); the client gets their cards."""
    added_ids: list[int] = result["added"]
    schedule_imported_analyses_in_background(added_ids)
    games = [await db.get(ImportedGame, imported_id) for imported_id in added_ids]
    return {"added": [game_import.view(game) for game in games if game is not None],
            "duplicates": result["duplicates"], "skipped": result["skipped"]}


def _http(exc: game_import.GameImportError) -> HTTPException:
    headers = {"Retry-After": str(exc.params["retry_after"])} if "retry_after" in exc.params else None
    return exc.to_http(exc.status_code, headers=headers)


@router.post("/fetch", response_model=None, dependencies=[Depends(switch_guard("game_import")),
             Depends(forbid_engine_help_during_game), Depends(import_rate_limit), Depends(note_ladder_analysis)])
async def import_from_site(payload: SiteImportRequest, user: User = Depends(get_current_user),
                           db: AsyncSession = Depends(get_db)) -> JsonObject:
    """The player's latest games from lichess or chess.com by nickname."""
    try:
        locked = await correspondence_locked_keys(db, user.id)
        result = await game_import.import_from_site(db, user, payload.source, payload.username, _limit(payload.max),
                                                    locked)
    except game_import.GameImportError as exc:
        raise _http(exc) from None
    return await _finish(db, user, result)


@router.post("/pgn", response_model=None, dependencies=[Depends(switch_guard("game_import")),
             Depends(forbid_engine_help_during_game), Depends(import_rate_limit), Depends(note_ladder_analysis)])
async def import_pgn(payload: PgnImportRequest, user: User = Depends(get_current_user),
                     db: AsyncSession = Depends(get_db)) -> JsonObject:
    """Games from the pasted PGN; the player's side is determined by the name in the headers."""
    try:
        locked = await correspondence_locked_keys(db, user.id)
        result = await game_import.import_pgn(db, user, payload.pgn, payload.player, _limit(payload.max), locked)
    except game_import.GameImportError as exc:
        raise _http(exc) from None
    return await _finish(db, user, result)


@router.get("/games", response_model=None)
async def list_games(offset: int = Query(0, ge=0, le=MAX_NUMERIC_ID), limit: int = Query(20, ge=1, le=100),
                     user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)) -> JsonObject:
    return await game_import.list_games(db, user, offset, limit)


async def _own(db: AsyncSession, user: User, imported_id: int) -> ImportedGame:
    try:
        return await game_import.get_own(db, user, imported_id)
    except game_import.GameImportError as exc:
        raise _http(exc) from None


@router.get("/games/{imported_id}", response_model=None)
async def get_game(imported_id: RowId, user: User = Depends(get_current_user),
                   db: AsyncSession = Depends(get_db)) -> JsonObject:
    game = await _own(db, user, imported_id)
    return {**game_import.view(game), "puzzle_plies": await personal_puzzles.plies_for_imported(db, game.id, user)}


@router.get("/games/{imported_id}/pgn", response_model=None, response_class=PlainTextResponse)
async def get_pgn(imported_id: RowId, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)) -> str:
    return (await _own(db, user, imported_id)).pgn


@router.get("/games/{imported_id}/chess960", response_model=None)
async def get_chess960(imported_id: RowId, user: User = Depends(get_current_user),
                       db: AsyncSession = Depends(get_db)) -> JsonObject:
    """
    An imported Fischer game step by step: the position after every ply (Shredder-FEN, castling replayed by the 960 rules),
    the moves (UCI, castling as "king takes its rook") and SAN. Another variant - not_chess960_game (400).
    """
    game = await _own(db, user, imported_id)
    try:
        return chess960.archive_record(game.pgn).view(game.id)
    except DomainValueError as exc:
        raise exc.to_http(status.HTTP_400_BAD_REQUEST) from None


@router.delete("/games/{imported_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_game(imported_id: RowId, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)) -> None:
    await _own(db, user, imported_id)
    await game_import.remove(db, user, imported_id)


async def _refuse_locked_game(db: AsyncSession, user: User, game: ImportedGame) -> None:
    """An imported game whose main line passes the player's off-book correspondence position gets no review while that
    game stands there (task 39.194): it may have been imported before the correspondence game reached the position."""
    locked = await correspondence_locked_keys(db, user.id)
    if locked:
        stored = await asyncio.to_thread(chess.pgn.read_game, io.StringIO(game.pgn))   # CPU work, off the event loop
        if stored is not None:
            try:
                await game_import.refuse_locked([stored], locked)
            except game_import.GameImportError as exc:
                raise _http(exc) from None


def _report(game: ImportedGame, data: JsonObject) -> JsonObject:
    return {**data, "game_id": game.id, "summary": summarize(data.get("moves", []), game.result)}


@router.get("/games/{imported_id}/analysis", response_model=FullGameAnalysisResponse | None,
            dependencies=[Depends(forbid_engine_help_during_game), Depends(note_ladder_analysis)])
async def get_analysis(imported_id: RowId, user: User = Depends(get_current_user),
                       db: AsyncSession = Depends(get_db)) -> JsonObject | None:
    """The finished review (after the background task) or null."""
    game = await _own(db, user, imported_id)
    await _refuse_locked_game(db, user, game)
    data = game_import.cached_analysis(game)
    return _report(game, data) if data is not None else None


@router.post(
    "/games/{imported_id}/analysis", response_model=FullGameAnalysisResponse,
    dependencies=[Depends(switch_guard("game_analysis")), Depends(forbid_engine_help_during_game),
                  Depends(rate_limit("analysis_game", "RATE_LIMIT_GAME_ANALYSIS")), Depends(GAME_ANALYSIS_QUOTA.check),
                  Depends(note_ladder_analysis)],
)
async def run_analysis(imported_id: RowId, http: Request, force: bool = Query(default=False),
                       user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)) -> JsonObject:
    """A review on request - if the background task has not reached it yet or the broker is unavailable; then puzzles from
    mistakes, unless the installed engine did not start (is_fallback_review, task 39.177): the static review is answered,
    and puzzles never come from it or from an older stored one."""
    game = await _own(db, user, imported_id)
    await _refuse_locked_game(db, user, game)
    async with _game_analysis_lock(f"imported:{imported_id}"):
        try:
            with engine_work("analysis"):
                data = await game_import.analyze(db, game, force=force)
        except EngineBusyError:
            raise _engine_busy() from None
        except DomainValueError as exc:
            raise exc.to_http(400) from exc
    await GAME_ANALYSIS_QUOTA.record(http)
    if is_fallback_review(data):
        return _report(game, data)
    try:
        await personal_puzzles.extract_for_imported(db, game.id)
    except EngineBusyError:
        pass  # the next review will compute the puzzles; the review itself is already done
    return _report(game, data)


class SubscriptionRequest(BaseModel):
    username: str = Field(..., min_length=2, max_length=30, pattern=r"^[A-Za-z0-9_-]+$")


@router.get("/subscriptions", response_model=None)
async def list_subscriptions(user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)) -> JsonObject:
    """Daily import (24.1): the sites the player follows and how the last run went."""
    return {"subscriptions": await game_import_schedule.list_for(db, user)}


@router.put("/subscriptions/{source}", response_model=None, dependencies=[Depends(import_rate_limit)])
async def subscribe(source: Literal["lichess", "chesscom"], payload: SubscriptionRequest,
                    user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)) -> JsonObject:
    """Turns the daily import from a site on or changes the username; the first run comes with the schedule."""
    try:
        return await game_import_schedule.subscribe(db, user, source, payload.username)
    except game_import.GameImportError as exc:
        raise _http(exc) from None


@router.delete("/subscriptions/{source}", status_code=status.HTTP_204_NO_CONTENT)
async def unsubscribe(source: Literal["lichess", "chesscom"], user: User = Depends(get_current_user),
                      db: AsyncSession = Depends(get_db)) -> None:
    """Turns the daily import from a site off; the imported games stay."""
    await game_import_schedule.unsubscribe(db, user, source)
