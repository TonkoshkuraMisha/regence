# --- FILE: src/services/move_check.py ---
"""
Game with the mentor (task 11.3): checking a player's move and the shared cache of position evaluations.

`check_move` evaluates the position before and after the move (best move, best reply of the opponent), computes the loss in
centipawns and the classification - by the same rules as the full game review - and assembles the mentor's explanation
(src/services/coach.py). Whether to warn the player is decided by the client by the player's level: the server provides facts.

Engine economy: a position evaluation is cached in Redis by FEN (without move counters) for CACHE_TTL_S, and a position
the open evaluation base holds at depth ENGINE_DEPTH or more (src/services/eval_store.py, task 54.3) is answered from it
without the engine. Advice on a position,
the move check and the repeated check after a take-back do not compute the same position twice. The bot's move does not
belong here on purpose: the bot looks for a move with the engine at limited strength (UCI_Elo) and with its own style - a
full-strength evaluation would change its play.

Without Stockfish the check is unavailable (`available: false`): the static analyser's evaluation is unreliable, and
one cannot warn about "blunders" on it. Advice and a hint without the engine work, but without the best move and evaluation.

Data in Redis: ``engine:eval:{engine}:{depth}:{position}`` - the evaluation cache (JSON PositionEval, lives
CACHE_TTL_S). The engine's own name and version (its UCI ``id name``, task 35.19) is part of the key, so an engine
upgrade never serves the old build's evaluations; until this process has started the engine once its version is
unknown, and the cache is skipped for that first evaluation. Only an evaluation that reached ENGINE_DEPTH (or found a
mate) is cached (TD-37): on a starved CPU the time limit ends the search earlier, and that shallow answer serves only the
request that computed it, not every mentor and draw-offer caller for CACHE_TTL_S under a key that names the full depth.
``coach:disputes`` - the queue of disputed evaluations (a list of JSON, the last DISPUTES_KEEP). The
module writes nothing to the database. Routes - src/api/analysis.py; all are covered by the fair-play rule (unavailable
during one's own game with a human).
"""

import asyncio
import json
import logging
import time
from collections.abc import Callable
from dataclasses import asdict, dataclass, field

import chess
import chess.engine

from src.core.errors import DomainValueError
from src.core.types import JsonObject
from src.db import redis as redis_module
from src.services import eval_store
from src.services.bots.base import resolve_stockfish_path
from src.services.coach import HINT_STEPS, advice_for_position, comment_for_move, hint_for_position
from src.services.engine_pool import ENGINE_FAILURES, EngineFailedError, EngineUnavailableError, get_engine_pool
from src.services.game_engine import board_from_start_fen, legal_move

logger = logging.getLogger(__name__)

CACHE_TTL_S = 600  # a position evaluation lives in the cache for 10 minutes - enough for a game with the mentor
# Limit of one calculation: depth 12 or 0.15 s, whichever comes first. The depth is part of the cache key: when it changes
# the old evaluations are not used.
ENGINE_DEPTH = 12
ENGINE_TIME_S = 0.15
# Evaluations are clamped to +-20 pawns before computing the loss: otherwise the difference between "mate in 3" and "mate
# in 5" or between +25 and +40 would look like a gross error.
EVAL_CLAMP_CP = 2000
MATE_CP = 10_000  # conventional mate evaluation in centipawns (after clamping - the same +-2000)

# Tactics that the best move created and the played one did not: a "missed shot" (the mentor warns even on a
# small loss). Captures and an "ordinary best move" are not included.
MISSED_TACTIC_PREFIXES = (
    "coach.missed.",
    "coach.best.mate.", "coach.best.fork.", "coach.best.skewer.", "coach.best.pin_absolute.",
    "coach.best.discovered_attack.", "coach.best.discovered_check.", "coach.best.double_check.",
    "coach.best.mate_threat.", "coach.best.trapped.",
)


@dataclass(frozen=True)
class PositionEval:
    """
    Evaluation of the position from White's point of view and the best move. A mate is its own field: ``mate`` is mate in
    N (the sign says whose; 0 - the side to move is mated). ``cp_white`` of a mate is the derived +-MATE_CP, kept only so
    the loss arithmetic has one clamped number (EVAL_CLAMP_CP); code that needs to know "is it mate" reads ``mate``.
    """
    cp_white: int
    mate: int | None
    best_uci: str | None
    # The time limit ended the search before ENGINE_DEPTH without a mate in sight (TD-37): the evaluation is used for the
    # request that computed it, never cached and never stored (not part of the cache JSON or of equality).
    shallow: bool = field(default=False, compare=False)


# The engine name and version (UCI "id name") of each binary this process has started, by path: part of the cache key.
_ENGINE_VERSIONS: dict[str, str] = {}


def engine_version() -> str | None:
    """The running engine's name and version, or None while this process has not started it yet (or has no engine)."""
    sf_path = resolve_stockfish_path()
    return _ENGINE_VERSIONS.get(sf_path) if sf_path else None


def _cache_key(board: chess.Board, version: str) -> str:
    # The position without half-move and move counters: the same position is one key; spaces of the engine name go.
    return f"engine:eval:{version.replace(' ', '_')}:{ENGINE_DEPTH}:{' '.join(board.fen().split()[:4])}"


def engine_evaluate(board: chess.Board) -> PositionEval | None:
    """
    Stockfish evaluation (synchronous, via the pool). None - no engine. A finished game is evaluated without the engine: mate -
    +-MATE_CP against the side that was mated, stalemate and other draws - 0.
    """
    if board.is_checkmate():
        return PositionEval(-MATE_CP if board.turn == chess.WHITE else MATE_CP, 0, None)
    if board.is_game_over():
        return PositionEval(0, None, None)
    sf_path = resolve_stockfish_path()
    if not sf_path:
        return None
    with get_engine_pool(sf_path).acquire() as engine:
        _ENGINE_VERSIONS[sf_path] = str(engine.id.get("name") or "unknown")
        try:
            info = engine.analyse(board, chess.engine.Limit(depth=ENGINE_DEPTH, time=ENGINE_TIME_S))
        except ENGINE_FAILURES as exc:
            # A dead or hung engine (task 39.98): raised inside the with block, so the pool drops it, and as a kind of
            # EngineBusyError, so the mentor and /bots/draw-offer answer 503 engine_busy instead of a 500.
            raise EngineFailedError("Engine failed during a position check") from exc
    if isinstance(info, list):
        info = info[0]
    score = info["score"].white()
    pv = info.get("pv")
    return PositionEval(
        cp_white=int(score.score(mate_score=MATE_CP) or 0),
        mate=score.mate(),
        best_uci=pv[0].uci() if pv else None,
        shallow=score.mate() is None and int(info.get("depth") or 0) < ENGINE_DEPTH,
    )


def stored_evaluate(board: chess.Board, store: eval_store.EvalStore | None = None) -> PositionEval | None:
    """
    The position's evaluation from the open evaluation base (src/services/eval_store.py, task 54.3), when the base is on
    and its search went at least ENGINE_DEPTH deep; None otherwise. Synchronous (the file is read through mmap, a lookup
    may wait for the disk): evaluate_cached runs it in a thread. store - the base to read (a pair reads one base for both
    positions: a monthly rebuild may be opened between two get_store calls, task 54.8); None - the current one.
    """
    if board.is_game_over():  # a finished game is engine_evaluate's to score (mate, or 0 for any draw)
        return None
    store = store or eval_store.get_store()
    found = store.lookup(board) if store is not None else None
    if found is None or found.depth < ENGINE_DEPTH:
        return None
    if found.mate is not None:
        return PositionEval(MATE_CP if found.mate > 0 else -MATE_CP, found.mate, found.best_uci)
    return PositionEval(found.cp_white, None, found.best_uci)


async def evaluate_cached(board: chess.Board, *, use_base: bool = True) -> PositionEval | None:
    """
    Evaluation from the cache, from the open evaluation base (``stored_evaluate``, task 54.3: a position players already
    had searched deeply costs no engine time) or from the engine (written to the cache unless it is shallow, TD-37).
    Redis unavailable - just compute. None - no engine (EngineUnavailableError); a refusal is not written to the cache.
    A pool that stays busy raises EngineBusyError to the caller, an engine that dies or hangs on this position its kind
    EngineFailedError (task 39.98) - 503 engine_busy at the API (src/main.py) either way. The calculation runs in a
    separate thread. use_base=False skips the base: check_move compares two evaluations and takes both from one
    source (``evaluate_pair``).
    """
    version = engine_version()
    if version is not None:
        try:
            raw = await redis_module.redis_client.get(_cache_key(board, version))
            if raw:
                return PositionEval(**json.loads(raw))
        except Exception as exc:  # the cache is an optimisation, not a condition of operation
            logger.warning("Evaluation cache unavailable: %s", exc)
    if use_base:
        from_base = await asyncio.to_thread(stored_evaluate, board.copy(stack=False))
        if from_base is not None:
            return from_base
    try:
        result = await asyncio.to_thread(engine_evaluate, board.copy(stack=False))
    except EngineUnavailableError as exc:
        logger.warning("Stockfish unavailable for move check: %s", exc)
        return None
    version = engine_version()  # known now if the engine has just run
    if result is not None and not result.shallow and version is not None:
        stored = {key: value for key, value in asdict(result).items() if key != "shallow"}
        try:
            await redis_module.redis_client.set(_cache_key(board, version), json.dumps(stored), ex=CACHE_TTL_S)
        except Exception as exc:
            logger.warning("Evaluation cache unavailable: %s", exc)
    return result


async def evaluate_pair(
        before: chess.Board, after: chess.Board,
) -> tuple[PositionEval | None, PositionEval | None]:
    """
    Evaluations of the positions before and after a move from one source: both from the open evaluation base when it
    holds both, otherwise both from the cache or the engine. A loss computed from two sources would include the gap
    between a deep search of the base and the mentor's depth-ENGINE_DEPTH search, and flag a sound move.
    """
    from_base = await asyncio.to_thread(_stored_pair, before.copy(stack=False), after.copy(stack=False))
    if from_base is not None:
        return from_base
    return await evaluate_cached(before, use_base=False), await evaluate_cached(after, use_base=False)


def _stored_pair(before: chess.Board, after: chess.Board) -> tuple[PositionEval, PositionEval] | None:
    store = eval_store.get_store()  # one base for both: never one month's evaluation against the next one's
    if store is None:
        return None
    first = stored_evaluate(before, store)
    second = stored_evaluate(after, store) if first is not None else None
    return (first, second) if first is not None and second is not None else None


def _clamped(cp_white: int) -> int:
    return max(-EVAL_CLAMP_CP, min(EVAL_CLAMP_CP, cp_white))


def _parse_position(fen: str) -> chess.Board:
    """Board from the request FEN; an impossible position or an already finished game - refusal with a code."""
    board = board_from_start_fen(fen)  # invalid_fen / invalid_position
    if board.is_game_over():
        raise DomainValueError("game_already_over")
    return board


async def check_move(fen: str, move_uci: str) -> JsonObject:
    """
    Check of a player's move: loss (cp, from the point of view of the mover), classification, evaluations before and after,
    best move, best reply of the opponent, "missed shot" and the mentor's explanation.

    The loss is the difference of the clamped (EVAL_CLAMP_CP) evaluations before and after the move, not less than 0; a
    move that matches the engine's best move always gets a loss of 0. The classification is given by
    analysis_service.classify_move_by_cp_loss - the same as in the game review. A "missed shot" is when the explanation
    keys include one of MISSED_TACTIC_PREFIXES.
    """
    from src.services.analysis_service import classify_move_by_cp_loss  # without an import cycle

    board = _parse_position(fen)
    move = legal_move(board, move_uci)
    if move is None:
        raise DomainValueError("illegal_move", move=move_uci)

    after_board = board.copy(stack=False)
    after_board.push(move)
    before, after = await evaluate_pair(board, after_board)
    if before is None or after is None:
        return {"available": False}

    mover_sign = 1 if board.turn == chess.WHITE else -1
    cp_loss = max(0, mover_sign * (_clamped(before.cp_white) - _clamped(after.cp_white)))
    is_best = before.best_uci == move.uci()
    if is_best:
        cp_loss = 0
    classification, symbol = classify_move_by_cp_loss(cp_loss, is_best_move=is_best)
    # The mentor's motif detector (SEE, legal-move loops) is CPU work: in a worker thread, not on the event loop
    # (task 45.18, D-9).
    coach = await asyncio.to_thread(comment_for_move, board, move, before.best_uci, after.best_uci, classification)
    keys = [sentence["key"] for sentence in (coach or {}).get("comment", [])]
    return {
        "available": True,
        "cp_loss": cp_loss,
        "classification": classification,
        "symbol": symbol,
        # Evaluations are from the mover's point of view: the client does not need to remember whose move it was.
        "eval_before": mover_sign * _clamped(before.cp_white),
        "eval_after": mover_sign * _clamped(after.cp_white),
        "best_move_uci": before.best_uci,
        "reply_uci": after.best_uci,
        "missed_tactic": any(key.startswith(MISSED_TACTIC_PREFIXES) for key in keys),
        "coach": coach,
    }


async def advise(fen: str) -> JsonObject:
    """
    Advice on a position (task 11.2) - with the evaluation from the same cache as the move check. The evaluation is from
    White's point of view. Without the engine the advice is assembled only by rules (coach.advice_for_position), the best
    move and evaluation are None.
    """
    board = _parse_position(fen)
    evaluation = await evaluate_cached(board)
    best = evaluation.best_uci if evaluation else None
    advice = await asyncio.to_thread(advice_for_position, board, best)   # CPU work off the event loop (D-9)
    return {
        "fen": board.fen(),
        "best_move_uci": best,
        "eval_cp": _clamped(evaluation.cp_white) if evaluation else None,
        **advice,
    }


async def hint(fen: str, step: int) -> JsonObject:
    """
    Hint by steps (task 11.4), steps - coach.HINT_STEPS (3). The best move is revealed only on
    the last step. Without the engine the best move is unknown, so the second step is at once declared the last
    (``final``), and the move stays None.
    """
    board = _parse_position(fen)
    evaluation = await evaluate_cached(board)
    best = evaluation.best_uci if evaluation else None
    payload = await asyncio.to_thread(hint_for_position, board, best, step)   # CPU work off the event loop (D-9)
    final = step >= HINT_STEPS or (step == 2 and best is None)
    return {
        "fen": board.fen(),
        "step": HINT_STEPS if final else step,
        "final": final,
        "best_move_uci": best if final else None,
        **payload,
    }


DISPUTES_KEY = "coach:disputes"  # Redis list: new entries go first
DISPUTES_KEEP = 2000  # how many of the latest disputed evaluations are kept; older ones are dropped on every write


async def record_dispute(fen: str, move_uci: str, cp_loss: int | None, user_id: int | None,
                         now: Callable[[], float] = time.time) -> None:
    """
    "Disagree" with the mentor's warning: the position and move go into the queue of disputed evaluations (Redis, the last
    DISPUTES_KEEP). They are reviewed by deep analysis (scripts/dev/review_disputes.py), which is how errors in
    explanations and thresholds are found. The move is checked for legality so that the queue is not polluted. The record:
    position, move, loss shown by the client, player id (None - guest) and time (now - the injected time source, task
    39.252: tests fix it). Redis unavailable - the record is lost without a refusal.
    """
    board = _parse_position(fen)
    move = legal_move(board, move_uci)
    if move is None:
        raise DomainValueError("illegal_move", move=move_uci)
    entry = {"fen": board.fen(), "move": move.uci(), "cp_loss": cp_loss, "user_id": user_id, "at": int(now())}
    try:
        await redis_module.redis_client.lpush(DISPUTES_KEY, json.dumps(entry))
        await redis_module.redis_client.ltrim(DISPUTES_KEY, 0, DISPUTES_KEEP - 1)
    except Exception as exc:
        logger.warning("Disputed evaluations queue unavailable: %s", exc)
