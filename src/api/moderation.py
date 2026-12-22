# --- FILE: src/api/moderation.py ---
"""
Moderation (task 17.4): reports, appeal against the unfair-play flag, the queue and the moderator's decisions (with the
moderator's note, required for mark_cheater) and the audit log of those decisions (task 35.5, GET /log); for the
moderators also the product metrics (task 23.5, GET /metrics). For everyone, without sign-in, the anonymous
transparency report (task 36.5, GET /transparency). Reports have their own limit per player (task 36.5,
moderation.REPORTS_PER_WINDOW).
"""

from datetime import timedelta

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from src.api.deps import get_current_user
from src.api.rate_limit import enforce_rate_limit, rate_limit
from src.api.route_params import BodyInt, RowId
from src.core.errors import ApiError, DomainError
from src.core.public_ids import MAX_NUMERIC_ID
from src.core.types import JsonObject
from src.db.session import get_db
from src.models.moderation import Report
from src.models.user import User
from src.services import moderation, moderation_report, product_metrics, two_factor

router = APIRouter(dependencies=[Depends(rate_limit("moderation", "RATE_LIMIT_PUZZLES"))])

_CODES = {"report_not_found": status.HTTP_404_NOT_FOUND, "moderator_only": status.HTTP_403_FORBIDDEN,
          "moderator_two_factor_required": status.HTTP_403_FORBIDDEN,
          "moderator_appointment_required": status.HTTP_403_FORBIDDEN,
          "translation_helper_off": status.HTTP_403_FORBIDDEN,
          "report_duplicate": status.HTTP_409_CONFLICT, "appeal_same_moderator": status.HTTP_409_CONFLICT}


def _http(exc: DomainError) -> HTTPException:
    return exc.to_http(_CODES.get(exc.code, status.HTTP_400_BAD_REQUEST))


class ReportIn(BaseModel):
    target: str = Field(..., max_length=50)
    kind: str = Field("player", pattern="^(player|message)$")
    reason: str = Field(..., pattern="^(cheating|abuse|spam|other)$")
    comment: str | None = Field(None, max_length=300)
    message_text: str | None = Field(None, max_length=300)
    game_id: BodyInt | None = None
    # A message in a study room (task 46.2): the room code (study_room.create) instead of a game id.
    study_code: str | None = Field(None, pattern=r"^[A-Za-z0-9]{8}$")
    # A line of a tournament chat (13.12.2026): the arena whose chat it is (src/services/arena_chat.py).
    arena_id: int | None = Field(None, ge=1, le=MAX_NUMERIC_ID)


class TranslationIn(BaseModel):
    language: str = Field(..., pattern="^(en|uk)$")
    key: str = Field(..., min_length=1, max_length=150, pattern=r"^[A-Za-z0-9_.]+$")
    current: str | None = Field(None, max_length=300)
    suggestion: str = Field(..., min_length=1, max_length=300)
    context: str | None = Field(None, max_length=200)


class AppealIn(BaseModel):
    comment: str | None = Field(None, max_length=300)


class DecisionAppealIn(BaseModel):
    report_id: BodyInt
    comment: str | None = Field(None, max_length=300)


class ResolveIn(BaseModel):
    # The decisions are the registry of the service (moderation.ACTIONS), not a copy of it.
    action: str = Field(..., pattern=f"^({'|'.join(moderation.ACTIONS)})$")
    # The moderator's reason for the audit log (moderation.NOTE_REQUIRED decisions are refused without it).
    note: str | None = Field(None, max_length=moderation.NOTE_MAX)


class TextReportIn(BaseModel):
    """
    A report about a text (moderation.SUBJECT_KINDS): a message, post or comment (task 30.3) - "dm:12", "post:5",
    "comment:7" - and, since task 46.2, a club ("club:3"), a homework ("homework:8") or a team name ("team:4").
    """
    subject: str = Field(..., pattern=rf"^({'|'.join(moderation.SUBJECT_KINDS)}):\d{{1,12}}$")
    reason: str = Field("abuse", pattern="^(cheating|abuse|spam|other)$")


def _moderator(user: User) -> None:
    """403 unless the player acts as a moderator: the role and the two-step setup the owner endorsed (35.13, 39.1)."""
    try:
        two_factor.require_moderator(user)
    except DomainError as exc:
        raise exc.to_http(status.HTTP_403_FORBIDDEN) from None


@router.get("/me", response_model=None)
async def my_status(db: AsyncSession = Depends(get_db), user: User = Depends(get_current_user)) -> JsonObject:
    """The role, whether chat is disabled, whether there is a flag and an open appeal - for the interface."""
    open_appeal = await db.scalar(select(Report.id).where(
        Report.target_id == user.id, Report.kind == "appeal", Report.status == "open")) is not None
    until = user.chat_banned_until
    # is_moderator - the role acts (the endorsed two-step setup); moderator_needs_two_factor - the role waits for
    # two-step sign-in; moderator_needs_appointment - it is on, but the owner has not endorsed this setup (task 39.1).
    return {"is_moderator": two_factor.acts_as_moderator(user),
            "moderator_needs_two_factor": bool(user.is_moderator) and not two_factor.is_on(user),
            "moderator_needs_appointment": (bool(user.is_moderator) and two_factor.is_on(user)
                                            and not two_factor.is_endorsed(user)),
            "is_cheater": user.is_cheater, "open_appeal": open_appeal,
            "chat_banned_until": until.isoformat() if until and moderation.chat_banned(user) else None}


async def _report_limit(user: User) -> None:
    """429 too_many_reports above moderation.REPORTS_PER_WINDOW reports of one player per window."""
    await enforce_rate_limit("report", f"user:{user.id}", moderation.REPORTS_PER_WINDOW, moderation.REPORT_WINDOW_S,
                             "too_many_reports")


@router.get("/transparency", response_model=None)
async def transparency_report(days: int = Query(moderation_report.TRANSPARENCY_PERIODS[0], le=MAX_NUMERIC_ID),
                              db: AsyncSession = Depends(get_db)) -> JsonObject:
    """
    The anonymous moderation report (DSA arts. 15, 24) for one of moderation_report.TRANSPARENCY_PERIODS (30 or 365
    days, otherwise 422 transparency_period_invalid); open without sign-in.
    """
    if days not in moderation_report.TRANSPARENCY_PERIODS:
        raise ApiError(422, "transparency_period_invalid", periods=", ".join(map(str, moderation_report.TRANSPARENCY_PERIODS)))
    return await moderation_report.transparency(db, days)


@router.post("/reports", response_model=None, status_code=status.HTTP_201_CREATED)
async def create_report(payload: ReportIn, db: AsyncSession = Depends(get_db),
                        user: User = Depends(get_current_user)) -> JsonObject:
    """A report about a player or about a message in a game chat or a study room (study_code, task 46.2)."""
    await _report_limit(user)
    target = (await db.execute(select(User).where(func.lower(User.username) == payload.target.lower()))).scalar_one_or_none()
    if target is None:
        raise ApiError(404, "user_not_found", username=payload.target)
    try:
        item = await moderation.report(db, user, target, payload.kind, payload.reason, payload.comment,
                                       payload.message_text, payload.game_id, payload.study_code, payload.arena_id)
    except DomainError as exc:
        raise _http(exc) from None
    return {"id": item.id}


@router.post("/reports/text", response_model=None, status_code=status.HTTP_201_CREATED)
async def report_text(payload: TextReportIn, db: AsyncSession = Depends(get_db),
                      user: User = Depends(get_current_user)) -> JsonObject:
    """A report about a direct message, a post or a comment."""
    await _report_limit(user)
    try:
        item = await moderation.report_text(db, user, payload.subject, payload.reason)
    except DomainError as exc:
        raise _http(exc) from None
    return {"id": item.id}


@router.post("/translations", response_model=None, status_code=status.HTTP_201_CREATED)
async def suggest_translation(payload: TranslationIn, db: AsyncSession = Depends(get_db),
                              user: User = Depends(get_current_user)) -> JsonObject:
    try:
        item = await moderation.suggest_translation(db, user, payload.language, payload.key, payload.current,
                                                    payload.suggestion, payload.context)
    except DomainError as exc:
        raise _http(exc) from None
    return {"id": item.id}


@router.post("/appeal", response_model=None, status_code=status.HTTP_201_CREATED)
async def create_appeal(payload: AppealIn, db: AsyncSession = Depends(get_db),
                        user: User = Depends(get_current_user)) -> JsonObject:
    try:
        item = await moderation.appeal(db, user, payload.comment)
    except DomainError as exc:
        raise _http(exc) from None
    return {"id": item.id}


@router.post("/decision-appeal", response_model=None, status_code=status.HTTP_201_CREATED)
async def create_decision_appeal(payload: DecisionAppealIn, db: AsyncSession = Depends(get_db),
                                 user: User = Depends(get_current_user)) -> JsonObject:
    """The player disagrees with a moderator's decision against them (DSA; src/services/moderation.py)."""
    try:
        item = await moderation.decision_appeal(db, user, payload.report_id, payload.comment)
    except DomainError as exc:
        raise _http(exc) from None
    return {"id": item.id}


@router.get("/queue", response_model=None)
async def review_queue(db: AsyncSession = Depends(get_db), user: User = Depends(get_current_user)) -> JsonObject:
    _moderator(user)
    reports, total = await moderation.queue(db)
    return {"reports": reports, "total": total}


@router.get("/log", response_model=None)
async def audit_log(db: AsyncSession = Depends(get_db), user: User = Depends(get_current_user)) -> JsonObject:
    """The latest moderator decisions with their reasons (task 35.5, src/services/moderation.log) - moderators only."""
    try:
        return {"entries": await moderation.log(db, user)}
    except DomainError as exc:
        raise _http(exc) from None


@router.get("/summary", response_model=None)
async def violations_summary(db: AsyncSession = Depends(get_db), user: User = Depends(get_current_user)) -> JsonObject:
    """A summary of violations over 30 days (src/services/moderation_report.py) - for the moderator only."""
    _moderator(user)
    return await moderation_report.summary(db)


# How many latest days of registration cohorts the metrics panel may ask for.
METRICS_MAX_DAYS = 365


@router.get("/metrics", response_model=None)
async def product_report(days: int = Query(30, ge=1, le=METRICS_MAX_DAYS), db: AsyncSession = Depends(get_db),
                         user: User = Depends(get_current_user)) -> JsonObject:
    """Product metrics (task 23.5, src/services/product_metrics.py): cohorts of the last days and section reach."""
    _moderator(user)
    today = product_metrics.utc_today()
    report = await product_metrics.build_report(db, since=today - timedelta(days=days - 1))
    return product_metrics.summary(report, today)


@router.post("/reports/{report_id}/resolve", response_model=None)
async def resolve_report(report_id: RowId, payload: ResolveIn, db: AsyncSession = Depends(get_db),
                         user: User = Depends(get_current_user)) -> JsonObject:
    try:
        item = await moderation.resolve(db, user, report_id, payload.action, payload.note)
    except DomainError as exc:
        raise _http(exc) from None
    return {"id": item.id, "action": item.action}
