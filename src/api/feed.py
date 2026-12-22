# --- FILE: src/api/feed.py ---
"""
Feed and posts (task 30.2): the feed of subscriptions, a player's posts (visible to a guest too - like a profile), a single
post,
creating and deleting, "like", comments. The rules are in src/services/feed.py.
"""

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from src.api.deps import get_current_user, optional_user, refuse_kid_mode
from src.api.rate_limit import rate_limit
from src.api.route_params import RowId
from src.api.social import _player
from src.core.errors import DomainError
from src.core.public_ids import MAX_NUMERIC_ID
from src.core.types import JsonObject
from src.db.session import get_db
from src.models.user import User
from src.services import feed, notifications

# The feed is closed in kid mode (403 feed_kid_mode, src/services/kid_mode.py) - reading included, as on Lichess.
router = APIRouter(dependencies=[Depends(rate_limit("feed", "RATE_LIMIT_PUZZLES")),
                                 Depends(refuse_kid_mode("feed_kid_mode"))])

_CODES = {"post_not_found": status.HTTP_404_NOT_FOUND, "comment_not_found": status.HTTP_404_NOT_FOUND,
          "writing_banned": status.HTTP_403_FORBIDDEN, "feed_kid_mode": status.HTTP_403_FORBIDDEN,
          "comment_closed": status.HTTP_403_FORBIDDEN,
          "text_flagged": status.HTTP_409_CONFLICT, "posting_limited": status.HTTP_429_TOO_MANY_REQUESTS,
          "posting_daily_limit": status.HTTP_429_TOO_MANY_REQUESTS}


def _http(exc: DomainError) -> HTTPException:
    return exc.to_http(_CODES.get(exc.code, status.HTTP_400_BAD_REQUEST))


class AttachmentIn(BaseModel):
    kind: str = Field(..., pattern="^(game|position|puzzle|lesson|tournament|library|achievement)$")
    ref: str = Field(..., min_length=1, max_length=100)


class PostIn(BaseModel):
    body: str = Field("", max_length=feed.BODY_MAX * 2)
    attachment: AttachmentIn | None = None
    send_anyway: bool = False   # the filter triggered, the player insists - the post waits for a moderator (30.3)


class CommentIn(BaseModel):
    body: str = Field(..., max_length=feed.COMMENT_MAX * 2)
    send_anyway: bool = False


@router.get("", response_model=None)
async def following_feed(before_id: int | None = Query(None, ge=1, le=MAX_NUMERIC_ID), db: AsyncSession = Depends(get_db),
                         user: User = Depends(get_current_user)) -> JsonObject:
    return {"posts": await feed.following_feed(db, user, before_id), "page": feed.PAGE}


@router.get("/user/{username}", response_model=None)
async def user_feed(username: str, before_id: int | None = Query(None, ge=1, le=MAX_NUMERIC_ID),
                    db: AsyncSession = Depends(get_db),
                    viewer: User | None = Depends(optional_user)) -> JsonObject:
    author = await _player(db, username, viewer)   # a hidden child's feed is unknown (task 44.5)
    return {"posts": await feed.user_feed(db, author, viewer, before_id), "page": feed.PAGE}


@router.post("", response_model=None, status_code=status.HTTP_201_CREATED)
async def create_post(payload: PostIn, db: AsyncSession = Depends(get_db),
                      user: User = Depends(get_current_user)) -> JsonObject:
    attachment = (payload.attachment.kind, payload.attachment.ref) if payload.attachment else None
    try:
        return await feed.create(db, user, payload.body, attachment, payload.send_anyway)
    except DomainError as exc:
        raise _http(exc) from exc


@router.get("/posts/{post_id}", response_model=None)
async def get_post(post_id: RowId, db: AsyncSession = Depends(get_db),
                   viewer: User | None = Depends(optional_user)) -> JsonObject:
    try:
        return {"post": await feed.get(db, post_id, viewer), "comments": await feed.comments(db, post_id, viewer)}
    except DomainError as exc:
        raise _http(exc) from exc


@router.delete("/posts/{post_id}", response_model=None)
async def delete_post(post_id: RowId, db: AsyncSession = Depends(get_db),
                      user: User = Depends(get_current_user)) -> JsonObject:
    try:
        await feed.remove(db, post_id, user)
    except DomainError as exc:
        raise _http(exc) from exc
    return {"deleted": True}


@router.post("/posts/{post_id}/like", response_model=None)
async def like(post_id: RowId, db: AsyncSession = Depends(get_db), user: User = Depends(get_current_user)) -> JsonObject:
    try:
        return await feed.set_like(db, post_id, user, True)
    except DomainError as exc:
        raise _http(exc) from exc


@router.delete("/posts/{post_id}/like", response_model=None)
async def unlike(post_id: RowId, db: AsyncSession = Depends(get_db), user: User = Depends(get_current_user)) -> JsonObject:
    try:
        return await feed.set_like(db, post_id, user, False)
    except DomainError as exc:
        raise _http(exc) from exc


@router.post("/posts/{post_id}/comments", response_model=None, status_code=status.HTTP_201_CREATED)
async def add_comment(post_id: RowId, payload: CommentIn, db: AsyncSession = Depends(get_db),
                      user: User = Depends(get_current_user)) -> JsonObject:
    """A comment on a post; the post author gets a notification (except for their own comments)."""
    try:
        comment, note = await feed.add_comment(db, post_id, user, payload.body, payload.send_anyway)
    except DomainError as exc:
        raise _http(exc) from exc
    if note is not None:
        await notifications.deliver(*note)
    return comment


@router.delete("/comments/{comment_id}", response_model=None)
async def delete_comment(comment_id: RowId, db: AsyncSession = Depends(get_db),
                         user: User = Depends(get_current_user)) -> JsonObject:
    try:
        await feed.remove_comment(db, comment_id, user)
    except DomainError as exc:
        raise _http(exc) from exc
    return {"deleted": True}
