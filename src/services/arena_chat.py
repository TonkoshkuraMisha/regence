"""
The tournament chat: one shared conversation of an arena's participants (owner request of 13.12.2026), shown on the arena
page under the standings. One chat per tournament - every numbered division of an arena talks in its root's chat.

Rules (the route src/api/arenas.py checks who may write and what; this module stores and reads):
- a line is free text, spaces collapsed, at most MAX_TEXT characters; an empty one is refused (arena_chat_empty);
- the last KEEP lines are kept, for TTL_S after the last one - long enough to report a line during or after the
  tournament, short enough not to become an archive. Account erasure: a closed account writes nothing more, and its lines
  are gone TTL_S after the chat's last message, before the deletion grace period ends (config.py,
  ACCOUNT_DELETION_MIN_GRACE_DAYS);
- every line's id is its Redis stream entry id ("ms-seq"), given by XADD at the moment the line is stored. Ids grow in
  the order lines land, so a page asks only for what is newer than the last id it has (since) and can never miss a line
  that landed late - which a separate counter written before the line would allow. XADD and the stream's lifetime go in
  one MULTI, so the stream never exists without its TTL.

Storage: Redis stream arena_chat:{root_id}, one field "line" with JSON {from_id, from, text, at}. Reads are best effort
(Redis down - an empty chat and a warning, the page still works); a write with Redis down is refused
(arena_chat_unavailable), so the writer knows the line did not go out. A report on a line is checked against the stored
copy (said, moderation.report), so an invented insult cannot pass for a player's words.
"""

from __future__ import annotations

import json
import logging
import time

from src.core.errors import DomainError
from src.core.types import JsonObject
from src.db import redis as redis_module

logger = logging.getLogger(__name__)

# How many latest lines of a tournament's chat are kept and shown.
KEEP = 100
# How long the chat lives after its last line: two days to file a report after the tournament.
TTL_S = 2 * 24 * 60 * 60
# The longest line, characters (the same as a study room line).
MAX_TEXT = 300
# The form of a line id (a stream entry id), as the client sends it back in `since`.
LINE_ID_PATTERN = r"^\d{1,20}-\d{1,20}$"


def _key(root_id: int) -> str:
    return f"arena_chat:{root_id}"


def clean(text: str) -> str:
    """The line as it is stored: inner spaces collapsed, cut to MAX_TEXT; refuses an empty one."""
    line = " ".join(text.split())[:MAX_TEXT]
    if not line:
        raise DomainError("arena_chat_empty")
    return line


async def post(root_id: int, user_id: int, username: str, text: str, now: float | None = None) -> JsonObject:
    """
    Store a line in the tournament's chat and return it with its id. The caller has checked the writer (a participant,
    not a child, not chat-banned) and the text (civility). Redis down - arena_chat_unavailable: the line did not go out.
    """
    record: JsonObject = {"from_id": user_id, "from": username, "text": clean(text),
                          "at": now if now is not None else time.time()}
    try:
        async with redis_module.redis_client.pipeline(transaction=True) as pipe:
            pipe.xadd(_key(root_id), {"line": json.dumps(record, ensure_ascii=False)}, maxlen=KEEP, approximate=False)
            pipe.expire(_key(root_id), TTL_S)
            replies = await pipe.execute()
    except Exception as exc:  # Redis down or timing out: the writer is told the line did not go out
        logger.warning("Arena chat line not stored for arena %s", root_id, exc_info=True)
        raise DomainError("arena_chat_unavailable") from exc
    return {"id": str(replies[0]), **record}


async def lines(root_id: int, since: str | None = None) -> list[JsonObject]:
    """The kept lines newer than the line id `since` (all without it), oldest first; Redis unavailable - none."""
    try:
        entries = await redis_module.redis_client.xrange(_key(root_id), min=f"({since}" if since else "-", max="+")
    except Exception:  # Redis down or timing out: the page shows no chat instead of failing
        logger.warning("Arena chat unavailable for arena %s", root_id, exc_info=True)
        return []
    found: list[JsonObject] = []
    for entry_id, fields in entries:
        try:
            found.append({"id": str(entry_id), **json.loads(fields["line"])})
        except (KeyError, TypeError, ValueError):  # a damaged entry is skipped: the rest of the chat still shows
            logger.warning("Damaged arena chat entry %s in arena %s skipped", entry_id, root_id)
    return found


async def said(root_id: int, user_id: int, text: str) -> bool:
    """Whether this player wrote exactly this text (spaces collapsed, as post stores it) in the tournament's chat."""
    wanted = " ".join(text.split())
    if not wanted:
        return False
    return any(line.get("from_id") == user_id and line.get("text") == wanted for line in await lines(root_id))
