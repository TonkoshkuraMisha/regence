# --- FILE: src/api/watch.py ---
"""
"Watch" (task 16.3): the archive of masters' games with filters, the "Game of the day" and "fun collections". Games in progress
now between people - GET /profile/games/live; games of players against bots - GET /watch/bot-games (owner's report of
11.12.2026; the positions come from src/services/live_bot_games.py). Filters are in SQL: player name, years (pgn_date
starts with the year), opening code (eco), result.
"""

import datetime as dt
import zlib
from collections.abc import Sequence
from typing import Any

from fastapi import APIRouter, Depends, Query
from sqlalchemy import Select, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from src.api.deps import optional_user
from src.api.rate_limit import rate_limit
from src.core.public_ids import MAX_NUMERIC_ID
from src.core.types import JsonObject
from src.db.session import get_db
from src.models.collection import CollectionEntry
from src.models.game import Game, GameStatus
from src.models.game_outcome import FINISHED_RESULTS, GameResult
from src.models.user import User
from src.services import contact_rules, kid_mode, player_kinds
from src.services.collections import COLLECTIONS
from src.services.live_bot_games import live_bot_games

router = APIRouter(dependencies=[Depends(rate_limit("watch", "RATE_LIMIT_PUZZLES"))])

RESULTS = FINISHED_RESULTS


def _archive_query() -> tuple[Select[tuple[int, str, str, str | None, str | None, str | None, str | None]],
                            type[User], type[User]]:
    white, black = aliased(User), aliased(User)
    query = (
        select(Game.id, white.username, black.username, Game.pgn_date, Game.site, Game.result, Game.eco)
        .join(white, white.id == Game.white_player_id).join(black, black.id == Game.black_player_id)
        .where(*player_kinds.archive_game(white, black), Game.status == GameStatus.COMPLETED)
    )
    return query, white, black


def _item(row: Sequence[Any]) -> JsonObject:
    gid, white, black, date, site, result, eco = row
    year = (date or "")[:4]
    return {"id": gid, "white": white, "black": black, "year": year if year.isascii() and year.isdigit() else None,
            "site": site, "result": result, "eco": eco}


@router.get("/archive", response_model=None)
async def archive(
        player: str | None = Query(None, max_length=60, description="Part of the player name (any colour)"),
        year_from: int | None = Query(None, ge=1400, le=2100),
        year_to: int | None = Query(None, ge=1400, le=2100),
        eco: str | None = Query(None, pattern=r"^[A-Ea-e](\d{1,2})?$", description="Code or its start: C, C6, C60"),
        result: str | None = Query(None, pattern=r"^(1-0|0-1|1/2-1/2)$"),
        limit: int = Query(20, ge=1, le=100),
        offset: int = Query(0, ge=0, le=MAX_NUMERIC_ID),
        db: AsyncSession = Depends(get_db),
) -> JsonObject:
    """The archive of masters' games with filters: part of the player name, years, opening code and result; paginated."""
    query, white, black = _archive_query()
    if player:
        needle = player.strip().lower()
        query = query.where(or_(func.lower(white.username).contains(needle, autoescape=True),
                                func.lower(black.username).contains(needle, autoescape=True)))
    if year_from is not None:
        query = query.where(Game.pgn_date >= f"{year_from:04d}")
    if year_to is not None:
        query = query.where(Game.pgn_date < f"{year_to + 1:04d}")
    if eco:
        query = query.where(Game.eco.startswith(eco.upper(), autoescape=True))
    if result:
        query = query.where(Game.result == result)
    total = await db.scalar(select(func.count()).select_from(query.subquery())) or 0
    rows = (await db.execute(
        query.order_by(Game.pgn_date.desc().nulls_last(), Game.id.desc()).limit(limit).offset(offset)
    )).all()
    return {"total": total, "items": [_item(r) for r in rows]}


@router.get("/game-of-the-day", response_model=None)
async def game_of_the_day(db: AsyncSession = Depends(get_db)) -> JsonObject:
    """One game for everybody for the day: a decisive game of the archive, chosen by date."""
    query, _, _ = _archive_query()
    query = query.where(Game.result.in_((GameResult.WHITE_WINS, GameResult.BLACK_WINS)))
    count = await db.scalar(select(func.count()).select_from(query.subquery())) or 0
    if count == 0:
        return {"game": None}
    today = dt.datetime.now(dt.UTC).date()
    offset = zlib.crc32(today.isoformat().encode()) % count
    row = (await db.execute(query.order_by(Game.id).offset(offset).limit(1))).one()
    return {"date": today.isoformat(), "game": _item(row)}


@router.get("/collections", response_model=None)
async def collections(db: AsyncSession = Depends(get_db)) -> JsonObject:
    """Ready collections (scripts/build_collections.py): games by place and the collection indicator."""
    query, _, _ = _archive_query()
    sub = query.subquery()
    rows = (await db.execute(
        select(CollectionEntry.collection, CollectionEntry.rank, CollectionEntry.value, *sub.c)
        .join(sub, sub.c.id == CollectionEntry.game_id)
        .order_by(CollectionEntry.collection, CollectionEntry.rank)
    )).all()
    result: dict[str, list[JsonObject]] = {key: [] for key in COLLECTIONS}
    for collection, _, value, *game in rows:
        if collection in result:
            result[collection].append({**_item(game), "value": value})
    return {"collections": result}


@router.get("/bot-games", response_model=None)
async def bot_games(db: AsyncSession = Depends(get_db), viewer: User | None = Depends(optional_user)) -> list[JsonObject]:
    """
    Games of players against bots going on now (moved within live_bot_games.LIVE_TTL_S), the most recently moved first:
    the player's name and colour, the bot id (its name is in the client catalogue), the position, the last move and the
    move number. The same viewing rules as for live games between people: a child's game only for the players the child
    follows (kid_mode.hidden_kids), and nothing across a block in either direction (contact_rules.blocked_among).
    """
    rows = await live_bot_games.current()
    if not rows:
        return []
    ids = {int(row["user_id"]) for row in rows}
    names = dict((await db.execute(select(User.id, User.username).where(User.id.in_(ids)))).tuples().all())
    hidden = await kid_mode.hidden_kids(db, viewer.id if viewer else None, ids)
    if viewer is not None:
        hidden |= await contact_rules.blocked_among(db, viewer.id, ids)
    return [{"username": names[uid], "bot_id": row["bot_id"], "player_color": row["player_color"], "fen": row["fen"],
             "last_move": row["last_move"], "move_number": row["move_number"]}
            for row in rows if (uid := int(row["user_id"])) in names and uid not in hidden]
