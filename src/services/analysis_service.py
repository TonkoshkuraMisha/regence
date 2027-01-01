# --- FILE: src/services/analysis_service.py ---
"""
Engine analysis of a game: evaluation of every move, classification, accuracy of each side.

How it is computed: the game is walked move by move, the position before and after the move is evaluated by Stockfish from the
pool
(src/services/engine_pool.py; depth 10, at most 0.06 s per position, the evaluation is clamped to +-2000 centipawns);
if the binary is missing or fails to start — by the static evaluator (static_board_eval_cp from bots/base.py). An engine
that fails in the middle of the pass fails the whole review with EngineFailedError (a 503 or a retried task, task 39.97):
a review partly computed by the static evaluator is never labelled with the engine's name or saved. The report records
the search depth (`depth`; none for the static evaluator): the engine match reads it (src/services/engine_match.py). The
move's loss in centipawns gives a class: up to 10 or the move matched the engine's first line — best, up to 45 — good, up to 95
—
inaccuracy (?!), up to 199 — mistake (?), from 200 — blunder (??). A side's accuracy (0-100 %) is the mean of the accuracies of
its moves (calculate_move_accuracy). Coach comments (src/services/coach.py) are added to the moves — only
when a real engine did the computing.

Where it is stored: the finished analysis is games.analysis_json; it is valid while the format version
(ANALYSIS_FORMAT_VERSION) and the move count match. It is computed in the background after the game (src/worker/tasks.py) or on
a button press. A review the static evaluator made because an installed engine did not start is answered but never
stored, and a stored one is stale (is_fallback_review, task 39.177): where an engine is installed, a stored review is
the engine's.
Analysis of a game in progress is forbidden — it would work as a hint (GameNotFinishedError). Games from other sites
are analysed by evaluate_pgn, and their analysis is saved by the calling module (src/services/game_import.py).

Also here: the entry point for the coach's advice, hint and move check (AnalysisService.advise / hint / check_move),
which use the shared evaluation cache src/services/move_check.py.
"""

import asyncio
import contextlib
import json
import logging
import math
import os
from typing import Any, TypeGuard

import chess
import chess.engine
import chess.pgn
from celery.exceptions import SoftTimeLimitExceeded
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from src.core.errors import DomainError, DomainValueError
from src.core.types import JsonObject
from src.db.session import end_reads
from src.models.game import Game, GameStatus
from src.models.user import User
from src.services import move_check
from src.services.bots.base import resolve_stockfish_path, static_board_eval_cp
from src.services.coach import comment_for_move
from src.services.engine_pool import (
    ENGINE_FAILURES,
    EngineFailedError,
    EngineUnavailableError,
    get_engine_pool,
    is_light_analysis,
)
from src.services.game_engine import board_from_start_fen, read_pgn_game

logger = logging.getLogger(__name__)


def classify_move_by_cp_loss(cp_loss: int, is_best_move: bool = False) -> tuple[str, str]:
    """
    Classifies a move by centipawn loss (cp_loss):
    - Best: 0..10 cp (or an exact match with the engine's first line)
    - Good: 11..45 cp
    - Inaccuracy (?!): 46..95 cp
    - Mistake (?): 96..199 cp
    - Blunder (??): >= 200 cp
    Returns a pair (class name, sign): the sign of the best move is "!", of a good move — an empty string.
    """
    loss = max(0, int(cp_loss))
    if is_best_move or loss <= 10:
        return "Best", "!"
    if loss <= 45:
        return "Good", ""
    if loss <= 95:
        return "Inaccuracy", "?!"
    if loss < 200:
        return "Mistake", "?"
    return "Blunder", "??"


def calculate_move_accuracy(cp_loss: int) -> float:
    """
    Single-move accuracy formula (0..100%) based on centipawn loss: a decaying exponential, 0 cp — 100 %, 100 cp —
    about 66 %, 200 cp — about 43 %.
    """
    loss = max(0.0, float(cp_loss))
    raw = 103.1668 * math.exp(-0.004 * loss) - 3.1669
    return round(max(0.0, min(100.0, raw)), 1)


def calculate_accuracy(cp_losses: list[int]) -> float:
    """
    Computes a player's overall accuracy in a game (0..100%) from the list of centipawn losses: the arithmetic mean of the
    accuracies
    of individual moves. An empty list (the side had no moves) — 100.
    """
    if not cp_losses:
        return 100.0
    per_move = [calculate_move_accuracy(loss) for loss in cp_losses]
    return round(sum(per_move) / len(per_move), 1)


PHASES = ("opening", "middlegame", "endgame")
# Opening — the first 10 moves (by board move number) while the board is not yet an endgame. Endgame is one of two things:
# no queens and each side has at most 8 points of pieces — a rook with a minor piece
# (src/services/positional.is_endgame), or both sides' pieces together are at most ENDGAME_TOTAL_MATERIAL points
# (26 — for example, two rooks and a minor piece per side). Points — positional.PIECE_POINTS: knight and bishop — 3,
# rook — 5, queen — 9; pawns and kings are not counted. Everything else is middlegame.
OPENING_MOVES = 10
ENDGAME_TOTAL_MATERIAL = 26


def game_phase(board: chess.Board) -> str:
    """Game phase in the position before the move: a code from PHASES. The endgame check goes first, before move counting."""
    from src.services.positional import PIECE_POINTS, is_endgame

    total = sum(len(board.pieces(pt, color)) * points
                for pt, points in PIECE_POINTS.items() for color in chess.COLORS)
    if is_endgame(board) or total <= ENDGAME_TOTAL_MATERIAL:
        return "endgame"
    return "opening" if board.fullmove_number <= OPENING_MOVES else "middlegame"


def format_eval_display(eval_white_cp: int, mate_white: int | None = None) -> str:
    """Formats an evaluation from White's point of view for the EvalBar scale (+1.4, -0.8, M3, -M2)."""
    if mate_white is not None and mate_white != 0:
        return f"M{mate_white}" if mate_white > 0 else f"-M{abs(mate_white)}"
    pawns = eval_white_cp / 100.0
    sign = "+" if pawns > 0 else ""
    return f"{sign}{pawns:.1f}"


# Version of the analysis_json format. 2 — every move has a coach comment ("coach", task 11.2). A cache of a different
# version is considered stale and is recomputed on the next analysis request.
ANALYSIS_FORMAT_VERSION = 2

# The engine label of a review computed by the static evaluator (static_board_eval_cp) instead of Stockfish.
STATIC_ENGINE_LABEL = "Static Fallback Evaluator"


def is_fallback_review(report: object) -> bool:
    """
    The static evaluator made this review although an engine binary is installed: the engine did not start
    (EngineUnavailableError - a failed spawn under memory pressure, a pool closed by a stopping worker), and the review
    fell back so that a player who asked still gets one (task 39.177). Such a review is answered but never stored, a
    stored one is stale (is_current_analysis), and a background review is retried instead: its scores are not the
    engine's, it has no coach comments, and personal puzzles and a bot's rival errors would be built from it. Where no
    binary is installed the static review is the only one there is, and it is kept. The binary is looked up only for a
    static review, so an engine review costs no file system call.
    """
    return (isinstance(report, dict) and report.get("engine") == STATIC_ENGINE_LABEL
            and resolve_stockfish_path() is not None)


def attach_coach_comments(start_board: chess.Board, moves_report: list[JsonObject], best_moves_uci: list[str | None]) -> None:
    """
    Coach comments for the analysis moves (in place, in moves_report[i]["coach"]). best_moves_uci[i] is the engine's best move
    in the position before move i, best_moves_uci[i + 1] is the opponent's best reply after it.
    """
    board = start_board.copy(stack=False)
    for idx, item in enumerate(moves_report):
        move = chess.Move.from_uci(item["uci"])
        reply = best_moves_uci[idx + 1] if idx + 1 < len(best_moves_uci) else None
        item["coach"] = comment_for_move(board, move, item["best_move_uci"], reply, item["classification"])
        board.push(move)


def _evaluate_board_sequence_sync(pgn_text: str, depth: int = 10) -> JsonObject:
    """
    Synchronous pass over all positions of the game with Stockfish or the static fallback evaluator; called in a separate
    thread (evaluate_pgn). The engine is taken from the pool once for the whole game and returned to the pool when the pass
    ends; one that failed on a position is terminated by the pool instead, and the pass raises EngineFailedError.
    Returns a report: format version, engine name, side totals ("white", "black") and a list of moves ("moves") with the
    evaluation
    after the move, loss, class, phase and coach comment. An unreadable PGN — DomainValueError pgn_parse_failed.
    """
    pgn_game = read_pgn_game(pgn_text)
    if pgn_game is None:
        raise DomainValueError("pgn_parse_failed")

    board = pgn_game.board()
    start_board = board.copy(stack=False)
    mainline_moves = list(pgn_game.mainline_moves())

    sf_path = resolve_stockfish_path()
    engine = None
    engine_label = STATIC_ENGINE_LABEL
    engine_stack = contextlib.ExitStack()

    if sf_path and os.path.exists(sf_path):
        # EngineBusyError is deliberately not caught: under load a 503 (asked again shortly) is better than the static
        # evaluator's review in Stockfish's place.
        try:
            engine = engine_stack.enter_context(get_engine_pool(sf_path).acquire())
            engine_label = engine.id.get("name", "Stockfish")
        except EngineUnavailableError as exc:
            # The static evaluator steps in so that a player who asked still gets a review; such a review is never
            # stored, and a background review retries instead (is_fallback_review, task 39.177).
            logger.warning("Failed to start Stockfish (%s), using fallback: %s", sf_path, exc)
            engine = None

    # Evaluations of each position from White's point of view (index 0 = starting position)
    evals_white_cp: list[int] = []
    mates_white: list[int | None] = []
    best_moves_uci: list[str | None] = []

    def eval_single_board(b: chess.Board) -> tuple[int, int | None, str | None]:
        """
        Evaluation of one position for White: centipawns, "mate in N" (or None) and the best move. Mate and game end are
        determined without the engine (mate on the board — +-10000 and "mate" +-1, draw — 0); otherwise the engine
        computes, and without an engine at all - the static evaluator (the best move is the one after which the static
        evaluation is higher). An engine that fails on a position ends the pass with EngineFailedError (task 39.97): its
        scores are not comparable with the static evaluator's, so a mix would invent mistakes, and the review would be
        saved under the engine's name.
        """
        if b.is_checkmate():
            mate_val = -1 if b.turn == chess.WHITE else 1
            cp_val = -10000 if b.turn == chess.WHITE else 10000
            return cp_val, mate_val, None
        if b.is_game_over():
            return 0, None, None

        if engine is not None:
            try:
                info = engine.analyse(b, chess.engine.Limit(depth=depth, time=0.06))
                if isinstance(info, list):
                    info = info[0]
                pov_white = info["score"].white()
                mate = pov_white.mate()
                cp = pov_white.score(mate_score=10000) or 0
                cp = max(-2000, min(2000, int(cp)))
                pv = info.get("pv")
                best_uci = pv[0].uci() if pv else None
                return cp, mate, best_uci
            except Exception as exc:  # a dead, hung or confused engine: the whole review is retried with a fresh one
                logger.warning("Engine evaluation failed mid-review at %s: %r", b.fen(), exc)
                raise EngineFailedError("Engine failed during the review") from exc

        # Fallback without the Stockfish binary
        best_uci = None
        best_side_score = -100000.0
        for candidate in b.legal_moves:
            b_copy = b.copy()
            b_copy.push(candidate)
            sc = static_board_eval_cp(b_copy, b.turn)
            if sc > best_side_score:
                best_side_score = sc
                best_uci = candidate.uci()

        white_cp = int(static_board_eval_cp(b, chess.WHITE))
        white_cp = max(-2000, min(2000, white_cp))
        return white_cp, None, best_uci

    # The with block (not try/finally close()) hands a failure to the pool's acquire(), which then terminates the engine
    # instead of putting a process stopped mid-command back in the pool (task 39.97).
    with engine_stack:
        cp0, mate0, best0 = eval_single_board(board)
        evals_white_cp.append(cp0)
        mates_white.append(mate0)
        best_moves_uci.append(best0)

        san_list: list[str] = []
        uci_list: list[str] = []
        colors: list[str] = []
        move_numbers: list[int] = []
        phases: list[str] = []

        for mv in mainline_moves:
            colors.append("white" if board.turn == chess.WHITE else "black")
            # The move number is taken from the board: a game from an arbitrary position may start
            # not with the first move and with a Black move.
            move_numbers.append(board.fullmove_number)
            phases.append(game_phase(board))
            san_list.append(board.san(mv))
            uci_list.append(mv.uci())
            board.push(mv)
            cp_i, mate_i, best_i = eval_single_board(board)
            evals_white_cp.append(cp_i)
            mates_white.append(mate_i)
            best_moves_uci.append(best_i)

    moves_report: list[JsonObject] = []
    white_losses: list[int] = []
    black_losses: list[int] = []

    counts = {
        "white": {"Best": 0, "Good": 0, "Inaccuracy": 0, "Mistake": 0, "Blunder": 0},
        "black": {"Best": 0, "Good": 0, "Inaccuracy": 0, "Mistake": 0, "Blunder": 0},
    }

    for idx, uci_played in enumerate(uci_list):
        mover_color = colors[idx]
        before_white_cp = evals_white_cp[idx]
        after_white_cp = evals_white_cp[idx + 1]
        after_mate = mates_white[idx + 1]
        recommended_uci = best_moves_uci[idx]

        if mover_color == "white":
            cp_loss = max(0, before_white_cp - after_white_cp)
        else:
            cp_loss = max(0, after_white_cp - before_white_cp)

        is_exact_best = recommended_uci is not None and recommended_uci == uci_played
        if is_exact_best:
            cp_loss = 0
        # For accuracy — the same loss as in the single-move analysis: the engine's best move loses nothing, even if the
        # evaluations
        # of neighbouring positions diverged because of depth (such noise used to lower accuracy).
        (white_losses if mover_color == "white" else black_losses).append(cp_loss)

        label, symbol = classify_move_by_cp_loss(cp_loss, is_best_move=is_exact_best)
        counts[mover_color][label] += 1

        moves_report.append({
            "ply": idx + 1,
            "move_number": move_numbers[idx],
            "color": mover_color,
            "san": san_list[idx],
            "uci": uci_played,
            "eval_cp": after_white_cp,
            "eval_display": format_eval_display(after_white_cp, after_mate),
            "mate": after_mate,
            "best_move_uci": recommended_uci,
            "cp_loss": cp_loss,
            "classification": label,
            "symbol": symbol,
            "phase": phases[idx],
        })

    def phase_accuracy(color: str) -> dict[str, float | None]:
        """A side's accuracy by phase (task B.5); a phase without its moves — None."""
        result: dict[str, float | None] = {}
        for phase in PHASES:
            losses = [m["cp_loss"] for m in moves_report if m["color"] == color and m["phase"] == phase]
            result[phase] = calculate_accuracy(losses) if losses else None
        return result

    def build_side_summary(losses: list[int], side_counts: dict[str, int], color: str) -> JsonObject:
        """Side total: accuracy for the game and by phase, number of moves of each class and the average loss in centipawns."""
        avg_loss = round(sum(losses) / len(losses), 1) if losses else 0.0
        return {
            "accuracy": calculate_accuracy(losses),
            "phases": phase_accuracy(color),
            "best": side_counts["Best"],
            "good": side_counts["Good"],
            "inaccuracies": side_counts["Inaccuracy"],
            "mistakes": side_counts["Mistake"],
            "blunders": side_counts["Blunder"],
            "avg_cp_loss": avg_loss,
        }

    # The coach explains moves only from a real engine's evaluation: the static evaluator's "best move"
    # is sometimes bad, and advice must not be based on it.
    if engine is not None:
        attach_coach_comments(start_board, moves_report, best_moves_uci)
    else:
        for item in moves_report:
            item["coach"] = None

    return {
        "format_version": ANALYSIS_FORMAT_VERSION,
        "engine": engine_label,
        "depth": depth if engine is not None else None,   # the search depth; none for the static evaluator
        "white": build_side_summary(white_losses, counts["white"], "white"),
        "black": build_side_summary(black_losses, counts["black"], "black"),
        "moves": moves_report,
    }


class GameNotFinishedError(DomainError):
    """Analysis of a game in progress is forbidden: it would work as an engine hint for the players."""


class GameDataNotFoundError(DomainError, LookupError):
    """The game or its PGN does not exist."""


class GameGoneError(GameDataNotFoundError):
    """
    The game's row does not exist at all (deleted after its review was queued - the load-test cleanup, task 40.7): the
    background review has nothing to do, which is not a failure. The same answer to a client (pgn_not_found).
    """


_FINISHED_STATUSES = (GameStatus.COMPLETED, GameStatus.ABORTED)


def ensure_game_finished(game: Game) -> None:
    """Raises GameNotFinishedError (game_not_finished) if the game is neither finished nor aborted."""
    if game.status not in _FINISHED_STATUSES:
        raise GameNotFinishedError("game_not_finished", game_id=game.id)


def _count_mainline_plies(pgn_text: str) -> int:
    """Number of half-moves in the PGN main line; -1 for an unreadable PGN — no saved analysis will match it."""
    pgn_game = read_pgn_game(pgn_text)
    if pgn_game is None:
        return -1
    return sum(1 for _ in pgn_game.mainline_moves())


def is_current_analysis(data: object, pgn_text: str) -> TypeGuard[dict[str, Any]]:
    """
    The cache is usable: the current format version, as many moves as in the game's final PGN, and not the static
    evaluator's review where an engine is installed (is_fallback_review, task 39.177: one stored before the fix, or on a
    machine that has since got the engine, is recomputed).
    """
    return (
        isinstance(data, dict)
        and data.get("format_version") == ANALYSIS_FORMAT_VERSION
        and isinstance(data.get("moves"), list)
        and len(data["moves"]) == _count_mainline_plies(pgn_text)
        and not is_fallback_review(data)
    )


# The depth of a game review per position, and the lighter one while the analysis queue is long (the fuse, task 41.13).
REVIEW_DEPTH = 10
LIGHT_REVIEW_DEPTH = 7


async def evaluate_pgn(pgn_text: str) -> JsonObject:
    """
    Full analysis of a PGN (a played game or one from another site, task 24.1); the engine comes from the pool. Inside
    engine_pool.light_analysis the depth is LIGHT_REVIEW_DEPTH.
    """
    depth = LIGHT_REVIEW_DEPTH if is_light_analysis() else REVIEW_DEPTH
    return await asyncio.to_thread(_evaluate_board_sequence_sync, pgn_text, depth)


def may_recompute(user: User | None, game: Game) -> bool:
    """
    Whether a review may be recomputed on request (force) - one of the game's players or a moderator (task 45.18): a
    recomputation occupies a pool engine for up to a minute, so anyone else gets the stored review.
    """
    return user is not None and (user.is_moderator or user.id in (game.white_player_id, game.black_player_id))


def _replay_moves(board: chess.Board, moves: list[str]) -> None:
    """
    Plays the moves (SAN or UCI) on the board; the first unreadable or impossible one ends the list. A null move ("--",
    "0000") ends it too (task 39.249): python-chess accepts it, and the engine then got an impossible position - the
    side to move giving check - sent as a bare FEN without its history.
    """
    for move_str in moves:
        try:
            move = board.parse_san(move_str)
        except ValueError:
            try:
                move = board.parse_uci(move_str)
            except ValueError:
                break
        if not move:  # chess.Move.null() is falsy
            break
        board.push(move)


class AnalysisService:
    """
    On-demand analysis: position evaluation, advice, hint, move check and full game analysis. The single instance
    is analysis_service at the end of the module.
    """
    async def analyze_position(self, db: AsyncSession, moves: list[str], start_fen: str | None = None) -> JsonObject:
        """
        Evaluation of the position after a list of moves (SAN or UCI) from the standard setup or from start_fen: evaluation for
        White and
        the best move. The first unreadable or impossible move ends the list — the position before it is evaluated. Computed by
        Stockfish from the pool (depth 10, up to 0.1 s); without the engine — a static evaluation without a best move. A busy
        pool (EngineBusyError) or an engine failing on this position (EngineFailedError) is not caught — the route
        responds with 503 engine_busy. The db parameter is not used.
        """
        board = board_from_start_fen(start_fen)  # InvalidStartPositionError for an impossible position
        # Up to a thousand moves are replayed: CPU work in a worker thread, not on the event loop (task 45.18, D-9).
        await asyncio.to_thread(_replay_moves, board, moves)

        sf_path = resolve_stockfish_path()
        eval_cp = int(static_board_eval_cp(board, chess.WHITE))
        best_move = None

        if sf_path and not board.is_game_over():  # resolve_stockfish_path has already checked the file
            def _run_pos() -> tuple[int, str | None]:
                with get_engine_pool(sf_path).acquire() as eng:
                    try:
                        info = eng.analyse(board, chess.engine.Limit(depth=10, time=0.1))
                    except ENGINE_FAILURES as exc:  # 503 engine_busy, the engine dropped (39.97 follow-up, 39.98)
                        raise EngineFailedError("Engine failed during a position evaluation") from exc
                    if isinstance(info, list):
                        info = info[0]
                    cp = info["score"].white().score(mate_score=10000) or 0
                    pv = info.get("pv")
                    return int(cp), (pv[0].uci() if pv else None)

            try:
                eval_cp, best_move = await asyncio.to_thread(_run_pos)
            except EngineUnavailableError as exc:
                logger.warning("Stockfish unavailable, returning static evaluation: %s", exc)

        return {
            "fen": board.fen(),
            "evaluation_cp": eval_cp,
            "evaluation_pawns": round(eval_cp / 100.0, 2),
            "best_move": best_move,
        }

    async def advise(self, fen: str) -> JsonObject:
        """Coach advice for a position (task 11.2); the evaluation comes from the shared cache (src/services/move_check.py)."""
        return await move_check.advise(fen)

    async def hint(self, fen: str, step: int) -> JsonObject:
        """Tiered hint (task 11.4)."""
        return await move_check.hint(fen, step)

    async def check_move(self, fen: str, move_uci: str) -> JsonObject:
        """Move check in a game with the coach (task 11.3)."""
        return await move_check.check_move(fen, move_uci)

    async def analyze_full_game(self, db: AsyncSession, game_id: int, force: bool = False) -> JsonObject:
        """
        Full analysis of a finished game. A ready analysis is taken from games.analysis_json if it is current
        (is_current_analysis) and no recomputation is requested; otherwise the game is analysed again and the result is saved.
        A review the installed engine did not start for is answered but not saved (is_fallback_review, task 39.177), so
        a forced recompute never replaces an engine review with it. A game in progress is refused with
        GameNotFinishedError.
        """
        result = await db.execute(select(Game).where(Game.id == game_id))
        game = result.scalars().first()
        if not game:
            raise GameGoneError("pgn_not_found", game_id=game_id)
        if not game.pgn:
            raise GameDataNotFoundError("pgn_not_found", game_id=game_id)
        ensure_game_finished(game)

        # If the analysis is already stored in the DB and no recomputation is requested — return instantly from the cache
        cached_raw = getattr(game, "analysis_json", None)
        if cached_raw and not force:
            try:
                cached_data = json.loads(cached_raw)
            except json.JSONDecodeError:
                logger.warning("Stored analysis of game %s is not valid JSON; recomputing", game_id)
                cached_data = None
            if is_current_analysis(cached_data, game.pgn):
                cached_data["game_id"] = game_id
                return cached_data
            # The cache does not match the final PGN (for example, saved for an unfinished game
            # before the ban on analysing games in progress) — recompute.

        pgn = game.pgn
        # The review takes seconds to minutes of engine time: the read transaction ends first, so no pool connection is
        # held meanwhile (task 45.11); the game object stays usable for the save below.
        await end_reads(db)
        report = await evaluate_pgn(pgn)
        report["game_id"] = game_id

        if hasattr(game, "analysis_json") and not is_fallback_review(report):
            try:
                game.analysis_json = json.dumps(report, ensure_ascii=False)
                await db.commit()
            except SoftTimeLimitExceeded:
                raise  # a Celery task's time is up (task 39.98): not this step's failure to carry on past
            except Exception as exc:
                await db.rollback()
                logger.warning("Failed to save the analysis cache to the DB: %s", exc)

        return report


analysis_service = AnalysisService()
