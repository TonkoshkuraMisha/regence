"""
The server's short-lived copy of free-text game chat (cold audit 03.12.2026, task 39.14).

Why: the game chat is not stored in the database, and a report on a chat message carries the text the reporter typed.
A moderator then saw an invented insult as the opponent's words and could ban an innocent player. Now every free-text
message the server relays is also kept here, so a report is checked against what the reported player really wrote
(moderation.report sets reports.message_verified). Quick phrases are codes, not text, and are not kept.

Storage: Redis list game_chat:{game_id} of JSON {sender_id, text}, the last KEEP messages, for TTL_S after the last one
- long enough to report during or after the game, short enough not to become a chat archive. Called by the
chat_message action (src/api/websockets.py).
"""

from __future__ import annotations

import json
import logging

from src.db import redis as redis_module

logger = logging.getLogger(__name__)

# How many latest messages of a game are kept for the check (a game chat is short; 140 characters each).
KEEP = 100
# How long the copy lives after the game's last message: two days to file a report.
TTL_S = 2 * 24 * 60 * 60


def _key(game_id: int | str) -> str:
    return f"game_chat:{game_id}"


async def remember(game_id: int | str, sender_id: int, text: str) -> None:
    """
    Keep a relayed free-text message (the newest KEEP per game, TTL_S after the last one). One MULTI, so the list never
    exists without its lifetime (a crash between the calls would keep chat text forever). Best effort: the chat is
    delivered whatever happens here - without the copy a report is only marked unverified.
    """
    key = _key(game_id)
    try:
        async with redis_module.redis_client.pipeline(transaction=True) as pipe:
            pipe.rpush(key, json.dumps({"sender_id": sender_id, "text": text}, ensure_ascii=False))
            pipe.ltrim(key, -KEEP, -1)
            pipe.expire(key, TTL_S)
            await pipe.execute()
    except Exception:  # Redis down or timing out: the chat goes on, reports on this message stay unverified
        logger.warning("Game chat copy not kept for game %s", game_id, exc_info=True)


async def said(game_id: int | str, sender_id: int, text: str) -> bool:
    """Whether this player wrote exactly this text (spaces at the edges aside) in the game's chat."""
    wanted = text.strip()
    for raw in await redis_module.redis_client.lrange(_key(game_id), 0, -1):
        item = json.loads(raw)
        if item.get("sender_id") == sender_id and str(item.get("text", "")).strip() == wanted:
            return True
    return False
