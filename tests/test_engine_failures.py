"""
An engine that dies or hangs is a busy refusal on every path (task 39.103, the rest of 39.98): the tablebase fallback,
"Find the mate", a bot's candidate analysis, the Fischer bot and the puzzle margin check turn ENGINE_FAILURES into
EngineFailedError inside the pool's with block - the pool drops the process, the player gets 503 engine_busy with
Retry-After (not a 500, not a silently weaker bot move) and a background task retries. The trainers' opponent level
holds when the tablebase server is down: the engine's evaluation of every legal move goes through the same choose.
A guard keeps every new engine call in src/services on the same rule. CI has no Stockfish: engines and pools are doubles.
"""

import ast
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace

import chess
import chess.engine
import httpx
import pytest

from src.services import chess960 as c960
from src.services import mate_finder, personal_puzzles, tablebase
from src.services.bots import BOT_INSTANCES
from src.services.bots import base as bots_base
from src.services.engine_pool import EngineFailedError, engine_failure_is_busy

SERVICES = Path(__file__).resolve().parent.parent / "src" / "services"
KQK = "8/8/8/4k3/8/8/8/KQ6 w - - 0 1"
KQK_DEFENDING = "8/8/8/4k3/8/8/8/KQ6 b - - 0 1"
MIDDLEGAME = "r1bq1rk1/pp2bppp/2n1pn2/3p4/2PP4/2N1PN2/PP3PPP/R2QKB1R w KQ - 0 20"


class _DyingEngine:
    """An engine whose process dies on the first command, the way an OOM-killed Stockfish does."""

    id = {"name": "Stockfish 17"}

    def analyse(self, *_args, **_kwargs):
        raise chess.engine.EngineTerminatedError("engine process died unexpectedly (exit code: -9)")

    def play(self, *_args, **_kwargs):
        raise chess.engine.EngineTerminatedError("engine process died unexpectedly (exit code: -9)")


def _dying_acquire(dropped: list[type[BaseException]]):
    """acquire() of a pool double: hands out _DyingEngine and records what its with block ended with, like EnginePool."""

    @contextmanager
    def acquire(*_args, **_kwargs):
        try:
            yield _DyingEngine()
        except BaseException as exc:
            dropped.append(type(exc))
            raise

    return acquire


def _dying_pool(module, monkeypatch) -> list[type[BaseException]]:
    """Points module's engine lookups at a dying pool; returns the list of what the pool saw."""
    dropped: list[type[BaseException]] = []
    monkeypatch.setattr(module, "resolve_stockfish_path", lambda *a, **k: "stockfish")
    monkeypatch.setattr(module, "get_engine_pool", lambda _path: SimpleNamespace(acquire=_dying_acquire(dropped)))
    return dropped


@pytest.fixture
def tables_down(monkeypatch):
    async def down(fen: str) -> dict:
        raise httpx.ConnectTimeout("timed out")

    monkeypatch.setattr(tablebase, "_fetch", down)


def _assert_busy(answer) -> None:
    assert answer.status_code == 503 and answer.json()["detail"]["code"] == "engine_busy"
    assert answer.headers["Retry-After"] == "5"


def test_the_helper_turns_an_engine_failure_into_the_busy_refusal():
    with pytest.raises(EngineFailedError) as caught, engine_failure_is_busy("a test"):
        raise TimeoutError("no answer")
    assert isinstance(caught.value.__cause__, TimeoutError)
    with pytest.raises(ValueError), engine_failure_is_busy("a test"):  # not an engine failure: left alone
        raise ValueError("other")


def test_a_tablebase_fallback_whose_engine_dies_is_a_503(client, tables_down, monkeypatch):
    dropped = _dying_pool(tablebase, monkeypatch)
    _assert_busy(client.post("/api/v1/analysis/tablebase", json={"fen": KQK}))
    assert dropped == [EngineFailedError]  # the pool sees the failure and terminates the process


def test_a_mate_search_whose_engine_dies_is_a_503(client, monkeypatch):
    dropped = _dying_pool(mate_finder, monkeypatch)
    _assert_busy(client.post("/api/v1/analysis/find-mate", json={"fen": KQK, "moves": 3}))
    assert dropped == [EngineFailedError]


def test_a_fischer_bot_whose_engine_dies_is_a_503(client, monkeypatch):
    dropped = _dying_pool(c960, monkeypatch)
    _assert_busy(client.post("/api/v1/chess960/move", json={"number": 518, "moves": [], "move": "e2e4"}))
    assert dropped == [EngineFailedError]


def test_a_fischer_analysis_whose_engine_dies_raises_the_busy_refusal(monkeypatch):
    dropped = _dying_pool(c960, monkeypatch)
    with pytest.raises(EngineFailedError):
        c960.evaluate_positions([c960.start_board(518).fen(shredder=True)])
    assert dropped == [EngineFailedError]


def test_a_bot_whose_engine_dies_answers_503_not_a_weaker_move(client, monkeypatch):
    """It used to fall back to the static evaluation silently: a calibrated bot suddenly playing a 2-ply material move."""
    dropped: list[type[BaseException]] = []
    monkeypatch.setattr(bots_base, "_engine", lambda *_a, **_k: _dying_acquire(dropped)())
    bot = BOT_INSTANCES["morphy"]
    monkeypatch.setattr(bot, "stockfish_path", __file__)  # an existing file stands for the engine binary
    monkeypatch.setattr(bot, "_explicit_stockfish_path", None)
    _assert_busy(client.post("/api/v1/bots/move", json={"bot_id": "morphy", "fen": MIDDLEGAME}))
    assert dropped and set(dropped) == {EngineFailedError}


def test_a_puzzle_check_whose_engine_dies_raises_the_busy_refusal_the_task_retries(monkeypatch):
    dropped = _dying_pool(personal_puzzles, monkeypatch)
    with pytest.raises(EngineFailedError):
        personal_puzzles.top_two(chess.Board(MIDDLEGAME))
    assert dropped == [EngineFailedError]


class _MultiPvEngine:
    """An engine double with MultiPV: lines (uci, score for the mover), best first, as Stockfish orders them."""

    def __init__(self, lines: list[tuple[str, chess.engine.Score]]):
        self.lines, self.multipv = lines, []

    def analyse(self, board, limit, multipv=None):
        self.multipv.append(multipv)
        infos = [
            {"score": chess.engine.PovScore(score, board.turn), "pv": [chess.Move.from_uci(uci)]} for uci, score in self.lines
        ]
        return infos if multipv is not None else infos[0]


def _multipv_pool(monkeypatch, engine: _MultiPvEngine) -> None:
    @contextmanager
    def acquire(*_args, **_kwargs):
        yield engine

    monkeypatch.setattr(tablebase, "resolve_stockfish_path", lambda: "stockfish")
    monkeypatch.setattr(tablebase, "get_engine_pool", lambda _path: SimpleNamespace(acquire=acquire))


class _AlwaysTheOther:
    """A level's random source that never rolls the best candidate and takes the first of the others."""

    def random(self) -> float:
        return 0.99

    def choice(self, seq):
        return seq[0]


async def test_a_weak_defender_stays_weak_when_the_tablebase_server_is_down(client, tables_down, monkeypatch):
    """Task 39.103: the fallback used to return the engine's best line before the level was looked at."""
    board = chess.Board(KQK_DEFENDING)
    engine = _MultiPvEngine(
        [("e5d5", chess.engine.Mate(-9)), ("e5d6", chess.engine.Mate(-4)), ("e5f6", chess.engine.Mate(-3))]
    )
    _multipv_pool(monkeypatch, engine)
    novice = await tablebase.probe(board, "novice", rng=_AlwaysTheOther())
    assert novice["source"] == "engine" and novice["best"]["uci"] == "e5d6"  # not the longest resistance
    assert engine.multipv == [board.legal_moves.count()]  # every legal move evaluated
    perfect = await tablebase.probe(board, "perfect", rng=_AlwaysTheOther())
    assert perfect["best"]["uci"] == "e5d5"  # the longest resistance
    assert perfect["best"]["category"] is None and perfect["best"]["dtm"] is None  # estimates are not shown as exact


async def test_a_weak_attacker_never_gives_the_win_away_on_the_fallback(client, tables_down, monkeypatch):
    engine = _MultiPvEngine([("b1f1", chess.engine.Mate(3)), ("b1b5", chess.engine.Mate(5)), ("b1h7", chess.engine.Cp(0))])
    _multipv_pool(monkeypatch, engine)
    answer = await tablebase.probe(chess.Board(KQK), "novice", rng=_AlwaysTheOther())
    assert answer["best"]["uci"] == "b1b5"  # a slower win, never the drawing move
    assert answer["category"] == "win"


def test_fallback_moves_read_the_engine_lines_as_a_tablebase_list():
    board = chess.Board(KQK)
    lines = [
        {"score": chess.engine.PovScore(chess.engine.Mate(2), board.turn), "pv": [chess.Move.from_uci("b1b5")]},
        {"score": chess.engine.PovScore(chess.engine.Cp(-500), board.turn), "pv": [chess.Move.from_uci("b1b2")]},
        {"score": chess.engine.PovScore(chess.engine.Mate(-1), board.turn), "pv": []},
    ]
    assert tablebase.fallback_moves(lines) == [
        {"uci": "b1b5", "category": "loss", "dtm": -3, "dtz": None},
        {"uci": "b1b2", "category": "win", "dtm": None, "dtz": None},
    ]


# Engine calls whose failures are handled another way: the name lookup asks for no search (engine.id is read at start).
_EXEMPT = {"engine_info.py"}


def _unguarded_engine_blocks() -> list[str]:
    """
    Every with statement in src/services that takes an engine (pool.acquire(...) or the bots' _engine(...)) must also
    enter engine_failure_is_busy, or catch ENGINE_FAILURES in its body (move_check, analysis_service).
    """
    found: list[str] = []
    for path in sorted(SERVICES.rglob("*.py")):
        if path.name in _EXEMPT or path.name == "engine_pool.py":
            continue
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if not isinstance(node, ast.With):
                continue
            calls = [item.context_expr for item in node.items if isinstance(item.context_expr, ast.Call)]
            names = {
                call.func.attr if isinstance(call.func, ast.Attribute) else getattr(call.func, "id", "") for call in calls
            }
            if not names & {"acquire", "_engine"}:
                continue
            caught = any(
                isinstance(inner, ast.Name) and inner.id == "ENGINE_FAILURES" for stmt in node.body for inner in ast.walk(stmt)
            )
            if "engine_failure_is_busy" not in names and not caught:
                found.append(f"{path.relative_to(SERVICES.parent.parent)}:{node.lineno}")
    return found


def test_every_engine_call_turns_a_failure_into_the_busy_refusal():
    assert _unguarded_engine_blocks() == []
