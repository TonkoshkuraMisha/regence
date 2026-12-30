# --- FILE: src/services/attachments.py ---
"""
Player attachment cards (tasks 30.1 and 30.2): a game, position, puzzle, lesson, tournament, library game — in direct
messages and the feed; one's own achievement — only in the feed. The server validates the reference and snapshots the data at
send time (names,
result, puzzle rating); captions in both languages are built by the client — there are no UI strings here.

A library game is attached only if it lies in a public collection: materials with restricted visibility
(one's own private ones, internal ones) do not go out, even if the author can see them.

What is checked per kind: game, puzzle, tournament and library game — a record with such an id exists in the database (games,
puzzles, tournaments, library_games); position — the FEN is readable and the position is possible; achievement — unlocked for
the author
(user_achievements); lesson — only the identifier format: lessons live in client files, the server does not store them.
A record number above the database's integer range is attachment_invalid (public_ids.MAX_NUMERIC_ID).

Kid mode (task 45.1, src/services/kid_mode.py): a card is shown to readers the author does not choose (a feed post is
public), so a game or tournament card never stores a child's name - the side is null with <side>_hidden (owner_hidden for
a tournament), and the client shows "Hidden player"; a child's game in progress is attachment_invalid for an author it is
hidden from (kid_mode.live_game_hidden), as for an unknown game. A card stored earlier, or before its player turned kid
mode on, still carries the name: hide_children applies kid_mode.hidden_kids for each reader when the cards are shown.
The account names a card snapshots are under CARD_NAME_KEYS; an account deletion rewrites them in every stored card
(src/services/account_names.py, task 51.2).
Callers: src/services/direct_messages.py (kinds MESSAGE_KINDS) and src/services/feed.py (POST_KINDS).
"""

import re
from collections.abc import Sequence

import chess
from sqlalchemy import exists, select
from sqlalchemy.ext.asyncio import AsyncSession

from src.core.errors import DomainError
from src.core.public_ids import MAX_NUMERIC_ID, PUBLIC_ID_RE, numeric_id
from src.core.types import JsonObject
from src.models.achievement import UserAchievement
from src.models.game import Game
from src.models.library import LibraryCollection, LibraryGame, LibraryGameCollection
from src.models.puzzle import Puzzle
from src.models.tournament import Tournament
from src.models.user import User
from src.services import kid_mode

# Card kinds that can be attached to a direct message, and to a feed post (which also allows one's own achievement).
MESSAGE_KINDS = ("game", "position", "puzzle", "lesson", "tournament", "library")
POST_KINDS = (*MESSAGE_KINDS, "achievement")
# The card keys that snapshot an account's username, per kind (task 51.2, GDPR): when that account is anonymised,
# account_names.scrub rewrites them in the stored cards of everyone's posts and messages.
CARD_NAME_KEYS: dict[str, tuple[str, ...]] = {"game": ("white", "black"), "tournament": ("owner",)}
# The other card kinds, with why they hold no account's name (a guard test checks the two maps cover POST_KINDS).
CARD_KINDS_WITHOUT_ACCOUNT_NAMES: dict[str, str] = {
    "position": "a FEN only", "puzzle": "the position and its rating", "lesson": "a lesson identifier",
    "library": "the players of an archive game from the library's PGN files, not accounts",
    "achievement": "the author's own achievement code and date; the author's posts go with the account",
}
# Valid format of a lesson identifier and an achievement code (checked before touching the database).
LESSON_ID = re.compile(r"^[A-Za-z0-9_.:-]{1,64}$")
ACHIEVEMENT_CODE = re.compile(r"^[a-z0-9_]{1,32}$")


def clean_text(text: str | None, limit: int) -> str:
    """
    Trims the edges and extra blank lines; line breaks inside are kept. Several blank lines in a row become one,
    trailing spaces on lines are removed, the result is cut to limit characters.
    """
    lines = [line.rstrip() for line in (text or "").strip().splitlines()]
    out: list[str] = []
    for line in lines:
        if line or (out and out[-1]):
            out.append(line)
    return "\n".join(out)[:limit]


async def _usernames(db: AsyncSession, ids: set[int]) -> dict[int, str]:
    if not ids:
        return {}
    rows = await db.execute(select(User.id, User.username).where(User.id.in_(ids)))
    return {uid: name for uid, name in rows.all()}


def _invalid() -> DomainError:
    return DomainError("attachment_invalid")


async def _numeric(db: AsyncSession, kind: str, key: int, author: User) -> JsonObject:
    """
    Card for kinds with a record id: a game (player names, result, status), a puzzle (position and rating),
    a library game (only from a public collection) and a tournament with bots (format, size, status, owner). No record,
    a number beyond the integer range, or a child's game in progress hidden from the author — attachment_invalid. A
    child's name is never stored (module docstring).
    """
    if key > MAX_NUMERIC_ID:
        raise _invalid()
    if kind == "game":
        game = await db.get(Game, key)
        if game is None or await kid_mode.live_game_hidden(db, author.id, game):
            raise _invalid()
        sides = {"white": game.white_player_id, "black": game.black_player_id}
        names = await _usernames(db, set(sides.values()))
        kids = await kid_mode.kid_ids(db, sides.values())
        card: JsonObject = {"kind": kind, "ref": str(game.id), "public_id": game.public_id, "result": game.result,
                            "status": game.status.value if hasattr(game.status, "value") else str(game.status)}
        for side, user_id in sides.items():
            card[side] = None if user_id in kids else names.get(user_id)
            card[f"{side}_hidden"] = user_id in kids
        return card
    if kind == "puzzle":
        puzzle = await db.get(Puzzle, key)
        if puzzle is None:
            raise _invalid()
        return {"kind": kind, "ref": str(puzzle.id), "fen": puzzle.fen, "rating": puzzle.rating}
    if kind == "library":
        public = exists().where(LibraryGameCollection.game_id == LibraryGame.id,
                                LibraryGameCollection.collection_id == LibraryCollection.id,
                                LibraryCollection.visibility == "public")
        item = await db.scalar(select(LibraryGame).where(LibraryGame.id == key, public))
        if item is None:
            raise _invalid()
        return {"kind": kind, "ref": str(item.id), "white": item.white, "black": item.black,
                "result": item.result, "year": item.year, "event": item.event}
    tournament = await db.get(Tournament, key)
    if tournament is None:
        raise _invalid()
    owner_hidden = bool(await kid_mode.kid_ids(db, [tournament.owner_id]))
    owner = None if owner_hidden else (await _usernames(db, {tournament.owner_id})).get(tournament.owner_id)
    return {"kind": kind, "ref": str(tournament.id), "format": tournament.format, "size": tournament.size,
            "status": tournament.status, "owner": owner, "owner_hidden": owner_hidden, "event_key": tournament.event_key,
            "career_stage": tournament.career_stage}


async def build_attachment(db: AsyncSession, kind: str, ref: str, *, author: User,
                           kinds: tuple[str, ...] = MESSAGE_KINDS) -> JsonObject:
    """
    Validates the reference and snapshots the card. Error — attachment_invalid. kind is the card kind (must be in kinds),
    ref is a record id, a position FEN, a lesson identifier or an achievement code (at most 100 characters); author is needed
    only for an achievement: only one's own can be attached. Returns a dict with "kind", "ref" and a data snapshot — it
    is stored together with the message and is not updated later.
    """
    ref = (ref or "").strip()
    if kind not in kinds or not ref or len(ref) > 100:
        raise _invalid()
    if kind == "game" and PUBLIC_ID_RE.match(ref):
        # A new game link carries the random public id (task 35.14b): the card keeps the record id as before.
        game_id = await db.scalar(select(Game.id).where(Game.public_id == ref))
        if game_id is None:
            raise _invalid()
        return await _numeric(db, kind, game_id, author)
    if kind in ("game", "puzzle", "tournament", "library"):
        key = numeric_id(ref)  # ASCII digits only: int() of "²" raised (task 39.235)
        if key is None:
            raise _invalid()
        return await _numeric(db, kind, key, author)
    if kind == "position":
        try:
            board = chess.Board(ref)
        except ValueError:
            raise _invalid() from None
        if not board.is_valid():
            raise _invalid()
        return {"kind": kind, "ref": board.fen()}
    if kind == "achievement":
        earned = await db.scalar(select(UserAchievement.earned_at).where(
            UserAchievement.user_id == author.id, UserAchievement.code == ref)) if ACHIEVEMENT_CODE.match(ref) else None
        if earned is None:
            raise _invalid()
        return {"kind": kind, "ref": ref, "earned_at": earned.isoformat()}
    if not LESSON_ID.match(ref):
        raise _invalid()
    return {"kind": kind, "ref": ref}


def _record_id(card: JsonObject | None, kind: str) -> int | None:
    """The record number of a stored card of this kind, or None (another kind, or a reference that is no number)."""
    if not card or card.get("kind") != kind:
        return None
    return numeric_id(card.get("ref", ""))


async def hide_children(db: AsyncSession, viewer_id: int | None,
                        cards: Sequence[JsonObject | None]) -> list[JsonObject | None]:
    """
    The stored cards as this reader may see them (task 45.1): in a game card, a side that is a child hidden from the
    reader (kid_mode.hidden_kids) becomes null with <side>_hidden, unless the reader played that game; in a tournament
    card, such a child owner becomes null with owner_hidden. Needed for cards stored before the rule and for players who
    turned kid mode on later. One query per kind and one hidden_kids call for a whole page; the stored cards are not
    changed. Returns the cards in the same order.
    """
    game_ids = {i for i in (_record_id(card, "game") for card in cards) if i is not None}
    tournament_ids = {i for i in (_record_id(card, "tournament") for card in cards) if i is not None}
    players: dict[int, tuple[int, int]] = {}
    if game_ids:
        rows = await db.execute(select(Game.id, Game.white_player_id, Game.black_player_id).where(Game.id.in_(game_ids)))
        players = {game_id: (white, black) for game_id, white, black in rows.tuples().all()}
    owners: dict[int, int] = {}
    if tournament_ids:
        rows_t = await db.execute(select(Tournament.id, Tournament.owner_id).where(Tournament.id.in_(tournament_ids)))
        owners = dict(rows_t.tuples().all())
    hidden = await kid_mode.hidden_kids(db, viewer_id, {uid for pair in players.values() for uid in pair}
                                        | set(owners.values()))
    if not hidden:
        return list(cards)
    shown: list[JsonObject | None] = []
    for card in cards:
        game_id, tournament_id = _record_id(card, "game"), _record_id(card, "tournament")
        if card is not None and game_id is not None and game_id in players and viewer_id not in players[game_id]:
            white, black = players[game_id]
            for side, user_id in (("white", white), ("black", black)):
                if user_id in hidden:
                    card = {**card, side: None, f"{side}_hidden": True}
        elif card is not None and tournament_id is not None and owners.get(tournament_id) in hidden:
            card = {**card, "owner": None, "owner_hidden": True}
        shown.append(card)
    return shown
