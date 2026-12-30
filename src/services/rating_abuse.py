"""
Daily sweep for win trading (task 41.6): rated games poured from one account into another are found and put in front of a
moderator; nothing is marked automatically (only a moderator's mark_cheater sets the flag, decision of task 35.5).

Which games: rated, completed, not a simulation, between two people (no bot), finished in the last WINDOW. The pairs that
met at least AC_THRESHOLDS.win_trading_min_games times there are read game by game and judged by the pure rule
(src/services/rating_abuse_rules.py). A matching pair opens a review request on the player who gained, with the context
win_trading:<games>:<points>:<the other account's id>, through moderation.flag_for_review - one INSERT ... ON CONFLICT
on the unique open review, so two sweeps at once (a retried task, a second worker) still open one request. Each pair
ends in its own commit: a failure later in the run keeps the requests already opened, and an opened request does not hold
the player's open-review key while the rest of the pairs are read.

Limits (ToDo 41.6): a player who already has an open review request of another kind (engine match, a shared address, the
trust factor) gets no second one - the moderator is already looking at that player; the sweep logs it and asks again once
that request is resolved, while the games are still in the window. A gainer fed by several accounts is reported for the
first matching pair only. A game's length is its rows in the moves table, which after a Redis loss hold only the moves
made since the recovery, so such a game reads shorter than it was (all four conditions over most of the pair's games
keep one such game from deciding).

Asked once a window: a player whose earlier win-trading request was opened or resolved within WINDOW is not asked again
by the next day's sweep over the same games (the moderator already looked at them). A player already marked is not
asked. Data: games (players, result, winner, rating deltas, finished_at), moves (half-moves per game), users (is_bot,
is_cheater), reports (earlier requests). Run by the worker task review_win_trading (src/worker/tasks.py) once a day.
"""

import logging
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy import ColumnElement, and_, case, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from src.core.anticheat_thresholds import AntiCheatThresholds
from src.models.game import Game, GameStatus
from src.models.moderation import Report
from src.models.move import Move
from src.models.user import User
from src.services import moderation
from src.services.rating_abuse_rules import CONTEXT_PREFIX, PairGame, win_trading

logger = logging.getLogger(__name__)

# How far back the sweep looks: a week of games is enough for a pair to pour points and short enough to stay one sweep's
# read; it is also how long an earlier request keeps the same player from being asked again.
WINDOW = timedelta(days=7)


def _settings_thresholds() -> AntiCheatThresholds:
    """The current AC_THRESHOLDS block (read on every run so a test or a reloaded setting takes effect)."""
    from src.core.config import settings

    return settings.AC_THRESHOLDS


def _window_games(since: datetime, until: datetime) -> list[ColumnElement[bool]]:
    """The sweep's games: rated, completed, not a simulation, finished in [since, until). The caller joins both players."""
    return [Game.is_rated.is_(True), Game.status == GameStatus.COMPLETED, Game.is_simulation.is_(False),
            Game.finished_at >= since, Game.finished_at < until]


@dataclass(frozen=True)
class SweepResult:
    """What one run did, for the worker's log line: pairs read, pairs matching the rule, requests opened, matches
    skipped (asked lately or already marked) and matches with another open review request (no new one)."""

    pairs: int = 0
    matched: int = 0
    opened: int = 0
    skipped: int = 0
    already_open: int = 0


async def sweep(db: AsyncSession, now: datetime | None = None) -> SweepResult:
    """Judges every frequent pair of the window (see the module); each pair ends in its own commit."""
    thresholds = _settings_thresholds()
    moment = now or datetime.now(UTC)
    since = moment - WINDOW
    white, black = aliased(User), aliased(User)
    low = case((Game.white_player_id < Game.black_player_id, Game.white_player_id), else_=Game.black_player_id)
    high = case((Game.white_player_id < Game.black_player_id, Game.black_player_id), else_=Game.white_player_id)
    pairs = list((await db.execute(
        select(low, high)
        .join(white, white.id == Game.white_player_id).join(black, black.id == Game.black_player_id)
        .where(*_window_games(since, moment), white.is_bot.is_(False), black.is_bot.is_(False))
        .group_by(low, high).having(func.count() >= thresholds.win_trading_min_games)
    )).all())
    await db.commit()   # the pair list is plain ids: no transaction stays open while the pairs are judged
    matched = opened = skipped = already_open = 0
    for first_id, second_id in pairs:
        verdict = win_trading(await _pair_games(db, first_id, second_id, since, moment), thresholds)
        if verdict is not None:
            matched += 1
            beneficiary = await db.get(User, verdict.beneficiary_id)
            if beneficiary is None or beneficiary.is_cheater or await _asked_lately(db, beneficiary.id, since):
                skipped += 1
            elif await moderation.flag_for_review(db, beneficiary, None, verdict.context()):
                opened += 1
            else:
                already_open += 1
                logger.info("Win trading by user %s (%s) not filed: another review request is open",
                            beneficiary.id, verdict.context())
        await db.commit()
    return SweepResult(pairs=len(pairs), matched=matched, opened=opened, skipped=skipped, already_open=already_open)


async def _pair_games(db: AsyncSession, first_id: int, second_id: int, since: datetime,
                      until: datetime) -> Sequence[PairGame]:
    """The pair's rated games of the window with their half-move counts."""
    rows = (await db.execute(
        select(Game.id, Game.white_player_id, Game.black_player_id, Game.winner_id, Game.white_rating_delta,
               Game.black_rating_delta)
        .where(*_window_games(since, until),
               or_(and_(Game.white_player_id == first_id, Game.black_player_id == second_id),
                   and_(Game.white_player_id == second_id, Game.black_player_id == first_id)))
    )).all()
    plies = dict((await db.execute(
        select(Move.game_id, func.count()).where(Move.game_id.in_([row.id for row in rows])).group_by(Move.game_id)
    )).tuples().all())
    return [PairGame(white_id=row.white_player_id, black_id=row.black_player_id, winner_id=row.winner_id,
                     white_delta=row.white_rating_delta, black_delta=row.black_rating_delta, plies=plies.get(row.id, 0))
            for row in rows]


async def _asked_lately(db: AsyncSession, user_id: int, since: datetime) -> bool:
    """Whether a win-trading request about the player was opened or resolved since `since` (see the module)."""
    last = await moderation.last_review_moment(db, Report.target_id == user_id, Report.kind == "cheat_review",
                                               Report.context.startswith(CONTEXT_PREFIX, autoescape=True))
    return last is not None and last >= since
