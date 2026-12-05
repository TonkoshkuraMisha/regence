# --- FILE: src/api/social.py ---
"""
Players and notifications (task 17.1): player search, follows (mutual ones are "friends"), who is online, a direct challenge
and the
notification centre. Challenge: on the main board the player creates a private invitation (WebSocket create_invite), and here
it
turns into a notification for the opponent - who accepts it by the link /challenge/<code>.
"""

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field
from sqlalchemy import ColumnElement, delete, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from src.api.deps import get_current_user
from src.api.rate_limit import enforce_rate_limit, rate_limit
from src.core.errors import ApiError
from src.core.types import JsonObject
from src.db.session import get_db
from src.models.social import Follow
from src.models.user import User
from src.services import direct_challenge, notifications, player_kinds, player_marks
from src.services.connection_manager import manager

router = APIRouter(dependencies=[Depends(rate_limit("social", "RATE_LIMIT_PUZZLES"))])

SEARCH_LIMIT = 10


def _real_players() -> tuple[ColumnElement[bool], ...]:
    """Live players: not bots, not the masters archive, not deleted or waiting for deletion (player_kinds.py)."""
    return player_kinds.real_players()


async def _player(db: AsyncSession, username: str) -> User:
    query = select(User).where(func.lower(User.username) == username.lower(), *_real_players())
    user = (await db.execute(query)).scalar_one_or_none()
    if user is None:
        raise ApiError(404, "user_not_found", username=username)
    return user


async def _card(user: User, marks: JsonObject) -> JsonObject:
    return {"username": user.username, "online": await manager.is_user_online(user.id),
            "blitz_rating": user.blitz_rating, "rapid_rating": user.rapid_rating, "avatar": user.avatar, **marks}


@router.get("/search", response_model=None)
async def search(q: str = Query(..., min_length=2, max_length=30), db: AsyncSession = Depends(get_db),
                 user: User = Depends(get_current_user)) -> JsonObject:
    """
    Players whose name starts with q (case-insensitively); an exact match first. A child in kid mode is found only by
    the players the child follows (owner decision 9.1, task 36.2): a stranger cannot look a child up.
    """
    prefix = q.strip().lower()
    chosen_by_kid = select(Follow.follower_id).where(Follow.followee_id == user.id)
    rows = (await db.execute(
        select(User).where(func.lower(User.username).like(f"{prefix}%"), User.id != user.id, *_real_players(),
                           or_(User.kid_mode.is_(False), User.id.in_(chosen_by_kid)))
        .order_by(func.length(User.username), User.username).limit(SEARCH_LIMIT)
    )).scalars().all()
    marks = await player_marks.of_users(db, rows)
    return {"players": [await _card(u, marks[u.id]) for u in rows]}


@router.post("/follow/{username}", response_model=None)
async def follow(username: str, db: AsyncSession = Depends(get_db), user: User = Depends(get_current_user)) -> JsonObject:
    """
    Following a player; a repeat changes nothing, following oneself - a refusal. Returns the relation (followed or not, friends
    or not).
    """
    target = await _player(db, username)
    if target.id == user.id:
        raise ApiError(400, "cannot_follow_self")
    exists = await db.scalar(select(Follow.id).where(Follow.follower_id == user.id, Follow.followee_id == target.id))
    if exists is None:
        db.add(Follow(follower_id=user.id, followee_id=target.id))
        await db.commit()
    return await relation(username, db, user)


@router.delete("/follow/{username}", response_model=None)
async def unfollow(username: str, db: AsyncSession = Depends(get_db), user: User = Depends(get_current_user)) -> JsonObject:
    target = await _player(db, username)
    await db.execute(delete(Follow).where(Follow.follower_id == user.id, Follow.followee_id == target.id))
    await db.commit()
    return await relation(username, db, user)


@router.get("/relation/{username}", response_model=None)
async def relation(username: str, db: AsyncSession = Depends(get_db), user: User = Depends(get_current_user)) -> JsonObject:
    """Whether I follow them, whether they follow me (together - "friends") and whether they are online."""
    target = await _player(db, username)
    following = await db.scalar(select(Follow.id).where(Follow.follower_id == user.id, Follow.followee_id == target.id))
    followed_by = await db.scalar(select(Follow.id).where(Follow.follower_id == target.id, Follow.followee_id == user.id))
    return {"username": target.username, "self": target.id == user.id,
            "following": following is not None, "followed_by": followed_by is not None,
            "friends": following is not None and followed_by is not None,
            "online": await manager.is_user_online(target.id)}


@router.get("/following", response_model=None)
async def following_list(db: AsyncSession = Depends(get_db), user: User = Depends(get_current_user)) -> JsonObject:
    """Whom I follow - with the "online" and "friend" marks; those online first."""
    rows = (await db.execute(
        select(User).join(Follow, Follow.followee_id == User.id).where(Follow.follower_id == user.id).order_by(User.username)
    )).scalars().all()
    mutual = set((await db.execute(
        select(Follow.follower_id).where(Follow.followee_id == user.id)
    )).scalars().all())
    marks = await player_marks.of_users(db, rows)
    players = [{**await _card(u, marks[u.id]), "friend": u.id in mutual} for u in rows]
    players.sort(key=lambda p: (not p["online"], p["username"].lower()))
    return {"players": players}


class ChallengeIn(BaseModel):
    code: str = Field(..., min_length=4, max_length=16)


@router.post("/challenge/{username}", response_model=None)
async def challenge(username: str, payload: ChallengeIn, db: AsyncSession = Depends(get_db),
                    user: User = Depends(get_current_user)) -> JsonObject:
    """
    A direct challenge: one's own private invitation (code) goes to the opponent as a notification. Who may challenge
    whom - src/services/direct_challenge.py (blocks, kid mode); its own limits per sender and per target.
    """
    target = await _player(db, username)
    await enforce_rate_limit("challenge", f"user:{user.id}", direct_challenge.CHALLENGES_PER_SENDER,
                             direct_challenge.CHALLENGE_WINDOW_S, "too_many_challenges")
    await enforce_rate_limit("challenge_to", f"user:{user.id}:{target.id}", direct_challenge.CHALLENGES_PER_TARGET,
                             direct_challenge.TARGET_WINDOW_S, "too_many_challenges")
    await direct_challenge.send(db, user, target, payload.code)
    return {"sent": True, "online": await manager.is_user_online(target.id)}


@router.get("/notifications", response_model=None)
async def list_notifications(db: AsyncSession = Depends(get_db), user: User = Depends(get_current_user)) -> JsonObject:
    return await notifications.latest(db, user.id)


class ReadIn(BaseModel):
    ids: list[int] | None = Field(None, max_length=100, description="Empty - read all")


@router.post("/notifications/read", response_model=None)
async def read_notifications(payload: ReadIn, db: AsyncSession = Depends(get_db),
                             user: User = Depends(get_current_user)) -> JsonObject:
    await notifications.mark_read(db, user.id, payload.ids)
    return await notifications.latest(db, user.id)
