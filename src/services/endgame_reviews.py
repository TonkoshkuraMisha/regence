# --- FILE: src/services/endgame_reviews.py ---
"""
The review schedule of the endgame trainer (task 53.2): the record of a finished attempt and the player's list of
exercises to replay. Table endgame_reviews (src/models/endgame_review.py); the schedule's rules are
src/services/endgame_review_rules.py; the routes are GET /learn/endgame-reviews and POST /learn/endgame-reviews/{id}
(src/api/learn.py); the client is frontend/src/services/endgameReviews.ts.

The exercises are client data (content/endgames.json), so the server accepts any exercise id in the slug format and keeps
a ceiling of rows per player (MAX_REVIEWS), as it does for lesson progress. The ceiling is soft: two first attempts at two
new exercises at the same moment may pass it by one. It bounds junk ids; it is not a rule of the trainer.

Two attempts at the same exercise at once (two tabs) are applied one after the other: the row is made by an insert that
ignores a duplicate and is otherwise read under its lock (SELECT ... FOR UPDATE), so neither attempt works on a copy the
other has changed (tests/integration/test_endgame_review_races.py). Whether an exercise is due is decided by the server's
clock, never by the client's.
"""

import datetime as dt

from sqlalchemy import Select, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from src.core.errors import DomainError
from src.core.moments import as_utc
from src.core.types import JsonObject
from src.db.dialect import dialect_insert
from src.models.endgame_review import EndgameReview
from src.services import endgame_review_rules as rules

# Rows per player: the exercises are client data, so arbitrary ids must not pile up (the catalogue has 63 exercises).
MAX_REVIEWS = 300


def _now() -> dt.datetime:
    return dt.datetime.now(dt.UTC)


def _state(row: EndgameReview) -> rules.ReviewState:
    return rules.ReviewState(row.interval_index, as_utc(row.due_at))


def _item(exercise_id: str, state: rules.ReviewState, now: dt.datetime) -> JsonObject:
    return {"exercise_id": exercise_id, "due_at": state.due_at.isoformat(),
            "interval_days": rules.interval_days(state.interval_index), "due": rules.is_due(state, now)}


def _row_of(user_id: int, exercise_id: str) -> Select[tuple[EndgameReview]]:
    return (select(EndgameReview).where(EndgameReview.user_id == user_id, EndgameReview.exercise_id == exercise_id)
            .with_for_update().execution_options(populate_existing=True))


async def record(db: AsyncSession, user_id: int, exercise_id: str, solved: bool) -> JsonObject:
    """
    A finished attempt at an exercise, solved or not, moves it in the player's schedule
    (endgame_review_rules.after_attempt); the answer is where it stands now. The first attempt at an exercise makes its
    row, within MAX_REVIEWS rows a player (DomainError endgame_review_limit beyond them).
    """
    now = _now()
    row = (await db.execute(_row_of(user_id, exercise_id))).scalar_one_or_none()
    if row is None:
        count = await db.scalar(select(func.count()).select_from(EndgameReview).where(EndgameReview.user_id == user_id))
        if (count or 0) >= MAX_REVIEWS:
            raise DomainError("endgame_review_limit", max=MAX_REVIEWS)
        first = rules.after_attempt(None, solved, now)
        inserted = await db.execute(dialect_insert(db, EndgameReview).values(
            user_id=user_id, exercise_id=exercise_id, interval_index=first.interval_index, due_at=first.due_at,
        ).on_conflict_do_nothing(index_elements=["user_id", "exercise_id"]))
        if inserted.rowcount == 1:  # type: ignore[attr-defined]
            await db.commit()
            return _item(exercise_id, first, now)
        # A parallel first attempt made the row a moment earlier: this one is applied after it, under the row's lock.
        row = (await db.execute(_row_of(user_id, exercise_id))).scalar_one()
    state = rules.after_attempt(_state(row), solved, now)
    row.interval_index, row.due_at = state.interval_index, state.due_at
    await db.commit()
    return _item(exercise_id, state, now)


async def overview(db: AsyncSession, user_id: int) -> JsonObject:
    """
    The player's schedule: every exercise on it with its due moment and whether it is due now, the soonest first; how many
    are due and when the next one that is not due yet comes (None when none is waiting).
    """
    now = _now()
    rows = (await db.execute(select(EndgameReview).where(EndgameReview.user_id == user_id)
                             .order_by(EndgameReview.due_at, EndgameReview.exercise_id))).scalars().all()
    items = [_item(row.exercise_id, _state(row), now) for row in rows]
    waiting = [item["due_at"] for item in items if not item["due"]]
    return {"items": items, "due": sum(1 for item in items if item["due"]), "next_due_at": waiting[0] if waiting else None}
