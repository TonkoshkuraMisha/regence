"""
Engine match of a finished rated game (task 58.1, TD-29): how often each player chose the engine's first line in
positions where the choice was real, read from the game's own engine review - no second engine pass, so the engine budget
does not grow (the review itself goes through the pool, src/services/analysis_service.py).

Which games: rated, finished, between two people. A game with a bot is left out: in a tournament bot game a hint, the
analysis board or the coach is allowed (it costs the game, src/api/bots.py), so following the engine there is no sign of
anything.

Which positions count (POSITION RULES, `counted`): past the opening (move number above AC_THRESHOLDS.opening_move_cutoff:
an opening is played from memory), with at least MIN_CHOICES legal moves (a forced reply proves nothing), with the
evaluation before the move known, no mate announced and within engine_match_decided_cp of equality (in a decided
position many moves win and the first line is no sign of help), with the review's best move known, not an obvious
recapture (the best move takes back on the square where the opponent has just captured: nearly everyone plays it) and
not a premove (made before the opponent moved, it is no choice of the position). A counted move
"matched" when it is the review's best move. The review takes one line (MultiPV 1), so the difficulty of a position is
this gate, not a weight: a finer measure (the gap to the second line) needs a second line in the review - a later step.

What is stored (games.engine_match, once per game): per side the counted positions, the matches and their share, the
average centipawn loss over them, and the same counts by game phase and by time spent on the move (TIME_BANDS, from the
server's move telemetry in the moves table; a premove has no thinking time and is left out of the time bands). The
moderator reads them; the share is the signal.

The signal (engine_match_signal): at least engine_match_min_positions counted positions and a share of matches at or
above engine_match_share. Like every fair-play signal it only asks a moderator for a review (moderation.flag_for_review,
one open review per player, context "engine_match:<share %>:<positions>"); a human decides on the is_cheater flag (owner
decision of task 35.5). A bot is never asked about, nor a player already marked. The thresholds are the AC_THRESHOLDS
block (src/core/anticheat_thresholds.py): not in git, so a tool cannot be tuned to stay under them.

Only a full-depth review signals (the report's depth equals analysis_service.REVIEW_DEPTH): a light review (depth 7
under a long analysis queue, task 41.13) is stored for the moderator's reading with its depth, but a shallow engine's
first choice is more often the natural human move, so its share is no evidence; a report without a depth (made before
it was recorded) is not evaluated.

Once per game: the result is written by a conditional UPDATE (WHERE engine_match IS NULL) in the same transaction as the
review request, so a review computed twice (a retried task, a second worker) evaluates and reports the game once. A failed
evaluation rolls back and leaves the game unevaluated; the hourly sweep evaluate_missed (the worker task
evaluate_missed_engine_match) then evaluates such a game from its stored review: rated, completed, not a simulation, between
two people, with a stored review and no result, finished between RETRY_WINDOW and RETRY_GRACE ago. A game the background
review never reached (its task dropped after five busy-engine retries, the broker down at the game's end) has no stored
review and is not evaluated by this sweep, which makes no engine pass. Such games are counted, so they are seen rather
than lost silently: count_unreviewed, the same window and players with no stored review, read on every /metrics request
into regence_engine_match_unreviewed_games (src/core/observability.py, step 3). And they are sent for their review again
(step 4, the worker task rereview_unreviewed_games, once an hour): the newest unreviewed games finished more than
REREVIEW_GRACE ago (unreviewed_ids), each at most once per REREVIEW_SPACING (a Redis mark, rereview_key, set with NX
before the task is published), and only as many as the analysis queue has room for (rereview_room): with the queue at
most half the engine fuse of task 41.13 after the batch, so the batch never makes players' own reviews run lighter, and
never more than REREVIEW_BATCH a run. A re-review that starts while the fuse is on anyway (reviews arrived after the
publish) does no work and stores nothing (analyze_game, rereview): a light review never signals, and once stored it
would take the game out of both sweeps for good; its mark stays, and the game is sent again after REREVIEW_SPACING. The
regular review task does the work through the engine pool, stores the review and evaluates the engine match as it does
after any game. Right after the
release that added the column, the games of the week before it have reviews without a depth: the sweep reads them each
hour and skips them until they leave the window (counted as skipped, newest first, so they never hold up a newer game).

Data: the review report (its depth; games.analysis_json moves: move_number, color, uci, best_move_uci, cp_loss, eval_cp
after the move, mate, phase), the game record (games.pgn: the start board for the legal-move counts), the moves table
(time_taken_ms, is_premove by move number and player), users (is_bot, is_cheater).
"""

from __future__ import annotations

import json
import logging
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

import chess
from celery.exceptions import SoftTimeLimitExceeded
from sqlalchemy import Select, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from src.core.anticheat_thresholds import AntiCheatThresholds
from src.core.config import settings
from src.core.types import JsonObject
from src.models.game import Game, GameStatus
from src.models.move import Move
from src.models.user import User
from src.services.analysis_service import REVIEW_DEPTH, is_current_analysis
from src.services.game_engine import read_pgn_game

logger = logging.getLogger(__name__)

# The stored result's format: a later step (a second engine line for difficulty) bumps it.
FORMAT_VERSION = 1
# Fewer legal moves than this - a forced move, not counted.
MIN_CHOICES = 2
# Time spent on a move (server telemetry, ms): below the first edge "fast", from the second "slow", between - "normal".
# Descriptive bands for the moderator, not a decision: they are not secret.
TIME_BANDS = (("fast", 3_000), ("normal", 20_000), ("slow", None))
SIDES = ("white", "black")
# The sweep leaves a game finished less than this ago to its regular path (the background review runs right after the
# game, but a long analysis queue delays it - task 41.13 - so the grace is longer than the telemetry sweep's).
RETRY_GRACE = timedelta(minutes=30)
# Nor does it reach further back than this: a week covers any outage of the worker, like the telemetry sweep's.
RETRY_WINDOW = timedelta(days=7)
# At most this many games per sweep: a backlog drains over a few runs. A game that cannot be evaluated (a review without a
# depth, one that does not replay) is read again each hour until it leaves the window; newest first, so it never holds up a
# newer game.
RETRY_BATCH = 200
# The re-review run (step 4) leaves a game finished less than this ago alone: an analyze_game message of a worker lost
# mid-task comes back within the broker's visibility timeout (two hours, celery_app.BROKER_VISIBILITY_TIMEOUT_S), and a
# re-review sent meanwhile would run the same review twice.
REREVIEW_GRACE = timedelta(hours=3)
# Re-reviews (step 4): at most this many unreviewed games are sent to the review queue per run (one beat scheduler runs it
# once an hour).
REREVIEW_BATCH = 10
# A game sent for a re-review is not sent again for this long: its review waits in the queue or retries on a busy engine
# meanwhile (five retries ENGINE_BUSY_RETRY_S apart), so an hourly run does not stack copies of it.
REREVIEW_SPACING = timedelta(hours=6)
# How many of the newest unreviewed games a run reads: more than can carry a mark at once with one hourly run (REREVIEW_BATCH
# a run over REREVIEW_SPACING), so marked games do not hide the ones still to send; extra runs (a beat catching up after a
# deploy) can mark more, which only slows the next runs down.
REREVIEW_SCAN = REREVIEW_BATCH * (REREVIEW_SPACING // timedelta(hours=1) + 1)
# The Redis key of a game's re-review mark (TTL REREVIEW_SPACING; src/core/redis_key_bounds.py).
REREVIEW_KEY_PREFIX = "engine_match:rereview:"


@dataclass(frozen=True, slots=True)
class Sample:
    """One reviewed move of a side: whether it is counted (see the module), whether it matched, and its loss and time."""

    color: str
    phase: str
    counted: bool
    matched: bool
    cp_loss: int
    time_ms: int | None


@dataclass(frozen=True, slots=True)
class Position:
    """The board before a reviewed move: how many legal moves it had and whether the best move was an obvious recapture."""

    choices: int
    recapture: bool


def _square_to(uci: object) -> int | None:
    """The target square of a UCI move, or None for a missing or malformed one."""
    try:
        return chess.Move.from_uci(str(uci)).to_square if uci else None
    except ValueError:
        return None


def replay(board: chess.Board, ucis: Sequence[str], bests: Sequence[object]) -> list[Position] | None:
    """
    The positions before each move of `ucis` played from `board` (the best move of each is `bests`); None when a move is
    not legal there. A best move is an obvious recapture when the move before it captured on the square it goes to.
    """
    out = []
    captured_on: int | None = None
    for uci, best in zip(ucis, bests, strict=True):
        try:
            move = chess.Move.from_uci(uci)
        except ValueError:
            return None
        if move not in board.legal_moves:
            return None
        out.append(Position(choices=board.legal_moves.count(),
                            recapture=captured_on is not None and _square_to(best) == captured_on))
        captured_on = move.to_square if board.is_capture(move) else None
        board.push(move)
    return out


# The value of a move missing from the telemetry: no row is no premove.
_NO_ROW = -1


def samples(moves: Sequence[JsonObject], positions: Sequence[Position], times: Mapping[tuple[int, str], int | None],
            thresholds: AntiCheatThresholds) -> list[Sample]:
    """
    The review's moves as samples (pure rules, see the module). `positions` are the boards before each move (replay),
    `times` the thinking time by (move number, color) - None for a premove, absent when the telemetry has no row.
    """
    out = []
    before: tuple[int | None, int | None] = (None, None)   # (eval_cp, mate) before the move, White's view
    for entry, position in zip(moves, positions, strict=True):
        eval_before, mate_before = before
        best = entry.get("best_move_uci")
        color = str(entry["color"])
        time_ms = times.get((int(entry["move_number"]), color), _NO_ROW)
        counted = (int(entry["move_number"]) > thresholds.opening_move_cutoff and position.choices >= MIN_CHOICES
                   and eval_before is not None and mate_before is None
                   and abs(eval_before) <= thresholds.engine_match_decided_cp and best is not None
                   and not position.recapture and time_ms is not None)
        out.append(Sample(color=color, phase=str(entry.get("phase") or ""), counted=counted, matched=entry["uci"] == best,
                          cp_loss=int(entry.get("cp_loss") or 0), time_ms=None if time_ms == _NO_ROW else time_ms))
        before = (entry.get("eval_cp"), entry.get("mate"))
    return out


def _time_band(time_ms: int) -> str:
    for name, edge in TIME_BANDS:
        if edge is None or time_ms < edge:
            return name
    raise AssertionError("TIME_BANDS ends with an open band")


def _tally(rows: Sequence[Sample]) -> JsonObject:
    return {"positions": len(rows), "matched": sum(row.matched for row in rows)}


def side_summary(rows: Sequence[Sample]) -> JsonObject:
    """One side's stored summary over its counted moves (see the module)."""
    counted = [row for row in rows if row.counted]
    positions = len(counted)
    matched = sum(row.matched for row in counted)
    phases = sorted({row.phase for row in counted})
    timed = [row for row in counted if row.time_ms is not None]
    return {
        "positions": positions,
        "matched": matched,
        "share": round(matched / positions, 3) if positions else None,
        "avg_cp_loss": round(sum(row.cp_loss for row in counted) / positions, 1) if positions else None,
        "by_phase": {phase: _tally([row for row in counted if row.phase == phase]) for phase in phases},
        "by_time": {name: _tally([row for row in timed if row.time_ms is not None and _time_band(row.time_ms) == name])
                    for name, _ in TIME_BANDS},
    }


def engine_match_signal(summary: Mapping[str, object], thresholds: AntiCheatThresholds) -> bool:
    """Whether a side's summary asks a moderator for a review (see the module)."""
    positions, share = summary.get("positions"), summary.get("share")
    return (isinstance(positions, int) and isinstance(share, float) and positions >= thresholds.engine_match_min_positions
            and share >= thresholds.engine_match_share)


def assess(moves: Sequence[JsonObject], positions: Sequence[Position], times: Mapping[tuple[int, str], int | None],
           thresholds: AntiCheatThresholds, review_depth: int) -> JsonObject:
    """The game's stored result: the review's depth and per side the summary and whether it is a signal (full depth only)."""
    rows = samples(moves, positions, times, thresholds)
    result: JsonObject = {"version": FORMAT_VERSION, "review_depth": review_depth}
    for side in SIDES:
        summary = side_summary([row for row in rows if row.color == side])
        summary["signal"] = review_depth >= REVIEW_DEPTH and engine_match_signal(summary, thresholds)
        result[side] = summary
    return result


def review_context(summary: Mapping[str, object]) -> str:
    """The review request's context code: "engine_match:<share in %>:<counted positions>"."""
    share = summary["share"]
    assert isinstance(share, float)
    return f"engine_match:{round(share * 100)}:{summary['positions']}"


async def _thinking_times(db: AsyncSession, game: Game) -> dict[tuple[int, str], int | None]:
    """Thinking time by (move number, color) from the moves table; None for a premove."""
    rows = (await db.execute(select(Move.move_number, Move.player_id, Move.time_taken_ms, Move.is_premove)
                             .where(Move.game_id == game.id).order_by(Move.id))).all()
    times: dict[tuple[int, str], int | None] = {}
    for move_number, player_id, time_ms, premove in rows:
        color = "white" if player_id == game.white_player_id else "black"
        times[(move_number, color)] = None if premove else time_ms
    return times


async def evaluate_game(db: AsyncSession, game_id: int, report: JsonObject) -> JsonObject | None:
    """
    Evaluates a finished rated game between two people from its engine review `report` once (see the module) and commits:
    stores the result and asks a moderator about each side whose summary is a signal. Returns the stored result, or None
    when the game is not evaluated (not a finished rated game of two people, already evaluated, a review without a depth,
    or one that does not replay on its record).
    """
    game = await db.get(Game, game_id)
    if game is None or not game.is_rated or game.status != GameStatus.COMPLETED or game.engine_match is not None:
        return None
    players = {side: await db.get(User, player_id)
               for side, player_id in (("white", game.white_player_id), ("black", game.black_player_id))}
    if any(user is None or user.is_bot for user in players.values()):
        return None
    moves, depth = report.get("moves"), report.get("depth")
    record = read_pgn_game(game.pgn or "")
    if not isinstance(moves, list) or not moves or not isinstance(depth, int) or record is None:
        return None
    positions = replay(record.board(), [str(entry.get("uci")) for entry in moves],
                       [entry.get("best_move_uci") for entry in moves])
    if positions is None:
        logger.warning("Engine match: the review of game %s does not replay on its record", game_id)
        return None
    result = assess(moves, positions, await _thinking_times(db, game), settings.AC_THRESHOLDS, depth)
    claimed = (await db.execute(update(Game).where(Game.id == game_id, Game.engine_match.is_(None))
                                .values(engine_match=result).returning(Game.id))).scalar_one_or_none()
    if claimed is None:
        logger.info("Engine match: game %s was evaluated by another run first", game_id)
        await db.rollback()
        return None
    from src.services.moderation import flag_for_review
    # In the order of the players' ids: flag_for_review locks the player, and two games of the same two players with the
    # colours swapped, evaluated at once, must not wait on each other.
    for side, user in sorted(players.items(), key=lambda item: item[1].id if item[1] else 0):
        summary = result[side]
        if not summary["signal"] or user is None or user.is_cheater:
            continue
        if await flag_for_review(db, user, game_id, context=review_context(summary)):
            logger.warning("Fair Play review requested: user %s after game %s (engine match %s of %s positions)",
                           user.id, game_id, summary["matched"], summary["positions"])
    await db.commit()
    return result


def _sweep_window(moment: datetime, grace: timedelta = RETRY_GRACE) -> Select[tuple[int]]:
    """The games the sweep looks at: rated, completed, not a simulation, between two people, unevaluated, finished between
    RETRY_WINDOW and grace before moment. The caller adds whether the review is stored."""
    white, black = aliased(User), aliased(User)
    return (
        select(Game.id).join(white, white.id == Game.white_player_id).join(black, black.id == Game.black_player_id)
        .where(Game.is_rated.is_(True), Game.status == GameStatus.COMPLETED, Game.is_simulation.is_(False),
               Game.engine_match.is_(None), white.is_bot.is_(False), black.is_bot.is_(False),
               Game.finished_at >= moment - RETRY_WINDOW, Game.finished_at < moment - grace)
    )


async def count_unreviewed(db: AsyncSession, now: datetime | None = None) -> int:
    """
    How many games of the sweep's window the background review never reached (no stored review): the sweep cannot
    evaluate them, as it makes no engine pass (step 3 of task 58.1 - counted, so a dropped review queue shows up).
    """
    window = _sweep_window(now or datetime.now(UTC)).where(Game.analysis_json.is_(None)).subquery()
    return int(await db.scalar(select(func.count()).select_from(window)) or 0)


async def unreviewed_ids(db: AsyncSession, now: datetime | None = None, limit: int = REREVIEW_SCAN) -> list[int]:
    """
    The games count_unreviewed counts that finished more than REREVIEW_GRACE ago, newest first, as plain ids for the
    re-review run (step 4). The caller ends its session before it goes to Redis and the broker.
    """
    return list((await db.execute(
        _sweep_window(now or datetime.now(UTC), REREVIEW_GRACE).where(Game.analysis_json.is_(None))
        .order_by(Game.finished_at.desc(), Game.id.desc()).limit(limit)
    )).scalars())


def rereview_room(queue_length: int | None, fuse: int) -> int:
    """
    How many re-reviews a run may send (step 4): none when the analysis queue's length is unknown (Redis cannot say, and
    the marks would fail too); the whole batch with the engine fuse off (fuse 0 or less: no review ever runs lighter);
    otherwise as many as leave the queue at most half the fuse, never more than REREVIEW_BATCH - the batch itself never
    turns the fuse on for players' own reviews, and the other half takes the reviews that arrive before it starts.
    """
    if queue_length is None:
        return 0
    if fuse <= 0:
        return REREVIEW_BATCH
    return max(0, min(REREVIEW_BATCH, fuse // 2 - queue_length))


def rereview_key(game_id: int) -> str:
    """The Redis key of a game's re-review mark (REREVIEW_SPACING)."""
    return f"{REREVIEW_KEY_PREFIX}{game_id}"


async def evaluate_missed(db: AsyncSession, now: datetime | None = None,
                          limit: int = RETRY_BATCH) -> tuple[int, int, int]:
    """
    Evaluates the games the background review stored but whose engine match was never written (see the module): newest
    first, each in its own transaction (evaluate_game commits; whatever a game leaves open - a skip's reads, a failure -
    is rolled back before the next); a failure of one is logged, and the others go on. The result is claimed atomically,
    so a game the review evaluates at the same moment is still reported once. Returns (evaluated, failed, skipped): a
    skipped game has nothing to evaluate (a review without a depth, stale, unreadable or not replaying).
    """
    ids = list((await db.execute(
        _sweep_window(now or datetime.now(UTC)).where(Game.analysis_json.is_not(None))
        .order_by(Game.finished_at.desc(), Game.id.desc()).limit(limit)
    )).scalars())
    await db.rollback()   # the list is plain ids: no transaction stays open between the games
    evaluated = failed = skipped = 0
    for game_id in ids:
        try:
            if await _evaluate_stored(db, game_id) is not None:
                evaluated += 1
            else:
                skipped += 1
        except SoftTimeLimitExceeded:
            raise  # the task's time is up: not one game's failure to carry on past until the hard kill
        except Exception:
            failed += 1
            logger.exception("Engine match retry failed for game %s", game_id)
        finally:
            # A failed statement leaves the PostgreSQL transaction aborted (every later game would fail on it), and a skip
            # leaves its reads open: each game ends here. After a commit this is a no-op.
            await db.rollback()
            # The next game reads its players afresh: the worker's sessions keep objects past a commit.
            db.expunge_all()
    return evaluated, failed, skipped


async def _evaluate_stored(db: AsyncSession, game_id: int) -> JsonObject | None:
    """evaluate_game over the game's stored review, when it is current for the game's record."""
    stored = (await db.execute(select(Game.analysis_json, Game.pgn).where(Game.id == game_id))).one_or_none()
    if stored is None or stored.analysis_json is None:
        return None
    try:
        report = json.loads(stored.analysis_json)
    except ValueError:
        return None
    if not is_current_analysis(report, stored.pgn or ""):
        return None
    return await evaluate_game(db, game_id, report)

