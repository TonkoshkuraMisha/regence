# --- FILE: src/api/messages.py ---
"""
Direct messages (task 30.1): the list of conversations, a conversation with a player, sending (text and/or a card of a game,
position,
puzzle, lesson, tournament), read marks, the "who can write to me" setting and the block list. The section is closed in
kid mode (403 dm_kid_mode, src/services/kid_mode.py) - except blocking: a child blocks and unblocks a player itself (owner
decision 15.12.2026, Q-1), so the two block routes sit on their own router, `blocks_router`, without the kid-mode refusal.
"""

import logging

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from src.api.deps import get_current_user, refuse_kid_mode
from src.api.rate_limit import rate_limit
from src.api.social import _player
from src.core.errors import ApiError, DomainError
from src.core.public_ids import MAX_NUMERIC_ID
from src.core.types import JsonObject
from src.db.session import get_db
from src.models.user import User
from src.services import direct_messages as dm
from src.services import kid_mode, kid_watchers, player_marks

logger = logging.getLogger(__name__)

router = APIRouter(dependencies=[Depends(rate_limit("messages", "RATE_LIMIT_PUZZLES")),
                                 Depends(refuse_kid_mode("dm_kid_mode"))])
# Blocking is a safety tool a child needs too (owner decision 15.12.2026): same prefix and limit, no kid-mode refusal.
blocks_router = APIRouter(dependencies=[Depends(rate_limit("messages", "RATE_LIMIT_PUZZLES"))])

_CODES = {"dm_closed": status.HTTP_403_FORBIDDEN, "dm_you_blocked": status.HTTP_403_FORBIDDEN,
          "writing_banned": status.HTTP_403_FORBIDDEN, "dm_kid_mode": status.HTTP_403_FORBIDDEN,
          "text_flagged": status.HTTP_409_CONFLICT,
          "posting_limited": status.HTTP_429_TOO_MANY_REQUESTS,
          "posting_daily_limit": status.HTTP_429_TOO_MANY_REQUESTS}


def _http(exc: DomainError) -> HTTPException:
    return exc.to_http(_CODES.get(exc.code, status.HTTP_400_BAD_REQUEST))


class AttachmentIn(BaseModel):
    kind: str = Field(..., pattern="^(game|position|puzzle|lesson|tournament|library)$")
    ref: str = Field(..., min_length=1, max_length=100)


class MessageIn(BaseModel):
    body: str = Field("", max_length=dm.BODY_MAX * 2)
    attachment: AttachmentIn | None = None
    # The insult filter triggered but the player sends anyway: the message is held for a moderator (30.3).
    send_anyway: bool = False


class SettingsIn(BaseModel):
    dm_policy: str = Field(..., pattern="^(all|following|nobody)$")


@router.get("", response_model=None)
async def list_conversations(db: AsyncSession = Depends(get_db), user: User = Depends(get_current_user)) -> JsonObject:
    return {"conversations": await dm.conversations(db, user), "unread": await dm.unread_total(db, user.id)}


@router.get("/unread", response_model=None)
async def unread(db: AsyncSession = Depends(get_db), user: User = Depends(get_current_user)) -> JsonObject:
    return {"unread": await dm.unread_total(db, user.id)}


@router.get("/with/{username}", response_model=None)
async def conversation(username: str, before_id: int | None = Query(None, ge=1, le=MAX_NUMERIC_ID),
                       db: AsyncSession = Depends(get_db),
                       user: User = Depends(get_current_user)) -> JsonObject:
    """A conversation (older messages first) and whether one can write now (otherwise - the reason code and its params)."""
    other = await _player(db, username, user)
    refusal = await dm.write_refusal(db, user, other)
    return {"username": other.username, "avatar": other.avatar, **await player_marks.of_user(db, other),
            "messages": await dm.thread(db, user, other, before_id),
            "can_write": refusal is None, "reason": refusal.code if refusal else None,
            "reason_params": refusal.params if refusal else {},
            "blocked": await dm.is_blocked(db, user.id, other.id)}


@router.post("/with/{username}", response_model=None)
async def send_message(username: str, payload: MessageIn, db: AsyncSession = Depends(get_db),
                       user: User = Depends(get_current_user)) -> JsonObject:
    """
    Sending a direct message: text and/or a card attachment; after saving the message is delivered to the open tabs of the
    interlocutor.
    """
    other = await _player(db, username, user)
    attachment = (payload.attachment.kind, payload.attachment.ref) if payload.attachment else None
    try:
        message = await dm.send(db, user, other, payload.body, attachment, payload.send_anyway)
    except DomainError as exc:
        raise _http(exc) from exc
    await dm.deliver(message, user.username)
    return dm.view(message, user.id)


@router.post("/with/{username}/read", response_model=None)
async def read(username: str, db: AsyncSession = Depends(get_db), user: User = Depends(get_current_user)) -> JsonObject:
    other = await _player(db, username, user)
    await dm.mark_read(db, user, other)
    return {"unread": await dm.unread_total(db, user.id)}


@router.post("/with/{username}/hide", response_model=None)
async def hide(username: str, db: AsyncSession = Depends(get_db), user: User = Depends(get_current_user)) -> JsonObject:
    """Hide an interlocutor: the conversation leaves the list until their next message (without blocking)."""
    other = await _player(db, username, user)
    await dm.hide_conversation(db, user, other)
    return {"unread": await dm.unread_total(db, user.id)}


@router.get("/settings", response_model=None)
async def get_settings(db: AsyncSession = Depends(get_db), user: User = Depends(get_current_user)) -> JsonObject:
    return {"dm_policy": user.dm_policy or "all", "blocked": await dm.blocked_list(db, user)}


@router.put("/settings", response_model=None)
async def put_settings(payload: SettingsIn, db: AsyncSession = Depends(get_db),
                       user: User = Depends(get_current_user)) -> JsonObject:
    user.dm_policy = payload.dm_policy
    await db.commit()
    return await get_settings(db, user)


@blocks_router.post("/block/{username}", response_model=None)
async def block(username: str, db: AsyncSession = Depends(get_db), user: User = Depends(get_current_user)) -> JsonObject:
    other = await _player(db, username, user)
    try:
        await dm.block(db, user, other)
    except DomainError as exc:
        raise _http(exc) from exc
    # A block closes watching too: one already watching the other's live game is removed (audit 39.84). The block is
    # stored by now, so a failure here (Redis down) is logged and the block still answers as done; a new spectate is
    # refused by the entry check either way.
    try:
        await kid_watchers.drop_blocked_spectators(user.id, other.id)
    except Exception:
        logger.exception("Block %s -> %s stored, but removing a spectator of a live game failed", user.id, other.id)
    return await get_settings(db, user)


@blocks_router.delete("/block/{username}", response_model=None)
async def unblock(username: str, db: AsyncSession = Depends(get_db), user: User = Depends(get_current_user)) -> JsonObject:
    other = await _player(db, username, user, undo=True)
    if (other.kid_mode and await kid_mode.hidden_kids(db, user.id, [other.id])
            and not await dm.is_blocked(db, user.id, other.id)):
        # Undoing a block one never made would confirm the child exists (task 44.5): unknown, like any other name.
        raise ApiError(404, "user_not_found", username=username)
    await dm.unblock(db, user, other)
    return await get_settings(db, user)
