"""
Engine match of a finished rated game (task 58.1, TD-29): how often each player chose the engine's first line in
positions where the choice was real, read from the game's own engine review - no second engine pass, so the engine budget
does not grow (the review itself goes through the pool, src/services/analysis_service.py).

Which positions count (POSITION RULES, `counted`): past the opening (move number above AC_THRESHOLDS.opening_move_cutoff:
an opening is played from memory), with at least MIN_CHOICES legal moves (a forced reply proves nothing), with the
evaluation before the move known, no mate announced and within engine_match_decided_cp of equality (in a decided
position many moves win and the first line is no sign of help), and with the review's best move known. A counted move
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

Once per game: the result is written by a conditional UPDATE (WHERE engine_match IS NULL) in the same transaction as the
review request, so a review computed twice (a retried task, a second worker) evaluates and reports the game once. A light
review (depth 7 under a long queue) only matches less - it cannot raise a share - so it is evaluated as it is. A game the
background review never reached (the worker down) is not evaluated yet.

Data: the review report (games.analysis_json moves: move_number, color, uci, best_move_uci, cp_loss, eval_cp after the
move, mate, phase), the game record (games.pgn: the start board for the legal-move counts), the moves table (time_taken_ms,
is_premove by move number and player), users (is_bot, is_cheater).
"""

from __future__ import annotations

import logging
from collections.abc import Mapping, Sequence
from dataclasses import dataclass

import chess
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from src.core.anticheat_thresholds import AntiCheatThresholds
from src.core.config import settings
from src.core.types import JsonObject
from src.models.game import Game, GameStatus
from src.models.move import Move
from src.models.user import User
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


@dataclass(frozen=True, slots=True)
class Sample:
    """One reviewed move of a side: whether it is counted (see the module), whether it matched, and its loss and time."""

    color: str
    phase: str
    counted: bool
    matched: bool
    cp_loss: int
    time_ms: int | None


def legal_counts(board: chess.Board, ucis: Sequence[str]) -> list[int] | None:
    """The number of legal moves before each move of `ucis` played from `board`; None when a move is not legal there."""
    counts = []
    for uci in ucis:
        try:
            move = chess.Move.from_uci(uci)
        except ValueError:
            return None
        if move not in board.legal_moves:
            return None
        counts.append(board.legal_moves.count())
        board.push(move)
    return counts


def samples(moves: Sequence[JsonObject], choices: Sequence[int], times: Mapping[tuple[int, str], int | None],
            thresholds: AntiCheatThresholds) -> list[Sample]:
    """
    The review's moves as samples (pure rules, see the module). `choices` are the legal-move counts before each move,
    `times` the thinking time by (move number, color) - None for a premove, absent when the telemetry has no row.
    """
    out = []
    before: tuple[int | None, int | None] = (None, None)   # (eval_cp, mate) before the move, White's view
    for entry, legal in zip(moves, choices, strict=True):
        eval_before, mate_before = before
        best = entry.get("best_move_uci")
        counted = (int(entry["move_number"]) > thresholds.opening_move_cutoff and legal >= MIN_CHOICES
                   and eval_before is not None and mate_before is None
                   and abs(eval_before) <= thresholds.engine_match_decided_cp and best is not None)
        color = str(entry["color"])
        out.append(Sample(color=color, phase=str(entry.get("phase") or ""), counted=counted, matched=entry["uci"] == best,
                          cp_loss=int(entry.get("cp_loss") or 0), time_ms=times.get((int(entry["move_number"]), color))))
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


def assess(moves: Sequence[JsonObject], choices: Sequence[int], times: Mapping[tuple[int, str], int | None],
           thresholds: AntiCheatThresholds) -> JsonObject:
    """The game's stored result: per side the summary and whether it is a signal."""
    rows = samples(moves, choices, times, thresholds)
    result: JsonObject = {"version": FORMAT_VERSION}
    for side in SIDES:
        summary = side_summary([row for row in rows if row.color == side])
        summary["signal"] = engine_match_signal(summary, thresholds)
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
    Evaluates a finished rated game from its engine review `report` once (see the module) and commits: stores the result
    and asks a moderator about each human side whose summary is a signal. Returns the stored result, or None when the game
    is not evaluated (not a finished rated game, already evaluated, or a review that does not replay on its record).
    """
    game = await db.get(Game, game_id)
    if game is None or not game.is_rated or game.status != GameStatus.COMPLETED or game.engine_match is not None:
        return None
    moves = report.get("moves")
    record = read_pgn_game(game.pgn or "")
    if not isinstance(moves, list) or not moves or record is None:
        return None
    choices = legal_counts(record.board(), [str(entry.get("uci")) for entry in moves])
    if choices is None:
        logger.warning("Engine match: the review of game %s does not replay on its record", game_id)
        return None
    thresholds = settings.AC_THRESHOLDS
    result = assess(moves, choices, await _thinking_times(db, game), thresholds)
    claimed = (await db.execute(update(Game).where(Game.id == game_id, Game.engine_match.is_(None))
                                .values(engine_match=result).returning(Game.id))).scalar_one_or_none()
    if claimed is None:   # another run stored it first: that run reports
        await db.rollback()
        return None
    from src.services.moderation import flag_for_review
    for side, player_id in (("white", game.white_player_id), ("black", game.black_player_id)):
        summary = result[side]
        if not summary["signal"]:
            continue
        user = await db.get(User, player_id)
        if user is None or user.is_bot or user.is_cheater:
            continue
        await flag_for_review(db, user, game_id, context=review_context(summary))
        logger.warning("Fair Play review requested: user %s after game %s (engine match %s of %s positions)",
                       player_id, game_id, summary["matched"], summary["positions"])
    await db.commit()
    return result
