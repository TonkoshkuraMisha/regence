"""
Every stored copy of a player's username and how the account deletion removes it (task 51.2, GDPR).

Renaming users.username to deleted_<id> is not enough: the name was copied when other rows were written, and those copies
outlive the account. account.anonymise calls ``scrub`` in the same transaction, which rewrites the old name to the
anonymous one in:
- games.pgn of every game the player played (both sides): the value of any tag pair that is the old name (White, Black
  and any other tag). The movetext is not touched: the only comments the server writes are [%clk] clock commands
  (game_state.recorded_pgn; pgn_export.build_pgn writes none), so no server-written comment carries a name, and a
  rewrite there could only break a command (a player named "clk"). The games are read in keyset batches of BATCH rows,
  and the regex work of each batch runs off the event loop (asyncio.to_thread).
- notifications.payload of every player: the keys of notifications.NAME_KEYS for the row's kind ("from", "opponent",
  "username", "host"). The player's own notifications are already erased.
- direct_messages.attachment and posts.attachment: the account keys of a game or tournament card
  (attachments.CARD_NAME_KEYS). A library card names archive players, not accounts, and is left as it is.
A value is the player's copy when it equals the old name ignoring case (names are unique case-insensitively, and never
change except by this anonymisation); a longer name that starts with it is another player and stays.

Cost: the JSON columns have no index on the name keys, so the rows are found by a JSON filter. It reads only rows created
since the player registered (minus REGISTRATION_MARGIN): notifications and posts by their created_at index, direct
messages by created_at without an index (one pass over that column). The pass runs in the daily purge, once per account.

NAME_COPIES is the registry of every column that can hold a name - a column named like a name (NAME_LIKE_COLUMN), a
pgn column and every JSON column - with how its copy is handled (Handling). What the guard tests in
tests/test_account_name_scrub.py prove, and what they do not:
- every such column is in NAME_COPIES; a REWRITTEN column is one scrub rewrites (REWRITTEN_COLUMNS), an ERASED one
  belongs to a table account.anonymise deletes from. They cannot see a name stored in a column named otherwise
  (a free-text column, a JSON key of a column marked NO_ACCOUNT_NAME by mistake).
- every notification payload built in src/ with a known kind and a key whose value comes from a username - directly,
  through a local variable, or through a payload dict held in a local variable - has that key in NAME_KEYS, and a
  notification call whose kind is not a constant may not carry a username. They do not follow values across functions
  (a helper that returns a name) or names that do not come from a `.username` attribute or a `username` variable.
- the cards built for the account kinds (game, tournament) store a name only under CARD_NAME_KEYS, and the card kinds
  without one are listed in CARD_KINDS_WITHOUT_ACCOUNT_NAMES with the reason.

What stays on purpose: free text other players wrote (posts, comments, messages); the reported words, the subject and
context of reports and the moderators' notes (moderation evidence, account.KEPT_TABLES); the note an inviter wrote on an
invite code (invites.note, the invite audit); club, team, tournament and event titles chosen by their owners; the study
room chat in Redis (study_room.ROOM_TTL_S, hours - long gone when the grace period ACCOUNT_DELETION_GRACE_DAYS ends);
the lobby challenge is dropped when the deletion is requested.
"""

from __future__ import annotations

import asyncio
import re
from collections.abc import Callable, Sequence
from datetime import datetime, timedelta
from enum import StrEnum
from typing import Any

from sqlalchemy import and_, func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from src.core.types import JsonObject
from src.models.game import Game
from src.models.social import DirectMessage, Notification, Post
from src.services.attachments import CARD_NAME_KEYS
from src.services.notifications import NAME_KEYS

# How many rows one step of the rewrite reads: a player with a long history is never loaded into memory at once.
BATCH = 500
# A row naming the player cannot be older than the account; the margin covers a clock difference between the
# application (users.created_at may be set by it) and the database's own now() of the other rows.
REGISTRATION_MARGIN = timedelta(days=1)

# Columns whose name says they may hold a person's name (or a whole game record with names); every JSON column is
# checked as well. The guard test scans the models with this pattern.
NAME_LIKE_COLUMN = re.compile(r"username|nick|_name$|^pgn$|^(white|black|owner|host|author|opponent|player|sender)$")


class Handling(StrEnum):
    """How the deletion treats a column of NAME_COPIES."""

    RENAMED = "renamed"            # the users row itself: becomes deleted_<id> in account.anonymise
    REWRITTEN = "rewritten"        # other players' rows: scrub rewrites the copy (REWRITTEN_COLUMNS)
    ERASED = "erased"              # the player's own rows: account.anonymise deletes them
    NO_ACCOUNT_NAME = "no_name"    # the column never holds an account's name


# "table.column" -> (handling, why).
NAME_COPIES: dict[str, tuple[Handling, str]] = {
    "users.username": (Handling.RENAMED, "becomes deleted_<id>"),
    "users.username_key": (Handling.RENAMED, "becomes deleted_<id>"),
    "users.username_skeleton": (Handling.RENAMED, "recomputed from the new name (User._set_skeleton)"),
    "games.pgn": (Handling.REWRITTEN, "the tags naming the player, in every game of the player"),
    "notifications.payload": (Handling.REWRITTEN, "the keys of notifications.NAME_KEYS"),
    "direct_messages.attachment": (Handling.REWRITTEN, "the account keys of a card (attachments.CARD_NAME_KEYS)"),
    "posts.attachment": (Handling.REWRITTEN, "the account keys of a card (attachments.CARD_NAME_KEYS)"),
    "imported_games.white_name": (Handling.ERASED, "the player's own imported games"),
    "imported_games.black_name": (Handling.ERASED, "the player's own imported games"),
    "imported_games.pgn": (Handling.ERASED, "the player's own imported games"),
    "import_subscriptions.username": (Handling.ERASED, "the player's own name on another site"),
    "study_materials.lesson": (Handling.ERASED, "the player's own study materials"),
    "games.personality_name": (Handling.NO_ACCOUNT_NAME, "the name of a bot persona"),
    "tournament_players.personality_name": (Handling.NO_ACCOUNT_NAME, "the name of a bot persona"),
    "games.telemetry_summary": (Handling.NO_ACCOUNT_NAME, "move-time statistics by colour (anticheat)"),
    "games.engine_match": (Handling.NO_ACCOUNT_NAME, "first-line match counts by colour (engine match, task 58.1)"),
    "library_games.white": (Handling.NO_ACCOUNT_NAME, "site content from PGN files: archive players"),
    "library_games.black": (Handling.NO_ACCOUNT_NAME, "site content from PGN files: archive players"),
    "library_annotations.body": (Handling.NO_ACCOUNT_NAME, "evaluations and coach.* comment codes"),
    "club_assignments.items": (Handling.NO_ACCOUNT_NAME, "homework references {kind, id} (club_rules.items)"),
    "guess_positions.lines": (Handling.NO_ACCOUNT_NAME, "engine lines [uci, cp] of a position"),
    "guess_positions.themes": (Handling.NO_ACCOUNT_NAME, "theme codes of a position"),
    "puzzle_theme_stats.showcase": (Handling.NO_ACCOUNT_NAME, "puzzle ids of a theme's showcase (puzzle_stats.py)"),
}

# A PGN tag pair, e.g. [White "anna"]: any spacing and a value with escaped quotes or backslashes (an imported or
# hand-made record is not always written the way the server writes it).
_TAG = re.compile(r'^([ \t]*\[\w+\s+")((?:[^"\\\n]|\\.)*)("\s*\])', re.MULTILINE)
_ESCAPED = re.compile(r"\\(.)")


def _unescape(value: str) -> str:
    return _ESCAPED.sub(r"\1", value)


def _escape(value: str) -> str:
    return value.replace("\\", "\\\\").replace('"', '\\"')


def same_name(value: Any, name: str) -> bool:
    """Whether a stored value is the given account name: names are unique ignoring case."""
    return isinstance(value, str) and value.casefold() == name.casefold()


def rename_in_pgn(pgn: str, old: str, new: str) -> str:
    """
    The PGN with the value of every tag pair that is the old name (ignoring case) set to the new one; the movetext stays
    as it is (see the module description). A PGN without such a tag is returned as is.
    """
    escaped_new = _escape(new)

    def tag(match: re.Match[str]) -> str:
        if not same_name(_unescape(match.group(2)), old):
            return match.group(0)
        return f"{match.group(1)}{escaped_new}{match.group(3)}"

    return _TAG.sub(tag, pgn)


def rename_in_payload(kind: str, payload: JsonObject, old: str, new: str) -> JsonObject:
    """A notification payload with its name keys (notifications.NAME_KEYS) that hold the old name set to the new one."""
    keys = [key for key in NAME_KEYS.get(kind, ()) if same_name(payload.get(key), old)]
    return {**payload, **dict.fromkeys(keys, new)} if keys else payload


def rename_in_card(card: JsonObject, old: str, new: str) -> JsonObject:
    """A stored attachment card with its account name keys (attachments.CARD_NAME_KEYS) that hold the old name renamed."""
    keys = [key for key in CARD_NAME_KEYS.get(str(card.get("kind")), ()) if same_name(card.get(key), old)]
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


def _named(column: Any, key: str, old: str) -> Any:
    """SQL: the JSON key holds the old name, ignoring case (lower() - ASCII on SQLite, full on PostgreSQL)."""
    return func.lower(column[key].as_string()) == old.lower()


def _payload_match(old: str) -> Any:
    return or_(*(and_(Notification.kind == kind, _named(Notification.payload, key, old))
                 for kind, keys in NAME_KEYS.items() for key in keys))


def _card_match(model: Any) -> Callable[[str], Any]:
    return lambda old: or_(*(and_(model.attachment["kind"].as_string() == kind, _named(model.attachment, key, old))
                             for kind, keys in CARD_NAME_KEYS.items() for key in keys))


# The JSON copies scrub rewrites: (model, column, the SQL filter of rows holding the old name, the rename of one row).
JSON_TARGETS: tuple[tuple[Any, Any, Callable[[str], Any], Callable[[Any, str, str], JsonObject]], ...] = (
    (Notification, Notification.payload, _payload_match,
     lambda row, old, new: rename_in_payload(row.kind, row.payload or {}, old, new)),
    (Post, Post.attachment, _card_match(Post), lambda row, old, new: rename_in_card(row.attachment or {}, old, new)),
    (DirectMessage, DirectMessage.attachment, _card_match(DirectMessage),
     lambda row, old, new: rename_in_card(row.attachment or {}, old, new)),
)
# Every column scrub rewrites; the guard test checks that the REWRITTEN entries of NAME_COPIES are exactly these.
REWRITTEN_COLUMNS = frozenset({"games.pgn", *(f"{model.__tablename__}.{column.key}"
                                              for model, column, _, _ in JSON_TARGETS)})


async def _rename_in_json(db: AsyncSession, target: tuple[Any, ...], old: str, new: str,
                          since: datetime | None) -> int:
    """
    Rewrites one JSON target on the rows its filter selects, created since `since` (all rows when None), BATCH rows at a
    time (keyset by id). Returns how many rows changed. With `since` the keyset starts at the first row created since
    then (found through the created_at index): the walk by id used to begin at the table's first row and read every
    older message too, and on a large table the query hit the statement timeout (task 39.72).
    """
    model, column, match, rename = target
    conditions = [match(old)]
    changed, last_id = 0, 0
    if since is not None:
        conditions.append(model.created_at >= since)
        first = await db.scalar(select(func.min(model.id)).where(model.created_at >= since))
        if first is None:
            return 0
        last_id = first - 1
    while True:
        rows = (await db.execute(select(model).where(*conditions, model.id > last_id).order_by(model.id).limit(BATCH))
                ).scalars().all()
        if not rows:
            return changed
        last_id = rows[-1].id
        for row in rows:
            value = rename(row, old, new)
            if value != getattr(row, column.key):
                setattr(row, column.key, value)  # a new dict: the JSON column sees the change
                changed += 1
        await db.flush()


async def scrub(db: AsyncSession, user_id: int, old: str, new: str, registered_at: datetime | None = None) -> int:
    """
    Replaces every stored copy of the old name of an anonymised account with its new name (the module description); the
    caller commits, so a failure leaves nothing half-renamed. registered_at - when the account was created: older rows
    cannot name it and are not read. Returns how many rows changed; a second run changes none.
    """
    if same_name(new, old):
        return 0
    since = registered_at - REGISTRATION_MARGIN if registered_at is not None else None
    changed = await _rename_in_games(db, user_id, old, new)
    for target in JSON_TARGETS:
        changed += await _rename_in_json(db, target, old, new, since)
    return changed
