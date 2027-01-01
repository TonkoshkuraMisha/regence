# --- FILE: src/services/product_metrics.py ---
"""
Product metrics without third-party trackers (task 23.5).

Events are written to their own table product_events (kind, player, UTC day) - at most once a day per kind and player.
The owner's report (scripts/product_metrics.py, and the moderators' panel on /moderation through GET /moderation/metrics -
the "owner role" of the plan is the moderator role, owner's default of 29.11) computes from them:
* registrations by day;
* activation - the share of new players who played a first game within ACTIVATION_FAST_S of registration and on the first day;
* retention D1/D7/D30 - the share of the registration cohort active exactly 1, 7 and 30 days later;
* how many players reached puzzles, lessons and tournaments;
* the funnel by sign-up method (task 55.4) - password, Google, Lichess: signed up -> played a game or solved a puzzle ->
  came back on day FUNNEL_RETURN_DAY, so the owner sees whether the Lichess sign-in brings players who stay.

Who writes events: registration (src/api/auth.py), the end of a game with a human (game_state.py) and with a bot (api/bots.py),
a puzzle solution attempt (puzzles.py), a completed lesson (api/learn.py), tournament creation (tournaments.py), the
sign-up method with a provider (oauth_flow.link, task 55.4); "was
seen today" - the request token check (src/api/deps.py). Redis: ``product:active:{date}:{user_id}`` -
a "already recorded today" mark so as not to hit the database on every request. The content of actions (moves, texts,
addresses) does not go into events.
"""

import logging
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from src.core.types import JsonObject
from src.db.dialect import dialect_insert
from src.models.oauth import OAuthIdentity
from src.models.product_event import ProductEvent

logger = logging.getLogger(__name__)

REGISTERED = "registered"
ACTIVE = "active"
GAME_FINISHED = "game_finished"
PUZZLE_ATTEMPT = "puzzle_attempt"
LESSON_COMPLETED = "lesson_completed"
TOURNAMENT_CREATED = "tournament_created"
# How a new player signed up, beside REGISTERED (task 55.4): with a provider - written by oauth_flow.link; a registration
# without one of these was by password. The owner decides from these whether the Lichess sign-in stays (27.12.2026).
SIGNED_UP_GOOGLE = "signed_up_google"
SIGNED_UP_LICHESS = "signed_up_lichess"
SIGN_UP_KINDS = {"google": SIGNED_UP_GOOGLE, "lichess": SIGNED_UP_LICHESS}
PASSWORD = "password"
SIGN_UP_METHODS = (PASSWORD, *SIGN_UP_KINDS)
EVENT_KINDS = (REGISTERED, ACTIVE, GAME_FINISHED, PUZZLE_ATTEMPT, LESSON_COMPLETED, TOURNAMENT_CREATED,
               SIGNED_UP_GOOGLE, SIGNED_UP_LICHESS)
# The kinds that say how the player arrived, not that they did anything: no active day.
_ARRIVAL_KINDS = frozenset({REGISTERED, SIGNED_UP_GOOGLE, SIGNED_UP_LICHESS})
# The funnel's "returned" day (task 55.4): active exactly this many days after the registration.
FUNNEL_RETURN_DAY = 7
# A player registered before the sign-up events (task 55.4) has no such event: an identity of a provider made within
# this many seconds of the registration says the account was made with that provider (review of 55.4 - otherwise the
# first month of the funnel would count every Google sign-up as a password one).
SIGN_UP_MATCH_S = 600

ACTIVATION_FAST_S = 5 * 60  # "fast activation": the first finished game within the first 5 minutes after registration
RETENTION_DAYS = (1, 7, 30)  # retention days D1, D7, D30


def utc_today() -> date:
    """Current day in UTC - the unit of event accounting (the product_events.day column)."""
    return datetime.now(UTC).date()


async def record_event(db: AsyncSession, user_id: int | None, kind: str) -> None:
    """
    Records an event in the caller's transaction (savepoint: a repeat within a day rolls back only it). Does not commit -
    the event is saved together with the action that caused it. An accounting failure does not break the action. A guest
    (user_id None) and a kind not in EVENT_KINDS are silently skipped. A repeat within a day is rejected by the table's
    unique index.
    """
    if user_id is None or kind not in EVENT_KINDS:
        return
    try:
        async with db.begin_nested():
            db.add(ProductEvent(kind=kind, user_id=user_id, day=utc_today()))
    except IntegrityError:
        pass  # already recorded today
    except Exception as exc:
        logger.warning("Product event %s for user %s not recorded: %s", kind, user_id, exc)


async def record_events(db: AsyncSession, user_ids: Iterable[int], kind: str) -> None:
    """
    The same event for several players in one statement (a finished game records both players', task 40.7: two
    savepoints were six round trips while the game's and the players' rows were locked). An INSERT that skips a row
    already recorded today (ON CONFLICT DO NOTHING on uq_product_event_daily), in one savepoint: any other failure rolls
    back only it and the action goes on, as with record_event. A kind not in EVENT_KINDS is skipped.
    """
    ids = sorted({int(uid) for uid in user_ids})
    if not ids or kind not in EVENT_KINDS:
        return
    day = utc_today()
    try:
        async with db.begin_nested():
            await db.execute(dialect_insert(db, ProductEvent)
                             .values([{"kind": kind, "user_id": uid, "day": day} for uid in ids])
                             .on_conflict_do_nothing(index_elements=["user_id", "kind", "day"]))
    except Exception as exc:
        logger.warning("Product event %s for users %s not recorded: %s", kind, ids, exc)


ACTIVE_MARK_TTL_S = 2 * 86400  # the Redis mark lives two days: with a margin for the day it represents


async def mark_active(session_factory: async_sessionmaker[AsyncSession], user_id: int) -> None:
    """
    "Player was seen today" - for retention. Redis lets only the first mark of a day through (no extra DB writes);
    the write is in its own short session: a request that commits nothing (GET) would lose it. A caller that holds a
    request session calls the two steps itself and ends that session's reads in between (src/api/deps.py, task 51.8).
    """
    if await first_mark_today(user_id):
        await record_active(session_factory, user_id)


async def first_mark_today(user_id: int) -> bool:
    """Whether this is the player's first active mark of the UTC day (SET NX in Redis); without Redis - True (the
    table's unique index prevents a duplicate)."""
    from src.db import redis as redis_module

    try:
        return bool(await redis_module.redis_client.set(
            f"product:active:{utc_today().isoformat()}:{user_id}", "1", nx=True, ex=ACTIVE_MARK_TTL_S,
        ))
    except Exception as exc:
        logger.warning("Active mark check for user %s failed, writing anyway: %s", user_id, exc)
        return True


async def record_active(session_factory: async_sessionmaker[AsyncSession], user_id: int) -> None:
    """The ACTIVE event of the day in its own short session; a failure is logged, never raised to the request."""
    try:
        async with session_factory() as db:
            await record_event(db, user_id, ACTIVE)
            await db.commit()
    except Exception as exc:
        logger.warning("Active mark for user %s failed: %s", user_id, exc)


@dataclass
class Cohort:
    """
    A cohort is the players registered on day day: how many there are, how many finished their first game within
    ACTIVATION_FAST_S and within the first 24 hours, how many were active exactly N days later (retained: N -> number of
    players).
    """

    day: date
    registered: int = 0
    activated_fast: int = 0
    activated_day: int = 0
    retained: dict[int, int] = field(default_factory=dict)


@dataclass
class MethodFunnel:
    """
    The players of the selected days who signed up one way: how many, how many played a game or solved a puzzle at any
    time, and how many came back on day FUNNEL_RETURN_DAY out of those whose day has come.
    """

    registered: int = 0
    engaged: int = 0
    returned: int = 0
    could_return: int = 0


@dataclass
class Report:
    """Report: cohorts by day, players who reached each section, and the total of players with a registration event."""

    cohorts: list[Cohort]
    reached: dict[str, int]
    total_users: int
    methods: dict[str, MethodFunnel] = field(default_factory=dict)


def summary(report: Report, today: date | None = None) -> JsonObject:
    """
    The report as data for the script and the panel: the cohorts with registrations (retention None on a day that has not
    come yet), the totals over them - retention counted only over the cohorts that could already have returned, as
    [returned, could have returned] - and the reach of the sections over all time.
    """
    today = today or utc_today()
    cohorts, totals = [], {"registered": 0, "activated_fast": 0, "activated_day": 0}
    retained_totals = {n: [0, 0] for n in RETENTION_DAYS}
    for cohort in report.cohorts:
        if cohort.registered == 0:
            continue
        totals["registered"] += cohort.registered
        totals["activated_fast"] += cohort.activated_fast
        totals["activated_day"] += cohort.activated_day
        retained: dict[int, int | None] = {}
        for n in RETENTION_DAYS:
            if cohort.day + timedelta(days=n) > today:
                retained[n] = None
                continue
            retained[n] = cohort.retained[n]
            retained_totals[n][0] += cohort.retained[n]
            retained_totals[n][1] += cohort.registered
        cohorts.append({"day": cohort.day.isoformat(), "registered": cohort.registered,
                        "activated_fast": cohort.activated_fast, "activated_day": cohort.activated_day,
                        "retained": retained})
    methods = {method: {"registered": funnel.registered, "engaged": funnel.engaged,
                        "returned": [funnel.returned, funnel.could_return]}
               for method, funnel in report.methods.items()}
    return {"retention_days": list(RETENTION_DAYS), "cohorts": cohorts,
            "totals": {**totals, "retained": retained_totals}, "reached": report.reached,
            "total_users": report.total_users, "return_day": FUNNEL_RETURN_DAY, "methods": methods}


async def build_report(db: AsyncSession, since: date, until: date | None = None) -> Report:
    """
    Registration cohorts from since to until (inclusive) and how many players ever reached the sections.

    Reads the whole product_events table (the report is run by the owner with a script, not by a player's request). "First
    game" is the earliest game_finished event of the player; a day with any event other than the arrival kinds
    (registration and the sign-up method) counts as active. reached and total_users - over all time, not over the
    selected days. Players registered before accounting appeared have no registration event and do not enter the cohorts.

    The funnel by sign-up method (task 55.4): the method is the sign-up event, or for a player registered before those
    events an identity made within SIGN_UP_MATCH_S of the registration (oauth_identities), otherwise password. "Engaged"
    counts a game or a puzzle at any time; "returned" looks no later than until, so a past window reads as it stood
    then (the cohorts' retention in summary looks up to today instead).
    """
    until = until or utc_today()
    rows = (await db.execute(
        select(ProductEvent.user_id, ProductEvent.kind, ProductEvent.day, ProductEvent.created_at)
    )).all()
    registered_at: dict[int, datetime] = {}
    method_of: dict[int, str] = {}
    provider_of_kind = {kind: provider for provider, kind in SIGN_UP_KINDS.items()}
    first_game: dict[int, datetime] = {}
    active_days: dict[int, set[date]] = {}
    reached: dict[str, set[int]] = {k: set() for k in (GAME_FINISHED, PUZZLE_ATTEMPT, LESSON_COMPLETED, TOURNAMENT_CREATED)}
    for user_id, kind, day, created_at in rows:
        created_at = created_at.replace(tzinfo=UTC) if created_at.tzinfo is None else created_at
        if kind == REGISTERED:
            registered_at[user_id] = created_at
        elif kind in provider_of_kind:
            method_of[user_id] = provider_of_kind[kind]
        elif kind == ACTIVE:
            active_days.setdefault(user_id, set()).add(day)
        if kind in reached:
            reached[kind].add(user_id)
        if kind == GAME_FINISHED and (user_id not in first_game or created_at < first_game[user_id]):
            first_game[user_id] = created_at
        if kind not in _ARRIVAL_KINDS:
            active_days.setdefault(user_id, set()).add(day)  # any action - an active day

    cohorts: dict[date, Cohort] = {}
    day = since
    while day <= until:
        cohorts[day] = Cohort(day, retained={n: 0 for n in RETENTION_DAYS})
        day += timedelta(days=1)
    methods = {method: MethodFunnel() for method in SIGN_UP_METHODS}
    engaged = reached[GAME_FINISHED] | reached[PUZZLE_ATTEMPT]
    for user_id, provider, made_at in (await db.execute(
            select(OAuthIdentity.user_id, OAuthIdentity.provider, OAuthIdentity.created_at)
            .order_by(OAuthIdentity.created_at))).all():
        at = registered_at.get(user_id)
        if at is None or user_id in method_of or provider not in SIGN_UP_KINDS:
            continue
        made_at = made_at.replace(tzinfo=UTC) if made_at.tzinfo is None else made_at
        if abs((made_at - at).total_seconds()) <= SIGN_UP_MATCH_S:
            method_of[user_id] = provider
    for user_id, at in registered_at.items():
        cohort = cohorts.get(at.date())
        if cohort is None:
            continue
        funnel = methods[method_of.get(user_id, PASSWORD)]
        funnel.registered += 1
        funnel.engaged += user_id in engaged
        return_day = at.date() + timedelta(days=FUNNEL_RETURN_DAY)
        if return_day <= until:
            funnel.could_return += 1
            funnel.returned += return_day in active_days.get(user_id, set())
        cohort.registered += 1
        game = first_game.get(user_id)
        if game is not None:
            delay = (game - at).total_seconds()
            cohort.activated_fast += delay <= ACTIVATION_FAST_S
            cohort.activated_day += delay <= 86400
        days = active_days.get(user_id, set())
        for n in RETENTION_DAYS:
            cohort.retained[n] += (at.date() + timedelta(days=n)) in days
    return Report(
        cohorts=list(cohorts.values()),
        reached={kind: len(users) for kind, users in reached.items()},
        total_users=len(registered_at),
        methods=methods,
    )
