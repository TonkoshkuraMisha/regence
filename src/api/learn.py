# --- FILE: src/api/learn.py ---
"""
School (task 14.1): lesson progress. Lessons are client data, so the server accepts any lesson id in the
slug format and stores for it the step, completion and the best result of the quiz questions. Progress only grows: repeating
a lesson does not reset what was passed, and the exam result stored is the best one. A row carries the moment the lesson was
first completed (completed_at, it never moves after that): the chess basics certificate is dated by the last of its sections
(task 53.8).

GET /learn/after-game/{game_id} - the "Club Coach" cards after one's own finished game
(src/services/coach_cards.py).

GET /learn/course-progress - what was done by exercise kind, for the auto-credit of course steps
(src/services/course_progress.py).

GET /learn/endgame-reviews and POST /learn/endgame-reviews/{exercise_id} - the review schedule of the endgame trainer
(task 53.2, src/services/endgame_reviews.py): a finished attempt, solved or not, moves the exercise in the schedule.
"""

from datetime import UTC, datetime

from fastapi import APIRouter, Depends, Path
from pydantic import BaseModel, Field, model_validator
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from src.api.deps import get_current_user
from src.api.rate_limit import rate_limit, section_limit
from src.core.errors import ApiError, DomainError
from src.core.moments import as_utc
from src.core.public_ids import MAX_NUMERIC_ID
from src.core.types import JsonObject
from src.db.session import get_db
from src.models.game import Game, GameStatus
from src.models.lesson import LessonProgress
from src.models.user import User
from src.services import coach_cards, endgame_reviews, product_metrics
from src.services import course_progress as course_progress_service

router = APIRouter(dependencies=[Depends(section_limit("learn"))])

LESSON_ID_PATTERN = r"^[a-z0-9][a-z0-9-]{1,63}$"
# An exercise id of the endgame trainer (content/endgames.json: kq_center, study_grigoriev_1936_draw).
ENDGAME_EXERCISE_PATTERN = r"^[a-z0-9][a-z0-9_]{1,63}$"
MAX_STEPS = 200
MAX_EXAM_QUESTIONS = 10
# Lessons are client data, and the server does not know their list (task A.8): a ceiling of records per player so that
# arbitrary ids do not
# pile up endlessly. There are dozens of lessons in the plan.
MAX_LESSON_RECORDS = 300


class ProgressUpdate(BaseModel):
    """
    Lesson progress from the client: the furthest passed step, the number of steps, whether the lesson is completed and the
    result of the quiz questions.
    """
    step: int = Field(..., ge=0, lt=MAX_STEPS, description="The furthest passed step (from zero)")
    steps_total: int = Field(..., ge=1, le=MAX_STEPS)
    completed: bool = False
    exam_score: int | None = Field(None, ge=0, le=MAX_EXAM_QUESTIONS)
    exam_total: int | None = Field(None, ge=1, le=MAX_EXAM_QUESTIONS)

    @model_validator(mode="after")
    def _consistent(self) -> ProgressUpdate:
        if self.step >= self.steps_total:
            raise ValueError("step must be less than steps_total")
        if (self.exam_score is None) != (self.exam_total is None):
            raise ValueError("exam_score and exam_total go together")
        if self.exam_score is not None and self.exam_total is not None and self.exam_score > self.exam_total:
            raise ValueError("exam_score cannot exceed exam_total")
        return self


class ProgressOut(BaseModel):
    lesson_id: str
    step: int
    steps_total: int
    completed: bool
    exam_score: int | None
    exam_total: int | None
    # When the lesson was first completed; None while it is not.
    completed_at: datetime | None


def _out(p: LessonProgress) -> ProgressOut:
    return ProgressOut(
        lesson_id=p.lesson_id, step=p.step, steps_total=p.steps_total, completed=p.completed_at is not None,
        exam_score=p.exam_score, exam_total=p.exam_total,
        completed_at=as_utc(p.completed_at) if p.completed_at is not None else None,
    )


@router.get("/progress", response_model=list[ProgressOut])
async def list_progress(db: AsyncSession = Depends(get_db), user: User = Depends(get_current_user)) -> list[ProgressOut]:
    rows = (await db.execute(
        select(LessonProgress).where(LessonProgress.user_id == user.id).order_by(LessonProgress.lesson_id)
    )).scalars().all()
    return [_out(p) for p in rows]


@router.get("/course-progress", response_model=None)
async def course_progress(db: AsyncSession = Depends(get_db), user: User = Depends(get_current_user)) -> JsonObject:
    """
    What the player did by exercise kind - for the auto-credit of steps of the Big Course and programmes (norms -
    src/services/course_progress.py): {lessons, themes, trainers, exams}.
    """
    return await course_progress_service.summary(db, user.id)


@router.put("/progress/{lesson_id}", response_model=ProgressOut)
async def save_progress(
        payload: ProgressUpdate,
        lesson_id: str = Path(..., pattern=LESSON_ID_PATTERN),
        db: AsyncSession = Depends(get_db),
        user: User = Depends(get_current_user),
) -> ProgressOut:
    """
    Saves lesson progress. Repeating a passed lesson does not reset it: the step only grows, the result of the
    quiz questions stored is the best one.
    """
    progress = (await db.execute(
        select(LessonProgress).where(LessonProgress.user_id == user.id, LessonProgress.lesson_id == lesson_id)
    )).scalar_one_or_none()
    if progress is None:
        count = (await db.execute(
            select(func.count(LessonProgress.id)).where(LessonProgress.user_id == user.id)
        )).scalar_one()
        if count >= MAX_LESSON_RECORDS:
            raise ApiError(409, "lesson_progress_limit", max=MAX_LESSON_RECORDS)
        progress = LessonProgress(user_id=user.id, lesson_id=lesson_id, step=0, steps_total=payload.steps_total)
        db.add(progress)

    # The lesson may have been rewritten (fewer steps now) - the step does not go beyond its length.
    progress.steps_total = payload.steps_total
    progress.step = min(max(progress.step, payload.step), payload.steps_total - 1)
    if payload.completed and progress.completed_at is None:
        progress.completed_at = datetime.now(UTC)
        await product_metrics.record_event(db, user.id, product_metrics.LESSON_COMPLETED)
    if payload.exam_score is not None and payload.exam_total is not None:
        if progress.exam_total != payload.exam_total:
            # The exam changed - the former result does not apply to it.
            progress.exam_score, progress.exam_total = payload.exam_score, payload.exam_total
        else:
            progress.exam_score = max(progress.exam_score or 0, payload.exam_score)
    await db.commit()
    await db.refresh(progress)
    return _out(progress)


class EndgameAttempt(BaseModel):
    """A finished attempt at an endgame trainer exercise: whether its goal was reached."""
    solved: bool


@router.get("/endgame-reviews", response_model=None)
async def endgame_review_schedule(db: AsyncSession = Depends(get_db),
                                  user: User = Depends(get_current_user)) -> JsonObject:
    """
    The player's review schedule of the endgame trainer (task 53.2): {items: [{exercise_id, due_at, interval_days,
    due}], due, next_due_at}, the soonest first; the server's clock decides what is due.
    """
    return await endgame_reviews.overview(db, user.id)


@router.post("/endgame-reviews/{exercise_id}", response_model=None)
async def record_endgame_attempt(
        payload: EndgameAttempt,
        exercise_id: str = Path(..., pattern=ENDGAME_EXERCISE_PATTERN),
        db: AsyncSession = Depends(get_db),
        user: User = Depends(get_current_user),
) -> JsonObject:
    """
    A finished attempt at an endgame trainer exercise, solved or not, moves it in the player's schedule
    (src/services/endgame_review_rules.py): {exercise_id, due_at, interval_days, due}. 409 endgame_review_limit
    beyond the ceiling of rows a player.
    """
    try:
        return await endgame_reviews.record(db, user.id, exercise_id, payload.solved)
    except DomainError as err:
        raise err.to_http(409) from err


@router.get("/after-game/{game_id}", response_model=None,
            dependencies=[Depends(rate_limit("after_game", "RATE_LIMIT_PUZZLES"))])
async def after_game(game_id: int = Path(..., ge=1, le=MAX_NUMERIC_ID), db: AsyncSession = Depends(get_db),
                     user: User = Depends(get_current_user)) -> JsonObject:
    """
    "Club Coach" cards after a game: a personal puzzle from the costliest mistake, a deviation from the repertoire and the
    mistake themes
    for a lesson (src/services/coach_cards.py). Only one's own finished game, otherwise 404 game_not_found.
    """
    game = await db.get(Game, game_id)
    player = game is not None and user.id in (game.white_player_id, game.black_player_id)
    if game is None or not player or game.status != GameStatus.COMPLETED:
        raise ApiError(404, "game_not_found", game_id=game_id)
    return await coach_cards.for_game(db, game, user.id)
