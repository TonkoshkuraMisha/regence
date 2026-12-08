# --- FILE: tests/test_bot_strength.py ---
"""
Bot strength (task 10.5): Stockfish's UCI_Elo limit affects only its own move choice, so
a bot's strength is set by a reference move (the engine's move under the strength limit),
and the style chooses among moves equal to it.
"""

from contextlib import contextmanager
from types import SimpleNamespace

import chess
import chess.engine
import pytest

from src.api.bots import AVAILABLE_BOTS
from src.services import engine_pool
from src.services.bots import BOT_INSTANCES
from src.services.bots import base as bots_base
from src.services.bots.personality import BotPersonalityConfig, PersonalityBot

# A middlegame position, outside the bots' opening books.
FEN = "r2q1rk1/pp2bppp/2n1pn2/3p4/3P4/2NBPN2/PP3PPP/R2Q1RK1 w - - 0 10"
BOARD = chess.Board(FEN)
BEST, REF, NEAR, BLUNDER = (BOARD.parse_san(s) for s in ("Rc1", "g3", "a3", "Bxh7+"))
# The real function: conftest replaces it with a stub for the duration of each test.
REAL_REFERENCE_MOVE = bots_base.strength_reference_move


@pytest.fixture
def engine(monkeypatch):
    """A stub engine: MultiPV scores, the reference move and the score of a single move; it records the calls."""
    calls: dict[str, list] = {"reference": [], "score": []}

    def install(scores: dict[chess.Move, float], reference: chess.Move | None, reference_score: float = 0.0):
        monkeypatch.setattr(bots_base, "analyse_with_stockfish", lambda **kwargs: dict(scores))

        def ref(board, path, uci_elo, time_limit, lease=None):
            calls["reference"].append(uci_elo)
            return reference

        def score(board, path, move, depth, time_limit, lease=None):
            calls["score"].append(move)
            return reference_score

        monkeypatch.setattr(bots_base, "strength_reference_move", ref)
        monkeypatch.setattr(bots_base, "score_move", score)
        monkeypatch.setattr(bots_base.os.path, "exists", lambda path: True)
        return calls

    return install


def test_declared_rating_is_the_engine_strength_target():
    declared = {b["id"]: b["rating"] for b in AVAILABLE_BOTS}
    assert {bot_id: bot.uci_elo for bot_id, bot in BOT_INSTANCES.items()} == declared


def test_bot_plays_moves_as_strong_as_the_reference_not_the_best(engine):
    # The reference concedes 150 cp - within philidor's loss cap (task 41.42), so the bot plays at its level.
    engine({BEST: 150, REF: 0, NEAR: -20, BLUNDER: -400}, reference=REF)
    bot = BOT_INSTANCES["philidor"].__class__(stockfish_path="stockfish")
    played = {bot.choose_move(FEN)["uci"] for _ in range(30)}
    assert played <= {REF.uci(), NEAR.uci()}  # neither the best move (stronger than rated) nor a blunder


def test_style_may_not_upgrade_the_reference_move(engine):
    # A move 60 cp better than the reference is within half the window but stronger than the rated strength: it is not played.
    engine({BEST: 60, REF: 0, NEAR: -20}, reference=REF)
    bot = BOT_INSTANCES["anderssen"].__class__(stockfish_path="stockfish")
    assert {bot.choose_move(FEN)["uci"] for _ in range(30)} <= {REF.uci(), NEAR.uci()}


def test_reference_outside_multipv_is_scored_separately(engine):
    # A weaker reference move within the strength's loss cap (task 41.42): the bot plays at that level.
    calls = engine({BEST: 50, NEAR: 40}, reference=BLUNDER, reference_score=-60)
    bot = BOT_INSTANCES["morphy"].__class__(stockfish_path="stockfish")
    assert bot.choose_move(FEN)["uci"] == BLUNDER.uci()
    assert calls["score"] == [BLUNDER]
    assert calls["reference"] == [bot.uci_elo]


def test_a_reference_move_that_drops_material_is_not_followed(engine):
    # Task 41.42: a 2300 bot followed its strength limit's slip and hung a rook. Losing more than reference_loss_cap to the
    # best candidate, the reference move is not played; the window stands at best - cap.
    engine({BEST: 50, NEAR: 40, REF: -60}, reference=BLUNDER, reference_score=-450)
    bot = BOT_INSTANCES["morphy"].__class__(stockfish_path="stockfish")
    assert bots_base.reference_loss_cap(bot.uci_elo) < 450 + 50
    played = {bot.choose_move(FEN)["uci"] for _ in range(20)}
    assert BLUNDER.uci() not in played and played <= {NEAR.uci(), REF.uci()}


def test_the_loss_cap_narrows_with_strength():
    caps = [bots_base.reference_loss_cap(elo) for elo in (1000, 1320, 1800, 2050, 2300, 2800, 3200)]
    assert caps == sorted(caps, reverse=True) and caps[0] == caps[1] and caps[-1] == caps[-2]
    assert bots_base.reference_loss_cap(2050) == pytest.approx((220 + 120) / 2)


def test_without_reference_the_window_counts_from_the_best_move(engine):
    engine({BEST: 300, REF: 0}, reference=None)
    bot = BOT_INSTANCES["philidor"].__class__(stockfish_path="stockfish")
    assert {bot.choose_move(FEN)["uci"] for _ in range(10)} == {BEST.uci()}


def test_personality_requests_its_target_strength(engine):
    calls = engine({BEST: 10, REF: 0}, reference=REF)
    PersonalityBot(BotPersonalityConfig(target_elo=1700), stockfish_path="stockfish").choose_move(FEN)
    assert calls["reference"] == [1700]
    calls["reference"].clear()
    PersonalityBot(BotPersonalityConfig(target_elo=900), stockfish_path="stockfish").choose_move(FEN)
    assert calls["reference"] == [1320]  # Stockfish cannot play weaker; deliberate mistakes take over from here


def test_reference_needs_engine_and_strength_limit(monkeypatch):
    monkeypatch.undo()  # the real function instead of the conftest stub
    assert bots_base.strength_reference_move(BOARD, None, 1500, 0.1) is None  # no engine
    assert bots_base.strength_reference_move(BOARD, "/no/such/stockfish", 1500, 0.1) is None
    assert bots_base.strength_reference_move(BOARD, "stockfish", None, 0.1) is None  # no strength limit


def test_analysis_runs_at_full_strength(monkeypatch):
    seen = []

    class Pool:
        def acquire(self, options):
            seen.append(options)
            raise RuntimeError("no engine in tests")

    monkeypatch.setattr(bots_base, "get_engine_pool", lambda path: Pool())
    monkeypatch.setattr(bots_base.os.path, "exists", lambda path: True)
    assert bots_base.analyse_with_stockfish(board=BOARD, engine_path="stockfish") == {}
    assert seen == [{}]  # without UCI_LimitStrength: it does not affect analyse, and the scores must be honest


def test_bot_move_takes_the_engine_from_the_pool_once(monkeypatch):
    """Analysis, the reference move and its separate score run on one engine: the move joins the pool queue once."""
    pov = lambda cp: chess.engine.PovScore(chess.engine.Cp(cp), BOARD.turn)  # noqa: E731

    class Engine:
        options: dict = {}

        def analyse(self, board, limit, multipv=None, root_moves=None):
            if root_moves:
                return {"score": pov(-60)}      # within the loss cap (task 41.42): the reference move is played
            return [{"pv": [BEST], "score": pov(50)}, {"pv": [NEAR], "score": pov(40)}]

        def play(self, board, limit):
            return chess.engine.PlayResult(BLUNDER, None)

    acquired: list = []

    @contextmanager
    def acquire(options=None):
        acquired.append(options)
        yield Engine()

    monkeypatch.setattr(bots_base, "strength_reference_move", REAL_REFERENCE_MOVE)  # instead of the conftest stub
    monkeypatch.setattr(engine_pool, "get_engine_pool", lambda path: SimpleNamespace(acquire=acquire))
    monkeypatch.setattr(bots_base, "get_engine_pool", lambda path: pytest.fail("each step must use the lease"))
    monkeypatch.setattr(bots_base.os.path, "exists", lambda path: True)
    bot = BOT_INSTANCES["morphy"].__class__(stockfish_path="stockfish")
    assert bot.choose_move(FEN)["uci"] == BLUNDER.uci()  # the reference move outside MultiPV is scored separately
    assert acquired == [{}]
