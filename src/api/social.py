# --- FILE: src/api/social.py ---
"""
Players and notifications (task 17.1): player search, follows (mutual ones are "friends"), who is online (the status dot
of task 44.1, src/services/presence.py: the same kid and "hide my status" rules on every card), a direct challenge and
the notification centre. Challenge: on the main board the player creates a private invitation (WebSocket
create_invite), and here it turns into a notification for the opponent - who accepts it by the link /challenge/<code>.
"""

from collections.abc import Sequence

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field
from sqlalchemy import ColumnElement, delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from src.api.deps import get_current_user
from src.api.rate_limit import enforce_rate_limit, rate_limit
from src.api.route_params import BodyInt
from src.core.errors import ApiError
from src.core.types import JsonObject
from src.db.dialect import dialect_insert
from src.db.session import get_db
from src.models.social import Follow
from src.models.user import User
from src.schemas.user import USERNAME_MAX_LENGTH
from src.services import (
    direct_challenge,
    direct_messages,
    head_to_head,
    kid_mode,
    kid_watchers,
    notifications,
    player_kinds,
    player_marks,
    presence,
    presence_rules,
)

router = APIRouter(dependencies=[Depends(rate_limit("social", "RATE_LIMIT_PUZZLES"))])

SEARCH_LIMIT = 10


def _real_players() -> tuple[ColumnElement[bool], ...]:
    """Live players: not bots, not the masters archive, not deleted or waiting for deletion (player_kinds.py)."""
    return player_kinds.real_players()


async def _player(db: AsyncSession, username: str, viewer: User | None, *, undo: bool = False) -> User:
    """
    A live player by name for an action of the viewer (None - a guest); unknown - 404 user_not_found. A child the viewer
    may not see (task 44.5, kid_mode.hidden_kids) is unknown too: follow, relation, challenge, the messages routes and the
    player's feed must not confirm that the child's account exists. undo - undoing what the viewer already did
    (unfollow, unblock), which tells nothing new, skips that check.
    """
    query = select(User).where(func.lower(User.username) == username.lower(), *_real_players())
    user = (await db.execute(query)).scalar_one_or_none()
    if user is None or (not undo and user.kid_mode
                        and await kid_mode.hidden_kids(db, viewer.id if viewer else None, [user.id])):
        raise ApiError(404, "user_not_found", username=username)
    return user


async def _cards(db: AsyncSession, viewer: User, users: Sequence[User]) -> list[JsonObject]:
    """Player cards with the marks and "online" as the viewer may see it (a hidden status reads as not online)."""
    marks = await player_marks.of_users(db, users)
    seen = await presence.visible_to(db, viewer.id, users)
    return [{"username": u.username, "online": (p := seen[u.id]) is not None and p.status != "offline",
             "blitz_rating": u.blitz_rating, "rapid_rating": u.rapid_rating, "avatar": u.avatar, **marks[u.id]}
            for u in users]


@router.get("/presence", response_model=None)
async def presence_of(u: list[str] = Query(..., min_length=1, max_length=presence_rules.MAX_PRESENCE_BATCH),
                      db: AsyncSession = Depends(get_db), user: User = Depends(get_current_user)) -> JsonObject:
    """
    The status dots of a page (task 44.1): {lower-case name: {"status", "game_id"}} for the asked live players the
    viewer may see (?u=name&u=name, up to MAX_PRESENCE_BATCH). A hidden player is left out exactly like an unknown
    name, a bot or the masters archive, so the answer does not tell a stranger that a child's account exists. The client
    asks again every PRESENCE_POLL_MS (frontend/src/services/presence.ts) and draws no dot for a missing name.
    """
    names = sorted({name.strip().lower() for name in u if 0 < len(name.strip()) <= USERNAME_MAX_LENGTH})
    rows = (await db.execute(
        select(User).where(func.lower(User.username).in_(names), *_real_players())
    )).scalars().all() if names else []
    seen = await presence.visible_to(db, user.id, rows)
    return {"players": {row.username.lower(): p.as_json() for row in rows if (p := seen[row.id]) is not None}}


@router.get("/search", response_model=None)
async def search(q: str = Query(..., min_length=2, max_length=30), db: AsyncSession = Depends(get_db),
                 user: User = Depends(get_current_user)) -> JsonObject:
    """
    Players whose name starts with q (case-insensitively); an exact match first. A child in kid mode is found only by
    the players the child follows (owner decision 9.1, task 36.2): a stranger cannot look a child up.
    """
    prefix = q.strip().lower()
    rows = (await db.execute(
        select(User).where(func.lower(User.username).startswith(prefix, autoescape=True), User.id != user.id, *_real_players(),
                           kid_mode.visible_clause(user.id))
        .order_by(func.length(User.username), User.username).limit(SEARCH_LIMIT)
    )).scalars().all()
    return {"players": await _cards(db, user, rows)}


@router.post("/follow/{username}", response_model=None)
async def follow(username: str, db: AsyncSession = Depends(get_db), user: User = Depends(get_current_user)) -> JsonObject:
    """
    Following a player; a repeat changes nothing, following oneself - a refusal. Returns the relation (followed or not, friends
    or not).
    """
    target = await _player(db, username, user)
    if target.id == user.id:
        raise ApiError(400, "cannot_follow_self")
    # One INSERT that keeps an existing row (task 39.65): a double click used to be a 500 on uq_follow_pair.
    await db.execute(dialect_insert(db, Follow).values(follower_id=user.id, followee_id=target.id)
                     .on_conflict_do_nothing(index_elements=["follower_id", "followee_id"]))
    await db.commit()
    return await relation(username, db, user)


@router.delete("/follow/{username}", response_model=None)
async def unfollow(username: str, db: AsyncSession = Depends(get_db), user: User = Depends(get_current_user)) -> JsonObject:
    target = await _player(db, username, user, undo=True)
    hidden = target.kid_mode and bool(await kid_mode.hidden_kids(db, user.id, [target.id]))
    if hidden and await db.scalar(select(Follow.id).where(Follow.follower_id == user.id,
                                                          Follow.followee_id == target.id)) is None:
        # Undoing a follow one never made would confirm the child exists (task 44.5): unknown, like any other name.
        raise ApiError(404, "user_not_found", username=username)
    await db.execute(delete(Follow).where(Follow.follower_id == user.id, Follow.followee_id == target.id))
    await db.commit()
    # A child who stops following a player who is watching the child's live game takes that view away (task 44.4).
    await kid_watchers.drop_hidden_spectators(db, user, only=[target.id])
    if hidden:
        return {"following": False}      # a child the viewer may not see: no relation card (task 44.5)
    return await relation(username, db, user)


@router.get("/relation/{username}", response_model=None)
async def relation(username: str, db: AsyncSession = Depends(get_db), user: User = Depends(get_current_user)) -> JsonObject:
    """
    Whether I follow them, whether they follow me (together - "friends"), whether they are online and whether I have
    blocked them (task 46.8: the profile offers block / unblock; whether they blocked me is never told).
    """
    target = await _player(db, username, user)
    following = await db.scalar(select(Follow.id).where(Follow.follower_id == user.id, Follow.followee_id == target.id))
    followed_by = await db.scalar(select(Follow.id).where(Follow.follower_id == target.id, Follow.followee_id == user.id))
    return {"username": target.username, "self": target.id == user.id,
            "following": following is not None, "followed_by": followed_by is not None,
            "friends": following is not None and followed_by is not None,
            "online": await presence.is_visible_online(db, user.id, target),
            "blocked": await direct_messages.is_blocked(db, user.id, target.id)}


@router.get("/following", response_model=None)
async def following_list(db: AsyncSession = Depends(get_db), user: User = Depends(get_current_user)) -> JsonObject:
    """
    Whom I follow - with the "online" and "friend" marks and my score against each (src/services/head_to_head.py: wins,
    draws and losses in the games played between us); those online first.
    """
    # A child who does not follow the viewer back is left out (task 44.5): a follow made before the child's kid mode
    # must not keep showing the child's card; the follow row itself stays and is undone by unfollow.
    rows = (await db.execute(
        select(User).join(Follow, Follow.followee_id == User.id).where(Follow.follower_id == user.id,
                                                                       kid_mode.visible_clause(user.id))
        .order_by(User.username)
    )).scalars().all()
    mutual = set((await db.execute(
        select(Follow.follower_id).where(Follow.followee_id == user.id)
    )).scalars().all())
    met = await head_to_head.scores(db, user.id, [u.id for u in rows])
    players = [{**card, "friend": u.id in mutual, "score": met.get(u.id, head_to_head.Score()).as_json()}
               for u, card in zip(rows, await _cards(db, user, rows), strict=True)]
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
    target = await _player(db, username, user)
    await enforce_rate_limit("challenge", f"user:{user.id}", direct_challenge.CHALLENGES_PER_SENDER,
                             direct_challenge.CHALLENGE_WINDOW_S, "too_many_challenges")
    await enforce_rate_limit("challenge_to", f"user:{user.id}:{target.id}", direct_challenge.CHALLENGES_PER_TARGET,
                             direct_challenge.TARGET_WINDOW_S, "too_many_challenges")
    await direct_challenge.send(db, user, target, payload.code)
    return {"sent": True, "online": await presence.is_visible_online(db, user.id, target)}


@router.get("/notifications", response_model=None)
async def list_notifications(db: AsyncSession = Depends(get_db), user: User = Depends(get_current_user)) -> JsonObject:
    return await notifications.latest(db, user.id)


class ReadIn(BaseModel):
    ids: list[BodyInt] | None = Field(None, max_length=100, description="Empty - read all")


@router.post("/notifications/read", response_model=None)
async def read_notifications(payload: ReadIn, db: AsyncSession = Depends(get_db),
                             user: User = Depends(get_current_user)) -> JsonObject:
    await notifications.mark_read(db, user.id, payload.ids)
    return await notifications.latest(db, user.id)
