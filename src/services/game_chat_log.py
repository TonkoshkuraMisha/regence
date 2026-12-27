"""
The server's short-lived copy of a game's chat (cold audit 03.12.2026, task 39.14; the players' history, task 44.8).

Two uses:
- reports: the game chat is not stored in the database, and a report on a chat message carries the text the reporter
  typed. A moderator then saw an invented insult as the opponent's words and could ban an innocent player. Every
  free-text message the server relays is kept here, so a report is checked against what the reported player really
  wrote (said; moderation.report sets reports.message_verified);
- the players' history (owner report of 08.12.2026): the chat lived only in the page's memory, so a reload or a lost
  connection in the middle of a game wiped the whole dialogue. A player who opens the game again gets the messages so
  far (history, the chat_history action) - free text and quick phrases (stored as their code, text empty).

Storage: Redis list game_chat:{game_id} of JSON {sender_id, sender, text, preset?, timestamp}, the last KEEP messages, for
TTL_S after the last one - long enough to report during or after the game, short enough not to become a chat archive.
Called by the chat_message and chat_history actions (src/api/websockets.py). Best effort on every path (task 39.58): with
Redis down a message is relayed without its copy, a report is marked unverified and a reopened game shows no history -
never an error. Account erasure: a closed account writes nothing more (its sockets are closed), and the copy is gone
TTL_S after its last message, before the deletion grace period ends (the setting cannot be shorter: config.py,
ACCOUNT_DELETION_MIN_GRACE_DAYS) - so the anonymisation finds nothing of the player here.

Bounded (task 39.216, Redis key audit 27.12): a game's chat is open while it runs and for POST_GAME_CHAT_MS after its end
(chat_open) - a player could otherwise write into any of their old games, each bringing back a copy for TTL_S.
"""

from __future__ import annotations

import json
import logging

from src.core.types import JsonObject
from src.db import redis as redis_module

logger = logging.getLogger(__name__)

# How many latest messages of a game are kept for the check (a game chat is short; 140 characters each).
KEEP = 100
# How long the copy lives after the game's last message: two days to file a report.
TTL_S = 2 * 24 * 60 * 60
# How long after its end a game's chat stays open (the "good game" and the rematch talk), task 39.216.
POST_GAME_CHAT_MS = 30 * 60 * 1000


def chat_open(state: JsonObject, now_ms: int) -> bool:
    """
    Whether the game's chat takes messages (task 39.216): while the game runs, and for POST_GAME_CHAT_MS after its end
    (the state's ended_at; a state restored from the database takes it from finished_at). Without an end time it is closed.
    """
    if state.get("status") == "in_progress":
        return True
    ended_at = int(state.get("ended_at") or 0)
    return ended_at > 0 and now_ms - ended_at <= POST_GAME_CHAT_MS


def _key(game_id: int | str) -> str:
    return f"game_chat:{game_id}"


async def remember(game_id: int | str, sender_id: int, text: str, *, sender: str | None = None,
                   timestamp: int | None = None, preset: str | None = None) -> None:
    """
    Keep a relayed message (the newest KEEP per game, TTL_S after the last one): its text, or a quick phrase's code with
    an empty text; sender (the username) and timestamp (ms) are what the history shows. One MULTI, so the list never
    exists without its lifetime (a crash between the calls would keep chat text forever). Best effort: the chat is
    delivered whatever happens here - without the copy a report is only marked unverified and a reload shows less.
    """
    key = _key(game_id)
    record: dict[str, object] = {"sender_id": sender_id, "text": text}
    if sender is not None:
        record["sender"] = sender
    if timestamp is not None:
        record["timestamp"] = timestamp
    if preset is not None:
        record["preset"] = preset
    try:
        async with redis_module.redis_client.pipeline(transaction=True) as pipe:
            pipe.rpush(key, json.dumps(record, ensure_ascii=False))
            pipe.ltrim(key, -KEEP, -1)
            pipe.expire(key, TTL_S)
            await pipe.execute()
    except Exception:  # Redis down or timing out: the chat goes on, reports on this message stay unverified
        logger.warning("Game chat copy not kept for game %s", game_id, exc_info=True)


async def _records(game_id: int | str) -> list[JsonObject]:
    """The kept records of the game, oldest first; Redis unavailable - none and a warning (best effort, task 39.58)."""
    try:
        raw_items = await redis_module.redis_client.lrange(_key(game_id), 0, -1)
    except Exception:  # Redis down or timing out: the caller works on without the copy
        logger.warning("Game chat copy unavailable for game %s", game_id, exc_info=True)
        return []
    return [json.loads(raw) for raw in raw_items]


async def said(game_id: int | str, sender_id: int, text: str) -> bool:
    """
    Whether this player wrote exactly this text (spaces at the edges aside) in the game's chat; a quick phrase is not
    text. Without the copy (Redis down) - False: the report is filed as unverified.
    """
    wanted = text.strip()
    if not wanted:
        return False
    return any(item.get("sender_id") == sender_id and str(item.get("text", "")).strip() == wanted
               for item in await _records(game_id))


async def history(game_id: int | str) -> list[JsonObject]:
    """
    The game's chat so far, oldest first, as the client shows it: {sender, text, preset?, timestamp}. A record kept
    before task 44.8 (no sender) is left out; without the copy (Redis down) the history is empty. The caller checks that
    the asker is one of the game's players.
    """
    messages: list[JsonObject] = []
    for item in await _records(game_id):
        if not item.get("sender"):
            continue
        message: JsonObject = {"sender": item["sender"], "text": item.get("text", ""),
                               "timestamp": int(item.get("timestamp") or 0)}
        if item.get("preset"):
            message["preset"] = item["preset"]
        messages.append(message)
    return messages
