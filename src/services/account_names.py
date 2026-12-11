"""
Every stored copy of a player's username and how the account deletion removes it (task 51.2, GDPR).

Renaming users.username to deleted_<id> is not enough: the name was copied when other rows were written, and those copies
outlive the account. account.anonymise calls ``scrub`` in the same transaction, which rewrites the old name to the
anonymous one in:
- games.pgn of every game the player played (both sides): the value of any tag pair that is exactly the old name
  (White, Black and any other tag) and the old name as a whole word inside comments ({...} and ; lines). The games are
  read in keyset batches of BATCH rows, and the regex work of each batch runs off the event loop (asyncio.to_thread).
- notifications.payload of every player: the keys of notifications.NAME_KEYS for the row's kind ("from", "opponent",
  "username", "host"), only when the value is exactly the old name. The player's own notifications are already erased.
- direct_messages.attachment and posts.attachment of every player: the account name keys of a game or tournament card
  (attachments.CARD_NAME_KEYS). A library card names archive players, not accounts, and is left as it is.
Usernames never change except by this anonymisation, so a value equal to the old name is this account's copy (a longer
name that starts with it is another player and stays).

NAME_COPIES is the registry of every column that can hold a name - a column named like a name, a pgn column and every
JSON column - with how its copy is handled; the guard test tests/test_account_name_scrub.py fails on a column that is
not in it, and the same test fails when a notification payload key is filled from a username without being listed in
notifications.NAME_KEYS. Free text other players wrote (a post, a message, a report) is their words and is not
rewritten. Copies outside the database: the study rooms in Redis (study_room.ROOM_TTL_S, hours) expire long before the
grace period ends (ACCOUNT_DELETION_GRACE_DAYS), and the lobby challenge is dropped when the deletion is requested.
"""

from __future__ import annotations

import asyncio
import re
from collections.abc import Sequence
from typing import Any

from sqlalchemy import and_, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from src.core.types import JsonObject
from src.models.game import Game
from src.models.social import DirectMessage, Notification, Post
from src.services.attachments import CARD_NAME_KEYS
from src.services.notifications import NAME_KEYS

# How many rows one step of the rewrite reads: a player with a long history is never loaded into memory at once.
BATCH = 500

# Columns whose name says they may hold a person's name (or a whole game record with names); every JSON column is
# checked as well. The guard test scans the models with this pattern.
NAME_LIKE_COLUMN = re.compile(r"username|nick|_name$|^pgn$|^(white|black|owner|host|author|opponent|player|sender)$")

# "table.column" -> how the deletion handles the copy of the player's name it may hold.
NAME_COPIES: dict[str, str] = {
    "users.username": "becomes deleted_<id> (account.anonymise)",
    "users.username_key": "becomes deleted_<id> (account.anonymise)",
    "users.username_skeleton": "recomputed from the new name (User._set_skeleton)",
    "games.pgn": "tags and comments naming the player are rewritten in every game of the player (scrub)",
    "games.personality_name": "the name of a bot persona, not of a player",
    "games.telemetry_summary": "move-time statistics by colour (anticheat.telemetry_summary), no name",
    "tournament_players.personality_name": "the name of a bot persona, not of a player",
    "imported_games.white_name": "the player's own imported games, erased (account.PERSONAL_TABLES)",
    "imported_games.black_name": "the player's own imported games, erased (account.PERSONAL_TABLES)",
    "imported_games.pgn": "the player's own imported games, erased (account.PERSONAL_TABLES)",
    "import_subscriptions.username": "the player's own name on another site, erased (account.PERSONAL_TABLES)",
    "notifications.payload": "the keys of notifications.NAME_KEYS are rewritten in everyone's notifications (scrub)",
    "direct_messages.attachment": "the account keys of a card (attachments.CARD_NAME_KEYS) are rewritten (scrub)",
    "posts.attachment": "the account keys of a card (attachments.CARD_NAME_KEYS) are rewritten (scrub)",
    "library_games.white": "site content imported from PGN files by the curators: archive players, not accounts",
    "library_games.black": "site content imported from PGN files by the curators: archive players, not accounts",
    "library_annotations.body": "site content: evaluations and coach.* comment codes, no player name",
    "study_materials.lesson": "the player's own study materials, erased (account.PERSONAL_TABLES)",
    "club_assignments.items": "homework references {kind, id} (club_rules.items), no name",
    "guess_positions.lines": "engine lines [uci, cp] of a position, no name",
    "guess_positions.themes": "theme codes of a position, no name",
}

# A PGN tag pair, e.g. [White "anna"]: any spacing and a value with escaped quotes or backslashes (an imported or
# hand-made record is not always written the way the server writes it).
_TAG = re.compile(r'^([ \t]*\[\w+\s+")((?:[^"\\\n]|\\.)*)("\s*\])', re.MULTILINE)
# A comment of the movetext: {...} or a rest-of-line comment after ";".
_COMMENT = re.compile(r"\{[^}]*\}|;[^\n]*")
_ESCAPED = re.compile(r"\\(.)")


def _unescape(value: str) -> str:
    return _ESCAPED.sub(r"\1", value)


def _escape(value: str) -> str:
    return value.replace("\\", "\\\\").replace('"', '\\"')


def rename_in_pgn(pgn: str, old: str, new: str) -> str:
    """
    The PGN with the old name replaced by the new one: the value of every tag pair that is exactly the old name, and the
    old name as a whole word (not a part of a longer name) inside comments. A PGN without the name is returned as is.
    """
    if old not in _unescape(pgn):
        return pgn
    escaped_new = _escape(new)

    def tag(match: re.Match[str]) -> str:
        if _unescape(match.group(2)) != old:
            return match.group(0)
        return f"{match.group(1)}{escaped_new}{match.group(3)}"

    word = re.compile(rf"(?<![\w-]){re.escape(old)}(?![\w-])")
    renamed = _TAG.sub(tag, pgn)
    return _COMMENT.sub(lambda match: word.sub(lambda _: new, match.group(0)), renamed)


def rename_in_payload(kind: str, payload: JsonObject, old: str, new: str) -> JsonObject:
    """A notification payload with its name keys (notifications.NAME_KEYS) that hold the old name set to the new one."""
    keys = [key for key in NAME_KEYS.get(kind, ()) if payload.get(key) == old]
    return {**payload, **dict.fromkeys(keys, new)} if keys else payload


def rename_in_card(card: JsonObject, old: str, new: str) -> JsonObject:
    """A stored attachment card with its account name keys (attachments.CARD_NAME_KEYS) that hold the old name renamed."""
    keys = [key for key in CARD_NAME_KEYS.get(str(card.get("kind")), ()) if card.get(key) == old]
    return {**card, **dict.fromkeys(keys, new)} if keys else card


def _renamed_pgns(rows: Sequence[Any], old: str, new: str) -> list[JsonObject]:
    """The {id, pgn} updates of a batch of (id, pgn) rows - only the records that change. CPU work: run in a thread."""
    out: list[JsonObject] = []
    for row in rows:
        renamed = rename_in_pgn(row.pgn, old, new)
        if renamed != row.pgn:
            out.append({"id": row.id, "pgn": renamed})
    return out


async def _rename_in_games(db: AsyncSession, user_id: int, old: str, new: str) -> int:
    """Rewrites games.pgn of every game of the player, BATCH rows at a time (keyset by id); returns how many changed."""
    changed, last_id = 0, 0
    while True:
        rows = (await db.execute(
            select(Game.id, Game.pgn)
            .where(or_(Game.white_player_id == user_id, Game.black_player_id == user_id),
                   Game.pgn.is_not(None), Game.id > last_id)
            .order_by(Game.id).limit(BATCH)
        )).all()
        if not rows:
            return changed
        last_id = rows[-1].id
        updates = await asyncio.to_thread(_renamed_pgns, rows, old, new)
        if updates:
            await db.execute(update(Game), updates)
            changed += len(updates)


async def _rename_in_json(db: AsyncSession, model: Any, column: Any, match: Any, rename: Any) -> int:
    """
    Rewrites a JSON column on the rows that `match` selects (the old name under one of the name keys), BATCH rows at a
    time (keyset by id); rename(row) gives the new value. Returns how many rows changed.
    """
    changed, last_id = 0, 0
    while True:
        rows = (await db.execute(select(model).where(match, model.id > last_id).order_by(model.id).limit(BATCH))
                ).scalars().all()
        if not rows:
            return changed
        last_id = rows[-1].id
        for row in rows:
            value = rename(row)
            if value != getattr(row, column.key):
                setattr(row, column.key, value)  # a new dict: the JSON column sees the change
                changed += 1
        await db.flush()


async def scrub(db: AsyncSession, user_id: int, old: str, new: str) -> int:
    """
    Replaces every stored copy of the old name of an anonymised account with its new name (the module description); the
    caller commits. Returns how many rows changed.
    """
    if old == new:
        return 0
    changed = await _rename_in_games(db, user_id, old, new)
    named = or_(*(and_(Notification.kind == kind, Notification.payload[key].as_string() == old)
                  for kind, keys in NAME_KEYS.items() for key in keys))
    changed += await _rename_in_json(db, Notification, Notification.payload, named,
                                     lambda n: rename_in_payload(n.kind, n.payload or {}, old, new))
    for model in (Post, DirectMessage):
        carded = or_(*(and_(model.attachment["kind"].as_string() == kind, model.attachment[key].as_string() == old)
                       for kind, keys in CARD_NAME_KEYS.items() for key in keys))
        changed += await _rename_in_json(db, model, model.attachment, carded,
                                         lambda row: rename_in_card(row.attachment or {}, old, new))
    return changed
