"""
Game library (task 27.1): the tree of collections, games of a collection, search and a game for viewing. Without login only
public collections are visible; one's own private ones - to the owner, service ones - to moderators. The engine is not called.
"""

import random
from typing import cast

from fastapi import APIRouter, Depends, Path, Query
from fastapi.responses import PlainTextResponse
from sqlalchemy import ColumnElement, exists, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from src.api.deps import optional_user
from src.api.rate_limit import rate_limit
from src.core.errors import ApiError
from src.core.public_ids import MAX_NUMERIC_ID, MIN_NUMERIC_ID
from src.core.types import JsonObject
from src.db.session import get_db
from src.models.game_outcome import FINISHED_RESULTS
from src.models.library import LibraryAnnotation, LibraryCollection, LibraryGame, LibraryGameCollection
from src.models.user import User
from src.services import library, pawn_structures
from src.services import miniatures as miniatures_service
from src.services import structure_quiz as structure_quiz_service
from src.services.game_themes import GAME_THEMES
from src.services.game_themes import decode as decode_themes

router = APIRouter(dependencies=[Depends(rate_limit("library", "RATE_LIMIT_PUZZLES"))])

PAGE = 50
RESULTS = FINISHED_RESULTS
# Decisive results: in a miniature (mark 27.5) somebody won.
DECISIVE = RESULTS[:2]


def _row(game: LibraryGame) -> JsonObject:
    return {"id": game.id, "white": game.white, "black": game.black, "event": game.event, "site": game.site,
            "date": game.date, "year": game.year, "result": game.result, "eco": game.eco, "opening": game.opening,
            "plies": game.plies, "structure": game.structure, "themes": decode_themes(game.themes)}


def _visible_game(user: User | None) -> ColumnElement[bool]:
    """A game is visible if it lies in at least one visible collection."""
    return exists().where(
        LibraryGameCollection.game_id == LibraryGame.id,
        LibraryGameCollection.collection_id == LibraryCollection.id,
        library.visible_clause(user),
    )


async def _visible_game_or_404(db: AsyncSession, game_id: int, user: User | None) -> LibraryGame:
    game = await db.scalar(select(LibraryGame).where(LibraryGame.id == game_id, _visible_game(user)))
    if game is None:
        raise ApiError(404, "library_game_not_found")
    return game


@router.get("/collections", response_model=None)
async def collections(db: AsyncSession = Depends(get_db), user: User | None = Depends(optional_user)) -> JsonObject:
    """Visible collections as a flat list (the client builds the tree by parent_id) with the number of their own games."""
    counts = (select(LibraryGameCollection.collection_id, func.count().label("n"))
              .group_by(LibraryGameCollection.collection_id).subquery())
    rows = (await db.execute(
        select(LibraryCollection, func.coalesce(counts.c.n, 0))
        .outerjoin(counts, counts.c.collection_id == LibraryCollection.id)
        .where(library.visible_clause(user))
        .order_by(LibraryCollection.sort, LibraryCollection.name)
    )).all()
    return {"collections": [{"id": c.id, "parent_id": c.parent_id, "name": c.name, "visibility": c.visibility,
                             "games": n} for c, n in rows]}


@router.get("/collections/{collection_id}/games", response_model=None)
async def collection_games(collection_id: int = Path(..., ge=1, le=MAX_NUMERIC_ID), offset: int = Query(0, ge=0,
                           le=MAX_NUMERIC_ID),
                           limit: int = Query(PAGE, ge=1, le=200), db: AsyncSession = Depends(get_db),
                           user: User | None = Depends(optional_user)) -> JsonObject:
    """
    Games of a library collection, paginated. A collection that this visitor must not see answers as
    non-existent.
    """
    collection = await db.scalar(select(LibraryCollection).where(LibraryCollection.id == collection_id,
                                                                 library.visible_clause(user)))
    if collection is None:
        raise ApiError(404, "library_collection_not_found")
    total = await db.scalar(select(func.count()).select_from(LibraryGameCollection)
                            .where(LibraryGameCollection.collection_id == collection.id)) or 0
    games = (await db.execute(
        select(LibraryGame).join(LibraryGameCollection, LibraryGameCollection.game_id == LibraryGame.id)
        .where(LibraryGameCollection.collection_id == collection.id)
        .order_by(LibraryGameCollection.sort, LibraryGame.id).offset(offset).limit(limit)
    )).scalars().all()
    return {"id": collection.id, "name": collection.name, "total": total, "games": [_row(g) for g in games]}


@router.get("/games", response_model=None)
async def search(player: str = Query("", max_length=60), eco: str = Query("", max_length=3),
                 year_from: int | None = Query(None, ge=1400, le=2200), year_to: int | None = Query(None, ge=1400, le=2200),
                 result: str = Query("", max_length=7), max_plies: int | None = Query(None, ge=1, le=1000),
                 structure: str = Query("", max_length=20), miniature: bool = Query(False), beautiful: bool = Query(False),
                 theme: str = Query("", max_length=24),
                 moves: str = Query("", max_length=400, pattern=r"^[a-h1-8qrbn ]*$"),
                 offset: int = Query(0, ge=0, le=MAX_NUMERIC_ID), limit: int = Query(PAGE, ge=1, le=200),
                 db: AsyncSession = Depends(get_db), user: User | None = Depends(optional_user)) -> JsonObject:
    """
    Search over visible games: player (part of the name), opening code (prefix), years, result, length, structure; moves -
    the start of the game in UCI separated by spaces (a repertoire node, 27.10; without transpositions); miniature - the
    "miniature" mark (27.5):
    a decisive game no longer than miniatures.MAX_PLIES plies (25 moves); beautiful - the "beautiful" mark (beauty.py);
    theme - a tactic that paid off in the game (game_themes.py).
    """
    conditions = [_visible_game(user)]
    if player.strip():
        needle = player.strip().lower()
        conditions.append(func.lower(LibraryGame.white).contains(needle, autoescape=True)
                          | func.lower(LibraryGame.black).contains(needle, autoescape=True))
    if eco.strip():
        conditions.append(LibraryGame.eco.startswith(eco.strip().upper(), autoescape=True))
    if year_from is not None:
        conditions.append(LibraryGame.year >= year_from)
    if year_to is not None:
        conditions.append(LibraryGame.year <= year_to)
    if result in RESULTS:
        conditions.append(LibraryGame.result == result)
    if max_plies is not None:
        conditions.append(LibraryGame.plies <= max_plies)
    if structure in pawn_structures.STRUCTURES:
        conditions.append(LibraryGame.structure == structure)
    if miniature:
        conditions.append(LibraryGame.plies <= miniatures_service.MAX_PLIES)
        conditions.append(LibraryGame.result.in_(DECISIVE))
    if beautiful:
        conditions.append(LibraryGame.beautiful.is_(True))
    if theme in GAME_THEMES:
        conditions.append(LibraryGame.themes.contains(f",{theme},", autoescape=True))
    prefix = " ".join(moves.split())
    if prefix:
        conditions.append((LibraryGame.moves == prefix) | LibraryGame.moves.startswith(prefix + " ", autoescape=True))
    total = await db.scalar(select(func.count()).select_from(LibraryGame).where(*conditions)) or 0
    games = (await db.execute(
        select(LibraryGame).where(*conditions)
        .order_by(LibraryGame.year.desc().nulls_last(), LibraryGame.id).offset(offset).limit(limit)
    )).scalars().all()
    return {"total": total, "games": [_row(g) for g in games]}


@router.get("/structure-quiz", response_model=None)
async def structure_quiz(count: int = Query(10, ge=1, le=20), seed: int | None = Query(None, ge=MIN_NUMERIC_ID,
                         le=MAX_NUMERIC_ID),
                         db: AsyncSession = Depends(get_db)) -> JsonObject:
    """"Recognise the structure" (27.9): positions from public tagged games, the missing ones - training skeletons."""
    rng = random.Random(seed)
    rows = (await db.execute(
        select(LibraryGame.id, LibraryGame.structure, LibraryGame.moves)
        .where(LibraryGame.structure.is_not(None), LibraryGame.start_fen.is_(None), _visible_game(None))
        .order_by(func.random()).limit(count * 4)
    )).all()
    questions = structure_quiz_service.build([(r[0], cast(str, r[1]), r[2]) for r in rows], count, rng)  # structure NOT NULL
    return {"questions": [{"fen": q.fen, "answer": q.answer, "options": q.options, "game_id": q.game_id, "ply": q.ply}
                          for q in questions]}


@router.get("/miniatures", response_model=None)
async def miniatures(count: int = Query(10, ge=1, le=20), seed: int | None = Query(None, ge=MIN_NUMERIC_ID, le=MAX_NUMERIC_ID),
                     db: AsyncSession = Depends(get_db)) -> JsonObject:
    """"Miniatures" (27.9): short public games that ended in mate - find the last move."""
    rows = (await db.execute(
        select(LibraryGame.id, LibraryGame.moves)
        .where(LibraryGame.mate_finish.is_(True), LibraryGame.plies <= miniatures_service.MAX_PLIES,
               LibraryGame.start_fen.is_(None), _visible_game(None))
        .order_by(func.random()).limit(count * 2)
    )).all()
    found = miniatures_service.pick([(r[0], r[1]) for r in rows], count, random.Random(seed))
    ids = [m.game_id for m in found]
    games = {g.id: g for g in (await db.execute(select(LibraryGame).where(LibraryGame.id.in_(ids)))).scalars()}
    return {"miniatures": [{**_row(games[m.game_id]), "fen": m.fen, "moves": m.moves, "answer": m.answer} for m in found]}


@router.get("/games/{game_id}", response_model=None)
async def game(game_id: int = Path(..., ge=1, le=MAX_NUMERIC_ID), db: AsyncSession = Depends(get_db),
               user: User | None = Depends(optional_user)) -> JsonObject:
    """
    A library game for viewing: headers, moves, the collections it lies in (only those visible to the visitor), and
    the annotation, if there is one.
    """
    found = await _visible_game_or_404(db, game_id, user)
    in_collections = (await db.execute(
        select(LibraryCollection.id, LibraryCollection.name)
        .join(LibraryGameCollection, LibraryGameCollection.collection_id == LibraryCollection.id)
        .where(LibraryGameCollection.game_id == found.id, library.visible_clause(user))
        .order_by(LibraryCollection.path)
    )).all()
    annotation = await db.scalar(select(LibraryAnnotation).where(LibraryAnnotation.game_id == found.id))
    return {**_row(found), "start_fen": found.start_fen, "moves": found.moves.split(),
            "collections": [{"id": cid, "name": name} for cid, name in in_collections],
            "annotation": library.annotation_view(annotation, user)}


@router.get("/games/{game_id}/pgn", response_model=None)
async def game_pgn(game_id: int = Path(..., ge=1, le=MAX_NUMERIC_ID), db: AsyncSession = Depends(get_db),
                   user: User | None = Depends(optional_user)) -> PlainTextResponse:
    found = await _visible_game_or_404(db, game_id, user)
    return PlainTextResponse(library.to_pgn(found), media_type="application/x-chess-pgn", headers={
        "Content-Disposition": f"attachment; filename=regence_library_{found.id}.pgn"})
