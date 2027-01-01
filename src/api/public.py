# --- FILE: src/api/public.py ---
"""
Open read-only API (task 24.3): the player's profile, their games and ratings, the leaderboard, bot strength; and a club's
table for the club's own site behind the coach's key (task 41.34, src/services/club_table.py).

Apart from the club table, the same as what is visible on the site without login anyway -
in a stable form for one's own programs and research: addresses
under
/api/v1/public do not change without a version change. Nothing personal: no e-mail, no settings, no unfinished games;
deleted accounts have no profile. The limit is RATE_LIMIT_PUBLIC_API requests per window per address (or per player if
the request has a token); there are no engine evaluations or moves here, so the API does not interfere with fair play.

Children are not exposed (owner decision 9.1 of 02.12.2026, task 36.2): a player in kid mode has no public profile,
games or rating history here (the same user_not_found as an unknown name), is left out of the leaderboard, and in the
games of others the child's name is hidden - null in JSON and "?" in PGN headers (the PGN convention for unknown).

A machine-readable description of exactly these addresses (OpenAPI 3, task 38.2) is served at
/api/v1/public/openapi.json in every environment: the full API description (/docs) stays off in production, so only the
stable public part is published. It is built once per process from the routes of this router.
"""

from datetime import datetime

from fastapi import APIRouter, Depends, FastAPI, Header, Query, Request, status
from fastapi.openapi.utils import get_openapi
from fastapi.responses import PlainTextResponse
from sqlalchemy import Row, desc, func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from src.api import bots as bots_api
from src.api import profile
from src.api.rate_limit import rate_limit
from src.api.route_params import RowId
from src.core.config import settings
from src.core.errors import ApiError, DomainError
from src.core.public_ids import MAX_NUMERIC_ID
from src.core.types import JsonObject
from src.db.session import get_db
from src.models.game import Game, GameStatus
from src.models.user import RATING_CATEGORIES, RatingCategory, User
from src.services import club_table as club_table_service
from src.services import kid_mode
from src.services.bots import calibration
from src.services.rating import classify_time_control

VERSION = 1
MAX_GAMES = 100
MAX_PGN_GAMES = 200

router = APIRouter(dependencies=[Depends(rate_limit("public_api", "RATE_LIMIT_PUBLIC_API", code="public_api_rate_limited"))])

ENDPOINTS = (
    "/api/v1/public",
    "/api/v1/public/players/{username}",
    "/api/v1/public/players/{username}/games",
    "/api/v1/public/players/{username}/games.pgn",
    "/api/v1/public/players/{username}/rating-history",
    "/api/v1/public/games/{id}",
    "/api/v1/public/games/{id}.pgn",
    "/api/v1/public/leaderboard",
    "/api/v1/public/bots",
    "/api/v1/public/clubs/{club_id}/table",
    "/api/v1/public/openapi.json",
)
PREFIX = "/api/v1/public"
OPENAPI_TITLE = "Regence open API"
OPENAPI_DESCRIPTION = (
    "Read-only: player profiles, finished games (JSON and PGN), rating history, the leaderboard, bot strength and a "
    "club's table for its own site (with the coach's key in the X-Club-Key header). "
    "No personal data beyond player names, no engine evaluations. Addresses do not change without a version change."
)
_openapi_cache: dict[str, object] = {}


async def _player(db: AsyncSession, username: str) -> User:
    user = await profile._resolve_user(db, username, None)   # a guest: a child is not found
    if user is None or user.kid_mode:
        raise ApiError(404, "user_not_found", username=username)
    return user


def _public_name(username: str | None, kid: bool) -> str | None:
    """A player's name as the open API shows it: hidden (None) for a child in kid mode."""
    return None if kid else username


def _kid_sides(white_kid: bool, black_kid: bool) -> set[str]:
    """The sides whose name and rating the open API hides in a PGN (kid_mode.hide_in_pgn): the children."""
    return {side for side, kid in (("white", white_kid), ("black", black_kid)) if kid}


def _iso(value: datetime | None) -> str | None:
    return value.isoformat() if value is not None else None


def _game_view(game: Game, white: str | None, black: str | None) -> JsonObject:
    return {
        "id": game.id, "white": white, "black": black, "result": game.result, "termination": game.termination,
        "rated": game.is_rated, "speed": classify_time_control(game.base_time_ms, game.increment_ms),
        "base_time_s": game.base_time_ms // 1000, "increment_s": game.increment_ms // 1000, "eco": game.eco,
        "finished_at": _iso(game.finished_at), "pgn": f"/api/v1/public/games/{game.id}.pgn",
    }


def _schema_refs(node: object) -> set[str]:
    """Names of the component schemas a part of an OpenAPI document refers to ("#/components/schemas/<name>")."""
    if isinstance(node, dict):
        ref = node.get("$ref")
        own = {ref.rsplit("/", 1)[-1]} if isinstance(ref, str) else set()
        return own.union(*(_schema_refs(value) for value in node.values()))
    if isinstance(node, list):
        return set().union(*(_schema_refs(item) for item in node))
    return set()


def public_openapi(app: FastAPI) -> dict[str, object]:
    """
    The OpenAPI document of the addresses under PREFIX only, with just the schemas they use. Built from the whole
    application's description (an included router's routes do not carry the prefix in app.routes) and cached: the
    routes do not change while the process runs.
    """
    if not _openapi_cache:
        full = get_openapi(title=OPENAPI_TITLE, version=str(VERSION), description=OPENAPI_DESCRIPTION, routes=app.routes)
        paths = {path: item for path, item in full["paths"].items() if path.startswith(PREFIX)}
        schemas = full.get("components", {}).get("schemas", {})
        needed: set[str] = set()
        frontier = _schema_refs(paths)
        while frontier - needed:  # schemas may refer to other schemas
            needed |= frontier
            frontier = _schema_refs([schemas[name] for name in needed if name in schemas])
        document = {**full, "paths": paths}
        document.pop("components", None)
        if needed:
            document["components"] = {"schemas": {name: schemas[name] for name in sorted(needed) if name in schemas}}
        _openapi_cache.update(document)
    return _openapi_cache


@router.get("/openapi.json")
async def openapi_description(request: Request) -> dict[str, object]:
    """The open API described in OpenAPI 3: only the addresses of this API, also in production."""
    return public_openapi(request.app)


@router.get("", response_model=None)
async def index() -> JsonObject:
    """What is in the API and what the request limit is."""
    return {"version": VERSION, "read_only": True, "endpoints": list(ENDPOINTS),
            "rate_limit": {"requests": settings.RATE_LIMIT_PUBLIC_API, "window_s": settings.RATE_LIMIT_WINDOW_S}}


@router.get("/players/{username}", response_model=None)
async def player(username: str, db: AsyncSession = Depends(get_db)) -> JsonObject:
    """Open API: the player's profile - ratings by category, the ladder, the number of games."""
    user = await _player(db, username)
    games = await db.scalar(select(func.count(Game.id)).where(*profile._archive_conditions(user.id))) or 0
    return {
        "username": user.username, "bot": bool(user.is_bot), "created_at": _iso(user.created_at),
        "ratings": {category: user.rating_for(category) for category in RATING_CATEGORIES},
        "ladder": {"rating": user.ladder_rating, "games": user.ladder_games},
        "games": games,
    }


async def _games(db: AsyncSession, user: User, limit: int, offset: int,
                 rated: bool | None) -> tuple[int, list[Row[Game, str, bool, str, bool]]]:
    white, black = aliased(User), aliased(User)
    conditions = profile._archive_conditions(user.id)
    if rated is not None:
        conditions.append(Game.is_rated.is_(rated))
    total = await db.scalar(select(func.count(Game.id)).where(*conditions)) or 0
    rows = (await db.execute(
        select(Game, white.username, white.kid_mode, black.username, black.kid_mode)
        .join(white, Game.white_player_id == white.id).join(black, Game.black_player_id == black.id)
        .where(*conditions).order_by(desc(Game.finished_at), desc(Game.id)).limit(limit).offset(offset)
    )).all()
    return total, list(rows)


@router.get("/players/{username}/games", response_model=None)
async def player_games(username: str, limit: int = Query(20, ge=1, le=MAX_GAMES), offset: int = Query(0, ge=0,
                       le=MAX_NUMERIC_ID),
                       rated: bool | None = Query(None, description="Only rated (true) or only casual"),
                       db: AsyncSession = Depends(get_db)) -> JsonObject:
    """The player's finished games, from newest to oldest."""
    user = await _player(db, username)
    total, rows = await _games(db, user, limit, offset, rated)
    return {"total": total, "offset": offset, "games": [
        _game_view(game, _public_name(white, white_kid), _public_name(black, black_kid))
        for game, white, white_kid, black, black_kid in rows]}


@router.get("/players/{username}/games.pgn", response_model=None, response_class=PlainTextResponse)
async def player_games_pgn(username: str, limit: int = Query(50, ge=1, le=MAX_PGN_GAMES), offset: int = Query(0, ge=0,
                           le=MAX_NUMERIC_ID),
                           rated: bool | None = Query(None), db: AsyncSession = Depends(get_db)) -> PlainTextResponse:
    """The same games as a single PGN file."""
    user = await _player(db, username)
    total, rows = await _games(db, user, limit, offset, rated)
    text = "\n\n".join(
        kid_mode.hide_in_pgn((game.pgn or "").strip(), _kid_sides(white_kid, black_kid),
                             [name for name, kid in ((white, white_kid), (black, black_kid)) if kid and name])
        for game, white, white_kid, black, black_kid in rows)
    return PlainTextResponse(text + ("\n" if text else ""), media_type="application/x-chess-pgn",
                             headers={"X-Total-Count": str(total)})


@router.get("/players/{username}/rating-history", response_model=None)
async def player_rating_history(username: str, category: RatingCategory = Query("blitz"),
                                limit: int = Query(200, ge=1, le=1000), db: AsyncSession = Depends(get_db)) -> JsonObject:
    await _player(db, username)
    history: JsonObject = await profile.get_rating_history(username, category, limit, db, None)
    return history


async def _finished_game(db: AsyncSession, game_id: int) -> Game:
    game = await db.get(Game, game_id)
    if game is None or game.status != GameStatus.COMPLETED or not game.pgn:
        raise ApiError(404, "game_not_found", game_id=game_id)
    return game


@router.get("/games/{game_id}.pgn", response_model=None, response_class=PlainTextResponse)
async def game_pgn(game_id: RowId, db: AsyncSession = Depends(get_db)) -> PlainTextResponse:
    game = await _finished_game(db, game_id)
    white, black = await db.get(User, game.white_player_id), await db.get(User, game.black_player_id)
    sides = _kid_sides(bool(white and white.kid_mode), bool(black and black.kid_mode))
    names = [user.username for user in (white, black) if user is not None and user.kid_mode]
    return PlainTextResponse(kid_mode.hide_in_pgn(game.pgn or "", sides, names), media_type="application/x-chess-pgn")


@router.get("/games/{game_id}", response_model=None)
async def game(game_id: RowId, db: AsyncSession = Depends(get_db)) -> JsonObject:
    """A finished game: who played, the result, the time control. Games in progress are not served."""
    record = await _finished_game(db, game_id)
    white = await db.get(User, record.white_player_id)
    black = await db.get(User, record.black_player_id)
    return _game_view(record, _public_name(white.username, white.kid_mode) if white else "?",
                      _public_name(black.username, black.kid_mode) if black else "?")


@router.get("/leaderboard", response_model=None)
async def leaderboard(category: RatingCategory = Query("blitz"), limit: int = Query(50, ge=1, le=100),
                      db: AsyncSession = Depends(get_db)) -> JsonObject:
    rows = await profile.get_leaderboard(category, limit, db, None)   # a guest: no child (task 44.5)
    kids = set((await db.execute(select(User.username).where(
        User.username.in_([r["username"] for r in rows]), User.kid_mode.is_(True)))).scalars().all())
    return {"category": category, "players": [{"rank": r["rank"], "username": r["username"], "rating": r["rating"]}
                                              for r in rows if r["username"] not in kids]}


@router.get("/clubs/{club_id}/table", response_model=None)
async def club_table(club_id: RowId, x_club_key: str | None = Header(None, max_length=200),
                     db: AsyncSession = Depends(get_db)) -> JsonObject:
    """
    A club's table for the club's own website (task 41.34): per student the name, the four ratings and the games, wins,
    draws and losses of the last 30 days. Needs the coach's key in the X-Club-Key header; children are in it only with
    their guardian's consent (src/services/club_table.py). A wrong key or an unknown club - 404 club_table_unavailable.
    """
    try:
        return await club_table_service.table(db, club_id, x_club_key)
    except DomainError as exc:
        raise exc.to_http(status.HTTP_404_NOT_FOUND) from exc


@router.get("/bots", response_model=None)
async def bots(db: AsyncSession = Depends(get_db)) -> JsonObject:
    """Bot strength: declared and measured (with ±95 % and the number of games), calibration information and its logs."""
    catalog = await bots_api.get_bot_catalog(db)
    fields = ("id", "declared_rating", "rating", "measured", "games", "ci95", "live")
    return {
        "calibration": catalog["calibration"],
        "bots": [{"kind": kind, **{field: item.get(field) for field in fields}}
                 for kind, key in (("historical", "historical"), ("archetype", "archetypes")) for item in catalog[key]],
        "runs": calibration.runs(),
    }
