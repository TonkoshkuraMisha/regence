# --- FILE: src/services/anticheat.py ---
"""
Anti-cheat from move telemetry: after a game it evaluates the rhythm of play and changes the player's trust factor.

Data source: table moves — time per move by the server clock, window focus loss and premoves (from the client).
The main signal is an even "machine" rhythm: an average move time inside the engine pacing window with a small spread
(two tiers of the coefficient of variation). Window focus loss is reported by the client and can be forged, so on its own
it does not penalise, but only strengthens the penalty when the rhythm already looks like an engine (three tiers of the
focus-loss share and a combo with a very even rhythm). A premove is excluded from the rhythm only if the server itself
sees an almost instant move (trusted_premove).

All numbers - the tiers, the penalties, the minimum of moves and the review threshold - come from
settings.AC_THRESHOLDS (src/core/anticheat_thresholds.py): on the server they live in .env, not in git (task 41.17),
so the code says how the detector works but not where its edges are.

Result: the penalty is subtracted from users.trust_factor (starts at 100); below review_trust_below a review
request goes to the moderators' queue (src/services/moderation.py). The is_cheater flag is never set here: only a
moderator marks a player (owner decision 7.5, task 35.5 - timing and focus signals can be forged, a false mark would
close arenas and leaderboards to an honest player). A game
is evaluated once (games.telemetry_evaluated_at, set by the evaluation's own commit: a failed evaluation leaves the game
unmarked, a committed one keeps the mark - task 39.212 d). Nothing evaluates a game again by itself: the only caller,
game_state._after_finish, runs it once and logs a failure, so a failed evaluation's penalty is lost (cold audit 29.12,
task 39.229; a pass over unmarked finished games is task 39.230). Calling evaluate_game_telemetry
again still evaluates an unmarked game once.
The game's row and the players' rows (in the order of their
ids) are locked after every Redis read of the evaluation. Engine requests
from the player's address during a
game are a signal, never a penalty: they are counted per requesting account, the game's telemetry_summary keeps the total
(engine_requests_same_ip) and the number of accounts (engine_accounts_same_ip), and when one account made
review_same_ip_engine_requests of them a moderator gets a review request with context same_ip_engine:N, N - that
account's requests (task 42.12; per account since 39.58, so a class behind one school address does not flood the queue).
Several accounts together reach a moderator only at the higher review_same_ip_engine_total (context
same_ip_engine_total:<requests>:<accounts>): rotating accounts does not hide a whole game of help, at the price that a
very busy class may sometimes be reviewed - a signal for a human, never a penalty.
Called when a game finishes (src/services/game_state.py). Also there the per-side rhythm summary is written to
games.telemetry_summary (telemetry_summary): the raw moves are kept only RETENTION_DAYS (src/services/telemetry_retention.py).
"""

import logging
import math
from datetime import UTC, datetime

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from src.core.anticheat_thresholds import AntiCheatThresholds
from src.core.types import JsonObject
from src.models.game import Game
from src.models.move import Move
from src.models.user import User

logger = logging.getLogger(__name__)

# Fewer moves after the opening than this - the focus-loss share is taken over all of the player's moves.
MIN_POST_OPENING_MOVES = 3


def trusted_premove(client_flag: object, server_elapsed_ms: int) -> bool:
    """
    A premove excludes a move from the rhythm analysis, so the client flag is accepted only if the server
    itself sees an almost instant move (no longer than settings.AC_PREMOVE_MAX_ELAPSED_MS, 600 ms by default). Otherwise a
    cheater
    could mark all moves as premoves.
    """
    from src.core.config import settings

    return bool(client_flag) and int(server_elapsed_ms) <= settings.AC_PREMOVE_MAX_ELAPSED_MS


async def _claim_evaluation(db: AsyncSession, game_id: int, now: datetime) -> bool:
    """
    True if the game is evaluated for the first time: games.telemetry_evaluated_at is set now, in the evaluation's own
    transaction (task 39.212 d). The conditional UPDATE locks the game's row, so a second evaluation at the same moment
    waits and then finds the mark; a failed commit takes the mark back with everything else, and a commit that went
    through keeps it - the Redis marker before was given back on any commit error, even when the commit had succeeded.
    """
    claimed = await db.scalar(update(Game).where(Game.id == int(game_id), Game.telemetry_evaluated_at.is_(None))
                              .values(telemetry_evaluated_at=now).returning(Game.id)
                              .execution_options(synchronize_session=False))
    return claimed is not None


def _thresholds() -> AntiCheatThresholds:
    """The current thresholds block (read on every call so a test or a reloaded setting takes effect)."""
    from src.core.config import settings

    return settings.AC_THRESHOLDS


def calculate_blur_ratio(moves: list[Move]) -> float:
    """
    Computes the share of moves with window focus loss (window_blurred_before_move == True) after the opening
    (opening_move_cutoff). If fewer than MIN_POST_OPENING_MOVES moves follow it, all of the player's moves are evaluated.
    """
    if not moves:
        return 0.0

    cutoff = _thresholds().opening_move_cutoff
    post_opening = [m for m in moves if (m.move_number or 0) > cutoff]
    target_moves = post_opening if len(post_opening) >= MIN_POST_OPENING_MOVES else moves

    blurred_count = sum(1 for m in target_moves if bool(m.window_blurred_before_move))
    return round(blurred_count / len(target_moves), 4)


def calculate_timing_cv(moves: list[Move]) -> tuple[float, float]:
    """
    Computes the coefficient of variation of move times (CV = std_dev / mean),
    excluding premoves (is_premove == True) and moves without a recorded time. Returns (cv, mean_time_ms).
    If there are fewer than three such moves — (1.0, 0.0): no penalty is applied for these values.
    """
    normal_times = [
        float(m.time_taken_ms)
        for m in moves
        if not bool(m.is_premove) and (m.time_taken_ms or 0) > 0
    ]

    if len(normal_times) < 3:
        return 1.0, 0.0

    # The times are filtered by > 0, so the mean is strictly positive and the division is safe.
    mean_time = sum(normal_times) / len(normal_times)
    variance = sum((t - mean_time) ** 2 for t in normal_times) / len(normal_times)
    std_dev = math.sqrt(variance)
    return round(std_dev / mean_time, 4), round(mean_time, 1)


def compute_telemetry_penalty(moves: list[Move]) -> JsonObject:
    """
    Computes the trust-factor penalty from the Tab-Switch and Timing Variance patterns for one player's moves in one
    game. Returns the penalty and the measured values (share of moves with focus loss, variation and average move time).
    Fewer than min_moves moves - penalty 0. Thresholds and weights: settings.AC_THRESHOLDS.
    """
    t = _thresholds()
    if len(moves) < t.min_moves:
        return {
            "penalty": 0,
            "blur_ratio": 0.0,
            "timing_cv": 1.0,
            "mean_time_ms": 0.0,
        }

    blur_ratio = calculate_blur_ratio(moves)
    timing_cv, mean_time_ms = calculate_timing_cv(moves)

    # The main signal is the move rhythm measured by the server (time_taken_ms is the server time
    # between moves). Window focus loss is reported by the client and can be forged in both directions,
    # so on its own it does not penalise (otherwise honest players with a second monitor suffer)
    # and only strengthens the penalty when the server rhythm already looks like an engine.
    timing_penalty = 0
    is_engine_pacing = t.pacing_min_ms <= mean_time_ms <= t.pacing_max_ms
    if is_engine_pacing:
        if timing_cv <= t.cv_strong:
            timing_penalty = t.penalty_strong
        elif timing_cv <= t.cv_weak:
            timing_penalty = t.penalty_weak

    blur_penalty = 0
    if timing_penalty > 0:
        if blur_ratio >= t.blur_high:
            blur_penalty = t.penalty_blur_high
        elif blur_ratio >= t.blur_mid:
            blur_penalty = t.penalty_blur_mid
        elif blur_ratio >= t.blur_low:
            blur_penalty = t.penalty_blur_low
        if blur_ratio >= t.combo_blur and timing_cv <= t.combo_cv:
            blur_penalty += t.penalty_combo

    penalty = timing_penalty + blur_penalty

    return {
        "penalty": penalty,
        "blur_ratio": blur_ratio,
        "timing_cv": timing_cv,
        "mean_time_ms": mean_time_ms,
    }


# The review-request context for engine requests from the player's address (moderation.flag_for_review, task 42.12).
SAME_IP_ENGINE_CONTEXT = "same_ip_engine"
# The same signal reached by several accounts together: "same_ip_engine_total:<requests>:<accounts>" (task 39.58).
SAME_IP_ENGINE_TOTAL_CONTEXT = "same_ip_engine_total"


def telemetry_summary(game: Game, moves: list[Move]) -> dict[str, JsonObject]:
    """
    Telemetry summary of a game by side ({"white": ..., "black": ...}) — what remains in games.telemetry_summary
    after the raw moves are deleted (src/services/telemetry_retention.py): number of moves and premoves, the largest network
    delay and the compute_telemetry_penalty values (penalty, focus-loss share, variation and average move time).
    """
    summary: dict[str, JsonObject] = {}
    for color, player_id in (("white", game.white_player_id), ("black", game.black_player_id)):
        own = [m for m in moves if m.player_id == player_id]
        summary[color] = {
            "moves": len(own),
            "premoves": sum(1 for m in own if m.is_premove),
            "max_lag_ms": max((int(m.network_lag_ms or 0) for m in own), default=0),
            **compute_telemetry_penalty(own),
        }
    return summary


async def evaluate_game_telemetry(db: AsyncSession, game_id: int, force: bool = False) -> dict[int, JsonObject]:
    """
    Analyses the telemetry of a finished game for both players,
    lowers user.trust_factor on anomalies and files a review request when it falls below review_trust_below.
    Idempotent by game_id (a repeated call for the same game does not penalise the player twice: the mark
    games.telemetry_evaluated_at, claimed in the database - so with Redis down the game is still evaluated once, the
    engine-request signal then counting no requests); force=True penalises again and also sets the mark when it was not
    set, so a later normal call does not penalise a third time. Moves are taken from the moves table.
    Returns for each player the measured values, the number of engine requests from their address during the game, the
    trust factor and the flag; no game or no moves — {}.
    """
    game = await db.get(Game, game_id)
    if not game:
        return {}

    result = await db.execute(
        select(Move).where(Move.game_id == game_id).order_by(Move.id.asc())
    )
    all_moves = list(result.scalars().all())
    if not all_moves:
        return {}

    from src.api.fair_play import engine_requesters_during_game

    # Network reads first, before the game's row or any player's is locked (owner's review of 11.12.2026: a Redis round
    # trip under the lock); the claim below locks the game's row.
    players = {game.white_player_id, game.black_player_id, *(move.player_id for move in all_moves)}
    requesters_of = {player_id: await engine_requesters_during_game(game_id, player_id) for player_id in players}
    # The mark and the penalties are one commit (task 39.212 d): any failure before it - an error in flagging, a cancelled
    # task at shutdown, the commit itself - rolls the mark back with the rest, so the game stays unmarked and a later call
    # (none runs by itself yet - task 39.230) penalises it once. The
    # rollback is explicit: the caller (game_state._after_finish) goes on with the same session and commits the arena's
    # follow-up, which would otherwise commit the mark with half the penalties.
    try:
        claimed = await _claim_evaluation(db, game_id, datetime.now(UTC))
        report = await _apply_evaluation(db, game, all_moves, requesters_of, already_evaluated=not (claimed or force))
        await db.commit()
    except BaseException:
        await db.rollback()
        raise
    return report


async def _apply_evaluation(db: AsyncSession, game: Game, all_moves: list[Move],
                            requesters_of: dict[int, dict[int, int]], already_evaluated: bool) -> dict[int, JsonObject]:
    """
    The body of evaluate_game_telemetry after its mark is claimed (without commit): the summary, then for each player
    the penalty under the row's lock and the engine-request signal. requesters_of - each player's engine requesters
    during the game, read from Redis by the caller before any row was locked; rows are locked in the order of their ids.
    """
    game_id = game.id
    # The summary goes first: the raw moves will be deleted by the retention task after RETENTION_DAYS, while the summary stays
    # with the game.
    game.telemetry_summary = telemetry_summary(game, all_moves)

    moves_by_player: dict[int, list[Move]] = {
        game.white_player_id: [],
        game.black_player_id: [],
    }
    for move in all_moves:
        moves_by_player.setdefault(move.player_id, []).append(move)

    report: dict[int, JsonObject] = {}
    colors = {game.white_player_id: "white", game.black_player_id: "black"}

    # Rows are locked in the order of their ids: two games of the same two players evaluated at once (colours swapped)
    # would otherwise lock A then B and B then A - a deadlock.
    for player_id in sorted(moves_by_player):
        player_moves = moves_by_player[player_id]
        metrics = compute_telemetry_penalty(player_moves)
        penalty = 0 if already_evaluated else metrics["penalty"]

        user = await db.get(User, player_id)
        # A bot plays with an engine by definition: its pacing is not a fair-play signal (house bots, task 41.36).
        if not user or user.is_bot:
            continue

        if penalty > 0:
            # Read-modify-write under the row's lock (task 43.13, P2-10): two games of the player evaluated at once both
            # read the same trust factor and one penalty was lost.
            user = (await db.execute(select(User).where(User.id == player_id).with_for_update(key_share=True)
                                     .execution_options(populate_existing=True))).scalar_one()
            user.trust_factor = max(0, int(user.trust_factor) - penalty)
            if user.trust_factor < _thresholds().review_trust_below and not user.is_cheater:
                # Only a review request (one open at a time): a moderator decides on the mark (task 35.5).
                from src.services.moderation import flag_for_review
                await flag_for_review(db, user, game_id)
                logger.warning(
                    "Fair Play review requested: user %s (id=%s) after game %s (trust_factor=%s, blur=%.2f, cv=%.2f)",
                    user.username,
                    user.id,
                    game_id,
                    user.trust_factor,
                    metrics["blur_ratio"],
                    metrics["timing_cv"],
                )

        # Engine requests by another account from the player's address during the game: only a signal for
        # review — different people may share a network, so there is no penalty for it. It stays in the game's summary
        # and, from review_same_ip_engine_requests on, reaches a moderator (task 42.12: it used to be only logged).
        requesters = requesters_of[player_id]
        engine_requests, top_requests = sum(requesters.values()), max(requesters.values(), default=0)
        color = colors.get(player_id)
        if color is not None and game.telemetry_summary is not None:
            game.telemetry_summary = {**game.telemetry_summary, color: {
                **game.telemetry_summary[color], "engine_requests_same_ip": engine_requests,
                "engine_accounts_same_ip": len(requesters)}}
        if engine_requests and not already_evaluated:
            logger.warning(
                "Fair Play signal: %s engine request(s) by %s account(s) from the address of user %s (id=%s) during game %s",
                engine_requests, len(requesters), user.username, user.id, game_id,
            )
            # One account's requests, not the sum: many classmates asking a little each are not an accomplice. The sum
            # has its own, higher bar, so rotating accounts below the first one does not hide a whole game of help.
            context = None
            if top_requests >= _thresholds().review_same_ip_engine_requests:
                context = f"{SAME_IP_ENGINE_CONTEXT}:{top_requests}"
            elif engine_requests >= _thresholds().review_same_ip_engine_total:
                context = f"{SAME_IP_ENGINE_TOTAL_CONTEXT}:{engine_requests}:{len(requesters)}"
            if context is not None and not user.is_cheater:
                from src.services.moderation import flag_for_review
                await flag_for_review(db, user, game_id, context=context)

        report[player_id] = {
            **metrics,
            "engine_requests_same_ip": engine_requests,
            "trust_factor": user.trust_factor,
            "is_cheater": user.is_cheater,
        }
    return report
