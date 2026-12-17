"""
The marks next to a player's name (owner request 01.12.2026): the sponsor badge, today's tournament cup and, for a bot,
the robot mark (task 41.36).

* sponsor - the player supported the project (src/services/sponsors.py, users.sponsor_since);
* podium - the best prize place (1, 2 or 3) the player took in a tournament that ended within the last PODIUM_WINDOW,
  or None. Two sources count: the podiums of arenas and Swiss events with live players (arena_awards,
  src/services/arena_awards.py) and the places of a player's tournaments against the masters - their own, career and
  Time Machine tournaments (tournament_players.place of a finished tournament the player did not withdraw from). Among
  all of them the highest achievement is shown: the smallest place. The client draws a gold, silver or bronze cup after
  the name (components/PlayerMarks.tsx).

Default decisions (owner's instruction of 29.11: where a choice is needed, take the most likely value and write it down):
"today" is the last 24 hours rather than a calendar day, so it means the same in every time zone; every tournament
counts, live or against the masters.

One batch of queries serves a whole list of players (a leaderboard, a feed page, search results): of_users. The game
payloads (match_found, spectating, my-active) carry the marks of both players: pair - with, for the game's category,
whether each rating is still provisional (rating.is_provisional; the bar shows "?" after it, task 46.6).
"""

from __future__ import annotations

from collections.abc import Iterable
from datetime import UTC, datetime, timedelta

from sqlalchemy import Integer, cast, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from src.models.arena import ArenaAward
from src.models.tournament import Tournament, TournamentPlayer
from src.models.user import RatingCategory, User
from src.services import sponsors
from src.services.rating import is_provisional

# How long a tournament cup stays next to the name after the tournament ended: "today" (see the module description).
PODIUM_WINDOW = timedelta(hours=24)
# The places that earn a cup.
PRIZE_PLACES = 3


async def best_places(db: AsyncSession, user_ids: Iterable[int], now: datetime | None = None) -> dict[int, int]:
    """The best prize place of each player within PODIUM_WINDOW, only for players who have one."""
    ids = {uid for uid in user_ids if uid is not None}
    if not ids:
        return {}
    since = (now or datetime.now(UTC)) - PODIUM_WINDOW
    arena_rows = (await db.execute(
        select(ArenaAward.user_id, func.min(cast(ArenaAward.place, Integer)))
        .where(ArenaAward.user_id.in_(ids), ArenaAward.created_at >= since)
        .group_by(ArenaAward.user_id)
    )).all()
    master_rows = (await db.execute(
        select(TournamentPlayer.user_id, func.min(TournamentPlayer.place))
        .join(Tournament, Tournament.id == TournamentPlayer.tournament_id)
        .where(TournamentPlayer.user_id.in_(ids), TournamentPlayer.kind == "user",
               TournamentPlayer.place.is_not(None), TournamentPlayer.place <= PRIZE_PLACES,
               Tournament.status == "finished", Tournament.withdrawn_at.is_(None), Tournament.finished_at >= since)
        .group_by(TournamentPlayer.user_id)
    )).all()
    best: dict[int, int] = {}
    for rows in (arena_rows, master_rows):
        for user_id, place in rows:
            if user_id is not None and place is not None:
                best[int(user_id)] = min(int(place), best.get(int(user_id), PRIZE_PLACES + 1))
    return best


def marks(user: User | None, places: dict[int, int]) -> dict[str, bool | int | None]:
    """
    The marks of one player for a payload, from the places fetched by best_places; bot - the player is a bot (a house bot
    in an arena, task 41.36): the client shows a robot mark, so a bot is never taken for a person.
    """
    return {"sponsor": sponsors.badge(user), "podium": places.get(user.id) if user is not None else None,
            "bot": bool(user is not None and user.is_bot)}


async def of_users(db: AsyncSession, users: Iterable[User | None]) -> dict[int, dict[str, bool | int | None]]:
    """The marks of every player in the list, keyed by user id (one query per source for the whole list)."""
    present = [u for u in users if u is not None]
    places = await best_places(db, (u.id for u in present))
    return {u.id: marks(u, places) for u in present}


async def of_user(db: AsyncSession, user: User | None) -> dict[str, bool | int | None]:
    """The marks of one player (a profile, a conversation)."""
    if user is None:
        return {"sponsor": False, "podium": None}
    return (await of_users(db, [user]))[user.id]


async def pair(db: AsyncSession, white: User | None, black: User | None,
               category: RatingCategory) -> dict[str, bool | int | None]:
    """The marks of both players of a game: white_/black_ sponsor, podium, bot and provisional (in the game's category)."""
    found = await of_users(db, [white, black])
    out: dict[str, bool | int | None] = {}
    for color, user in (("white", white), ("black", black)):
        mark = found.get(user.id) if user is not None else None
        out[f"{color}_sponsor"] = bool(mark and mark["sponsor"])
        out[f"{color}_podium"] = mark["podium"] if mark else None
        out[f"{color}_bot"] = bool(mark and mark["bot"])
        out[f"{color}_provisional"] = user is not None and is_provisional(user, category)
    return out
