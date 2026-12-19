"""
The engine's error policy (task 45.8, findings D-1, D-4, D-5 and D-7 of the second cold pass of 08.12.2026): a busy pool
is a refusal the caller can act on, never a silently weaker answer.
- a bot move with every engine busy answers 503 engine_busy (it used to play a 2-ply material-only move after the 10 s
  wait, outside the bot's calibrated strength);
- a draw offer to a bot with every engine busy answers 503 engine_busy, not a server error (500);
- a tournament game whose simulation meets a busy pool is released, so the task's retry plays it at once instead of
  waiting out the claim timeout;
- an engine that dies on a draw offer or a position evaluation is 503 engine_busy too, and the pool drops it (39.98);
- every engine search in src/ carries a time limit (python-chess applies its timeout only to a Limit with time);
- an engine that starts but cannot be configured is closed, not leaked.
CI has no Stockfish binary: the engine and the pool are replaced by doubles that raise the pool's own errors.
"""

import ast
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace

import chess
import chess.engine
import pytest

from src.models.tournament import TournamentGame
from src.services import analysis_service as analysis_service_module
from src.services import move_check
from src.services import tournament_simulation as sim
from src.services.bots import BOT_INSTANCES
from src.services.bots import base as bots_base
from src.services.engine_pool import EngineBusyError, EngineFailedError, EnginePool, EngineUnavailableError

SRC = Path(__file__).resolve().parent.parent / "src"
# A middlegame no opening book knows, so the bot has to ask the engine.
MIDDLEGAME = "r1bq1rk1/pp2bppp/2n1pn2/3p4/2PP4/2N1PN2/PP3PPP/R2QKB1R w KQ - 0 20"
API = "/api/v1/bots"
BOT_ID = "morphy"


@pytest.fixture
def busy_pool(monkeypatch):
    """Every engine of the pool is busy: taking one raises EngineBusyError, as EnginePool.acquire does after its wait."""

    @contextmanager
    def busy(*_args, **_kwargs):
        raise EngineBusyError("All chess engines are busy")
        yield  # pragma: no cover - never reached

    monkeypatch.setattr(bots_base, "_engine", busy)
    bot = BOT_INSTANCES[BOT_ID]
    monkeypatch.setattr(bot, "stockfish_path", __file__)          # an existing file stands for the engine binary
    monkeypatch.setattr(bot, "_explicit_stockfish_path", None)


def test_a_bot_move_with_every_engine_busy_is_a_503_not_a_weaker_move(client, busy_pool):
    answer = client.post(f"{API}/move", json={"bot_id": BOT_ID, "fen": MIDDLEGAME})
    assert answer.status_code == 503 and answer.json()["detail"]["code"] == "engine_busy"
    assert answer.headers["Retry-After"] == "5"


def test_a_draw_offer_with_every_engine_busy_is_a_503_not_a_server_error(client, monkeypatch):
    def busy(_board):
        raise EngineBusyError("All chess engines are busy")

    monkeypatch.setattr(move_check, "engine_evaluate", busy)
    answer = client.post(f"{API}/draw-offer", json={"bot_id": BOT_ID, "fen": MIDDLEGAME, "bot_color": "black"})
    assert answer.status_code == 503 and answer.json()["detail"]["code"] == "engine_busy"


class _DyingEngine:
    """An engine whose process dies on the first command, the way an OOM-killed Stockfish does."""

    id = {"name": "Stockfish 17"}

    def analyse(self, *_args, **_kwargs):
        raise chess.engine.EngineTerminatedError("engine process died unexpectedly (exit code: -9)")


def _dying_pool(dropped: list[type[BaseException]]):
    """A pool double that hands out _DyingEngine and records what its with block ended with, like EnginePool.acquire."""
    @contextmanager
    def acquire(*_args, **_kwargs):
        try:
            yield _DyingEngine()
        except BaseException as exc:
            dropped.append(type(exc))
            raise

    return SimpleNamespace(acquire=acquire)


def test_a_draw_offer_whose_engine_dies_is_a_503_not_a_server_error(client, monkeypatch):
    """Task 39.98: move_check caught only EngineUnavailableError, so a dead engine was a 500 here and in the mentor."""
    dropped: list[type[BaseException]] = []
    monkeypatch.setattr(move_check, "resolve_stockfish_path", lambda *a, **k: __file__)
    monkeypatch.setattr(move_check, "get_engine_pool", lambda _path: _dying_pool(dropped))
    monkeypatch.setattr(move_check, "_ENGINE_VERSIONS", {})          # no cached evaluation answers for the engine
    answer = client.post(f"{API}/draw-offer", json={"bot_id": BOT_ID, "fen": MIDDLEGAME, "bot_color": "black"})
    assert answer.status_code == 503 and answer.json()["detail"]["code"] == "engine_busy"
    assert dropped == [EngineFailedError]                             # the pool sees the failure and drops the engine


def test_a_position_evaluation_whose_engine_dies_is_a_503_not_a_server_error(client, monkeypatch):
    """The follow-up of task 39.97: analyze_position caught only EngineUnavailableError as well."""
    dropped: list[type[BaseException]] = []
    monkeypatch.setattr(analysis_service_module, "resolve_stockfish_path", lambda *a, **k: __file__)
    monkeypatch.setattr(analysis_service_module, "get_engine_pool", lambda _path: _dying_pool(dropped))
    answer = client.post("/api/v1/analysis/position", json={"moves": ["e4"]})
    assert answer.status_code == 503 and answer.json()["detail"]["code"] == "engine_busy"
    assert dropped == [EngineFailedError]


@pytest.mark.asyncio
async def test_a_simulated_game_that_meets_a_busy_pool_is_released_for_the_retry(client, db_session, token_user_1):
    bots = [{"kind": "bot", "id": b} for b in ("morphy", "philidor", "staunton")]
    created = client.post("/api/v1/tournaments", headers={"Authorization": f"Bearer {token_user_1}"},
                          json={"format": "round_robin", "size": 4, "participants": bots}).json()
    game_id = next(g["id"] for g in created["games"]
                   if g["round"] == 1 and created["my_seat"] not in (g["white_seat"], g["black_seat"]))

    def busy_game(_white, _black):
        raise EngineBusyError("All chess engines are busy")

    with pytest.raises(EngineBusyError):
        await sim.simulate(db_session, game_id, play=busy_game)
    tgame = await db_session.get(TournamentGame, game_id)
    await db_session.refresh(tgame)
    assert tgame.started_at is None and tgame.result is None
    assert await sim.claim(db_session, game_id)  # the retry can take it at once


def _limits_without_time() -> list[str]:
    """Every chess.engine.Limit(...) call in src/ that has no time= keyword: 'file:line'."""
    found = []
    for path in SRC.rglob("*.py"):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "Limit"
                    and not any(keyword.arg == "time" for keyword in node.keywords)):
                found.append(f"{path.relative_to(SRC.parent)}:{node.lineno}")
    return found


def test_every_engine_search_has_a_time_limit():
    assert _limits_without_time() == []


def test_an_engine_that_cannot_be_configured_is_closed_not_leaked(monkeypatch, tmp_path):
    binary = tmp_path / "stockfish"
    binary.write_text("")
    closed: list[str] = []

    class Unconfigurable:
        options: dict = {"Hash": chess.engine.Option("Hash", "spin", 16, 1, 1024, None)}

        def configure(self, _options):
            raise chess.engine.EngineTerminatedError("the engine died during setup")

        def quit(self):
            closed.append("quit")

        def close(self):
            closed.append("close")

    monkeypatch.setattr(chess.engine.SimpleEngine, "popen_uci", staticmethod(lambda _path: Unconfigurable()))
    with pytest.raises(EngineUnavailableError):
        EnginePool(str(binary), size=1, acquire_timeout_s=0.1)._spawn()
    assert closed
