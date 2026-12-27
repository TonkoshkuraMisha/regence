# --- FILE: src/services/tablebase.py ---
"""
Endgame tablebases (task 14.4): the tablebase API at settings.TABLEBASE_URL - in development the open lichess server
(tablebase.lichess.ovh, up to 7 pieces), in production our own tablebase server with the same API (DEPLOY). Only the
position (FEN) goes to the third-party server - no player data; the client introduces itself with a generic name
(ATTRIBUTION, "External services"). The answer is cached in the process's memory (tablebases do not change), at most
CACHE_MAX_ENTRIES positions, the least recently used dropped first (task 39.202: the Redis cache kept every position a
player sent for 30 days, so a script sending new endgame positions could fill Redis; it held only the fields probe reads).

The result is from the point of view of the side to move: category (win / draw / loss and their "cursed" variants by the
50 move rule), dtm and dtz in plies (lichess returns them that way), the best move is the first in the response list
(lichess sorts moves from best for the side to move).

Fallback path (task 1 of the 18.11 plan): the tablebase server did not answer within TIMEOUT_S or answered with an error -
the position is evaluated by Stockfish from the pool (engine_pool, depth FALLBACK_DEPTH), so that the trainer does not
fail. The answer is then marked source="engine": dtm and dtz are unknown (null), the category is by evaluation
(engine_category): mate or an advantage from ENGINE_WIN_CP - win / loss, no more than ENGINE_DRAW_CP - draw, between them -
maybe-win / maybe-loss (the client does not end the game in this corridor). The engine answer is not cached: the tablebases
may become available again. No engine either - the former refusal tablebase_unavailable. An engine that dies or hangs is
EngineFailedError (task 39.103): 503 engine_busy, as for a busy pool, not a 500.

The trainers' computer side at a chosen strength (task 48.26): with a level, "best" is not the tablebase's first move but
the reply src/services/endgame_opponent.choose picks from the whole move list for that level. With ignore_fifty the
50-move rule is left out: the half-move clock is set to zero before the lookup and the "cursed" categories become plain
wins and losses (the mating-technique trainer plays on past 50 moves, to show where the rule would stop a game).
The level holds on the fallback path too (task 39.103): the engine then evaluates every legal move (MultiPV), each gets a
tablebase-style category and distance to mate from its evaluation (fallback_moves), and the same choose picks the reply -
a weak level never turns into the engine's best play because the tablebase server is down.

Called by probe from POST /analysis/tablebase (src/api/analysis.py). The cache key is the FEN without the move number.
"""

import asyncio
import logging
import random
from collections import OrderedDict

import chess
import chess.engine
import httpx

from src.core.config import settings
from src.core.errors import DomainError
from src.core.types import JsonObject
from src.services import endgame_opponent
from src.services.bots.base import resolve_stockfish_path
from src.services.engine_pool import EngineUnavailableError, engine_failure_is_busy, get_engine_pool

logger = logging.getLogger(__name__)

# How long to wait for the tablebase server: a player must not wait for an opponent's answer longer - after that the engine
# computes.
TIMEOUT_S = 1.5
# The tablebases do not cover more pieces on the board - refusal tablebase_too_many_pieces.
MAX_PIECES = 7
# Most positions the answer cache of one process keeps (task 39.202); a few KB each, the least recently used goes first.
CACHE_MAX_ENTRIES = 2048
# The fields of a tablebase answer (and of each of its moves) that probe and endgame_opponent read; the rest is dropped.
ANSWER_FIELDS = ("category", "dtm", "dtz")
MOVE_FIELDS = ("uci", "category", "dtm", "dtz")
_CACHE: OrderedDict[str, JsonObject] = OrderedDict()


def _compact(data: JsonObject) -> JsonObject:
    """Only the fields probe uses of a tablebase answer: its result and its moves' uci, result and distances."""
    moves = [{field: move.get(field) for field in MOVE_FIELDS} for move in data.get("moves") or []
             if isinstance(move, dict)]
    return {**{field: data.get(field) for field in ANSWER_FIELDS}, "moves": moves}


def _cached(key: str) -> JsonObject | None:
    data = _CACHE.get(key)
    if data is not None:
        _CACHE.move_to_end(key)
    return data


def _remember(key: str, data: JsonObject) -> JsonObject:
    """Keeps a compact answer, dropping the least recently used past CACHE_MAX_ENTRIES; returns the compact one."""
    _CACHE[key] = compact = _compact(data)
    _CACHE.move_to_end(key)
    while len(_CACHE) > CACHE_MAX_ENTRIES:
        _CACHE.popitem(last=False)
    return compact
# Generic client name for the third-party server (without player data).
USER_AGENT = "regence-endgame-trainer"
# Depth of the fallback calculation: in an endgame of up to seven pieces it is enough to find mate and tell a win from a draw.
FALLBACK_DEPTH = 18
# Time cap of the fallback calculation, s (task 45.8): python-chess times out a search only when its Limit has a time, and
# this one is reachable by guests whenever the online tablebase is slow.
FALLBACK_TIME_S = 2.0
# An engine evaluation (centipawns, for the side to move) of at least this is a win, of at most minus this is a loss.
ENGINE_WIN_CP = 400
# By absolute value no more than this - a draw. Between ENGINE_DRAW_CP and ENGINE_WIN_CP the verdict is unreliable -
# maybe-win / maybe-loss.
ENGINE_DRAW_CP = 50


async def _fetch(fen: str) -> JsonObject:
    """
    A request to the tablebase API at settings.TABLEBASE_URL, the answer is JSON as in lichess. A network or status error -
    httpx.HTTPError (replaced in tests).
    """
    async with httpx.AsyncClient(timeout=TIMEOUT_S, headers={"User-Agent": USER_AGENT}) as client:
        response = await client.get(settings.TABLEBASE_URL, params={"fen": fen})
        response.raise_for_status()
        answer: JsonObject = response.json()
        return answer


def engine_category(score: chess.engine.Score) -> str:
    """Category of a position for the side to move by the engine evaluation (thresholds - ENGINE_WIN_CP and ENGINE_DRAW_CP)."""
    mate = score.mate()
    if mate is not None:
        return "win" if mate > 0 else "loss"
    cp = score.score() or 0
    if cp >= ENGINE_WIN_CP:
        return "win"
    if cp <= -ENGINE_WIN_CP:
        return "loss"
    if abs(cp) <= ENGINE_DRAW_CP:
        return "draw"
    return "maybe-win" if cp > 0 else "maybe-loss"


def fallback_moves(infos: list[chess.engine.InfoDict]) -> list[JsonObject]:
    """
    The engine's MultiPV lines as a tablebase move list (pure; the order of the lines is kept): uci, the category for the
    opponent after the move (engine_category of the evaluation from the opponent's side) and dtm - the plies to mate
    counted from the position before the move, signed for the opponent as the tablebase signs it (negative - the
    opponent gets mated), None without a mate in sight. Only its order matters (endgame_opponent's longest resistance and
    fastest win); dtz stays None: the engine does not count it.
    """
    moves: list[JsonObject] = []
    for info in infos:
        pv = info.get("pv")
        if not pv:
            continue
        mover = info["score"].relative
        mate = mover.mate()
        dtm = None if mate is None else (-(2 * mate - 1) if mate > 0 else -2 * mate)
        moves.append({"uci": pv[0].uci(), "category": engine_category(-mover), "dtm": dtm, "dtz": None})
    return moves


def _engine_probe(board: chess.Board, level: str | None, rng: random.Random) -> JsonObject:
    """
    Fallback engine answer in the probe format (synchronous - called in a thread). With a level every legal move is
    evaluated and endgame_opponent.choose picks the reply; without one the engine's best line is the answer. No binary -
    EngineUnavailableError; an engine that fails - EngineFailedError.
    """
    path = resolve_stockfish_path()
    if not path:
        raise EngineUnavailableError("stockfish not found")
    limit = chess.engine.Limit(depth=FALLBACK_DEPTH, time=FALLBACK_TIME_S)
    with get_engine_pool(path).acquire() as engine, engine_failure_is_busy("a tablebase fallback"):
        if level is None:
            infos = [engine.analyse(board, limit)]
        else:
            infos = engine.analyse(board, limit, multipv=max(1, board.legal_moves.count()))
    moves = fallback_moves(infos)
    chosen = moves[0] if level is None or not moves else endgame_opponent.choose(board, moves, level, rng)
    best = None
    if chosen:
        move = chess.Move.from_uci(str(chosen["uci"]))
        if move in board.legal_moves:
            best = {"uci": chosen["uci"], "san": board.san(move), "category": None, "dtm": None, "dtz": None}
    return {"category": engine_category(infos[0]["score"].relative), "dtm": None, "dtz": None, "best": best,
            "source": "engine"}


async def probe(board: chess.Board, level: str | None = None, ignore_fifty: bool = False,
                rng: random.Random | None = None) -> JsonObject:
    """
    {category, dtm, dtz, best: {uci, san, category, dtm, dtz} | None, source} for the side to move. source is
    "tablebase" (an exact tablebase answer) or "engine" (the tablebase server is unavailable, see the module description).
    level - the computer side's strength (endgame_opponent.LEVELS): "best" is its reply; None - the tablebase's best move.
    ignore_fifty - the 50-move rule is left out (see the module description). rng - the random source of the level.
    """
    if len(board.piece_map()) > MAX_PIECES:
        raise DomainError("tablebase_too_many_pieces", max=MAX_PIECES)
    if ignore_fifty:
        board = board.copy(stack=False)
        board.halfmove_clock = 0
    fen = board.fen()
    # The full-move number does not change a tablebase answer; the half-move clock does (the 50-move rule decides
    # "cursed" and "maybe" wins), so only the number is left out of the key (task 45.18: every move number was its own
    # cache entry).
    key = " ".join(fen.split()[:5])
    data = _cached(key)
    if data is None:
        try:
            data = await _fetch(fen)
        except (httpx.HTTPError, ValueError) as exc:
            logger.warning("Tablebase request failed, falling back to the engine: %s", exc)
            try:
                return await asyncio.to_thread(_engine_probe, board.copy(stack=False), level, rng or random.Random())
            except EngineUnavailableError as engine_exc:
                raise DomainError("tablebase_unavailable") from engine_exc
        data = _remember(key, data)
    moves = data.get("moves") or []
    if level is None:
        chosen = moves[0] if moves else None
    else:
        chosen = endgame_opponent.choose(board, moves, level, rng or random.Random(), ignore_fifty)
    best = None
    if chosen:
        move = chess.Move.from_uci(chosen["uci"])
        if move in board.legal_moves:
            best = {"uci": chosen["uci"], "san": board.san(move),
                    "category": endgame_opponent.plain_category(chosen.get("category"), ignore_fifty),
                    "dtm": chosen.get("dtm"), "dtz": chosen.get("dtz")}
    return {"category": endgame_opponent.plain_category(data.get("category"), ignore_fifty), "dtm": data.get("dtm"),
            "dtz": data.get("dtz"), "best": best, "source": "tablebase"}
