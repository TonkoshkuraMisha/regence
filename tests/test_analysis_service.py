# --- FILE: tests/test_analysis_service.py ---

import chess
import chess.engine
import pytest

from src.core.errors import DomainValueError
from src.models.game import Game, GameStatus
from src.services import analysis_service as module
from src.services.analysis_service import (
    GameDataNotFoundError,
    GameNotFinishedError,
    _count_mainline_plies,
    _evaluate_board_sequence_sync,
    analysis_service,
    calculate_accuracy,
    classify_move_by_cp_loss,
    ensure_game_finished,
)
from src.services.engine_pool import EngineBusyError, EngineFailedError, EngineUnavailableError


def test_classify_move_by_cp_loss_thresholds():
    assert classify_move_by_cp_loss(0, is_best_move=True) == ("Best", "!")
    assert classify_move_by_cp_loss(8) == ("Best", "!")
    assert classify_move_by_cp_loss(25) == ("Good", "")
    assert classify_move_by_cp_loss(70) == ("Inaccuracy", "?!")
    assert classify_move_by_cp_loss(140) == ("Mistake", "?")
    assert classify_move_by_cp_loss(320) == ("Blunder", "??")


def test_calculate_accuracy_bounds_and_monotonicity():
    perfect = calculate_accuracy([0, 0, 5, 0])
    decent = calculate_accuracy([15, 35, 60, 20])
    blunder_heavy = calculate_accuracy([250, 400, 310, 500])

    assert 95.0 <= perfect <= 100.0
    assert decent < perfect
    assert blunder_heavy < decent
    assert 0.0 <= blunder_heavy <= 100.0


@pytest.mark.asyncio
async def test_evaluate_board_sequence_fools_mate():
    sample_pgn = (
        '[Event "Test Game"]\n'
        '[White "Player1"]\n'
        '[Black "Player2"]\n'
        '[Result "0-1"]\n\n'
        '1. f3 e5 2. g4 Qh4# 0-1\n'
    )
    report = _evaluate_board_sequence_sync(sample_pgn, depth=5)

    assert "white" in report and "black" in report
    assert len(report["moves"]) == 4
    assert report["moves"][-1]["san"] == "Qh4#"
    assert report["moves"][-1]["eval_cp"] <= -900
    assert 0.0 <= report["white"]["accuracy"] <= 100.0
    assert 0.0 <= report["black"]["accuracy"] <= 100.0


def test_game_phase():
    import chess

    from src.services.analysis_service import game_phase

    assert game_phase(chess.Board()) == "opening"
    middle = chess.Board("r1bq1rk1/pppp1ppp/2n2n2/2b1p3/2B1P3/2NP1N2/PPP2PPP/R1BQ1RK1 w - - 0 12")
    assert game_phase(middle) == "middlegame"
    assert game_phase(chess.Board("4k3/pp3ppp/8/8/8/8/PP3PPP/R3K3 w - - 0 5")) == "endgame"


@pytest.mark.asyncio
async def test_report_has_accuracy_by_phase():
    report = _evaluate_board_sequence_sync('[Result "0-1"]\n\n1. f3 e5 2. g4 Qh4# 0-1\n', depth=5)
    assert {m["phase"] for m in report["moves"]} == {"opening"}
    for side in ("white", "black"):
        phases = report[side]["phases"]
        assert set(phases) == {"opening", "middlegame", "endgame"}
        assert phases["middlegame"] is None and phases["endgame"] is None
        assert phases["opening"] == report[side]["accuracy"]
    # The engine's best move loses nothing — neither in the review nor in accuracy.
    best = [m for m in report["moves"] if m["uci"] == m["best_move_uci"]]
    assert all(m["cp_loss"] == 0 for m in best)


# --- Extra coverage: stub engine, review failures, full-review cache ---------------------------------


SHORT_PGN = '[Result "1-0"]\n\n1. e4 e5 2. Qh5 Nc6 3. Bc4 Nf6 4. Qxf7# 1-0\n'


class _FakeEngine:
    """Stub engine: evaluation +30 and best move e2e4; multipv — a list answer."""

    def __init__(self, as_list: bool = False):
        self.id = {"name": "FakeFish"}
        self.as_list = as_list

    def analyse(self, board, limit):
        info = {"score": chess.engine.PovScore(chess.engine.Cp(30), chess.WHITE), "pv": [chess.Move.from_uci("e2e4")]}
        return [info] if self.as_list else info


def _use_engine(monkeypatch, engine=None, acquire_error: Exception | None = None,
                exits: list[type[BaseException] | None] | None = None):
    """Puts a stub pool in place; `exits` collects the exception type each hand-out ended with (None - a clean end)."""
    class Pool:
        def acquire(self):
            class Ctx:
                def __enter__(self_inner):
                    if acquire_error is not None:
                        raise acquire_error
                    return engine

                def __exit__(self_inner, exc_type, *exc):
                    if exits is not None:
                        exits.append(exc_type)
                    return False

            return Ctx()

    monkeypatch.setattr(module, "resolve_stockfish_path", lambda *a, **k: "stockfish")
    monkeypatch.setattr(module.os.path, "exists", lambda path: True)
    monkeypatch.setattr(module, "get_engine_pool", lambda path: Pool())


def test_accuracy_of_empty_list_is_perfect():
    assert calculate_accuracy([]) == 100.0


def test_unreadable_pgn_is_a_domain_error():
    with pytest.raises(DomainValueError):
        _evaluate_board_sequence_sync("", 5)
    assert _count_mainline_plies("") == -1
    assert _count_mainline_plies(SHORT_PGN) == 7


@pytest.mark.parametrize("as_list", [False, True])
def test_full_game_with_engine_uses_its_scores(monkeypatch, as_list):
    _use_engine(monkeypatch, _FakeEngine(as_list=as_list))
    report = _evaluate_board_sequence_sync(SHORT_PGN, 5)
    assert report["engine"] == "FakeFish"
    assert len(report["moves"]) == 7 and report["moves"][-1]["uci"] == "h5f7"


class _DyingEngine(_FakeEngine):
    """Answers like _FakeEngine for the first `alive` positions, then dies the way an OOM-killed process does."""

    def __init__(self, alive: int):
        super().__init__()
        self.alive = alive
        self.calls = 0

    def analyse(self, board, limit):
        self.calls += 1
        if self.calls > self.alive:
            raise chess.engine.EngineTerminatedError("engine process died unexpectedly (exit code: -9)")
        return super().analyse(board, limit)


@pytest.mark.parametrize("alive", [0, 3])
def test_engine_dying_mid_review_fails_the_review_and_discards_the_engine(monkeypatch, alive):
    """
    Task 39.97: a failed engine evaluation used to be replaced by the static evaluator for that position and, once the
    engine was dead, for every later one; the report still said "FakeFish", carried coach comments built on the static
    "best moves" and was saved. Now the pass fails as a retryable EngineFailedError, and the exception leaves the
    pool's with block, so the broken process is terminated instead of being handed out again.
    """
    exits: list[type[BaseException] | None] = []
    _use_engine(monkeypatch, _DyingEngine(alive), exits=exits)
    with pytest.raises(EngineFailedError) as caught:
        _evaluate_board_sequence_sync(SHORT_PGN, 5)
    assert isinstance(caught.value, EngineBusyError)               # every caller already retries or answers 503
    assert isinstance(caught.value.__cause__, chess.engine.EngineTerminatedError)
    assert exits == [EngineFailedError]                            # the pool saw the failure: the process is dropped


def test_engine_unavailable_at_start_uses_static_fallback(monkeypatch):
    _use_engine(monkeypatch, acquire_error=EngineUnavailableError("failed to start"))
    report = _evaluate_board_sequence_sync(SHORT_PGN, 5)
    assert report["engine"] == "Static Fallback Evaluator"


def test_unfinished_game_cannot_be_analysed():
    with pytest.raises(GameNotFinishedError):
        ensure_game_finished(Game(id=1, status=GameStatus.IN_PROGRESS))
    ensure_game_finished(Game(id=1, status=GameStatus.COMPLETED))
    ensure_game_finished(Game(id=1, status=GameStatus.ABORTED))


async def test_analyze_position_with_engine_and_fallbacks(monkeypatch):
    _use_engine(monkeypatch, _FakeEngine(as_list=True))
    result = await analysis_service.analyze_position(None, ["e4", "e7e5", "not-a-move", "Nf3"])
    assert result["best_move"] == "e2e4" and result["evaluation_cp"] == 30
    assert result["fen"].startswith("rnbqkbnr/pppp1ppp/8/4p3/4P3/8")  # the move after the garbage was not played
    _use_engine(monkeypatch, acquire_error=EngineUnavailableError("busy"))
    static = await analysis_service.analyze_position(None, ["e4"])
    assert static["best_move"] is None


@pytest.mark.parametrize("null_move", ["0000", "--", "Z0"])
async def test_a_null_move_ends_the_list_like_an_unreadable_one(monkeypatch, null_move):
    """
    Cold audit 01.01.2027 (task 39.249): python-chess plays a null move, so the engine could get a position where the
    side not to move is in check, sent as a bare FEN without its history. A null move ends the list instead.
    """
    _use_engine(monkeypatch, _FakeEngine(as_list=True))
    result = await analysis_service.analyze_position(None, ["e4", null_move, "e5"])
    assert result["fen"].split()[:2] == ["rnbqkbnr/pppppppp/8/8/4P3/8/PPPP1PPP/RNBQKBNR", "b"]


async def test_full_game_analysis_cache_and_save_failure(db_session, test_user_1, test_user_2, monkeypatch, caplog):
    monkeypatch.setattr(module, "resolve_stockfish_path", lambda *a, **k: None)
    with pytest.raises(GameDataNotFoundError):
        await analysis_service.analyze_full_game(db_session, 999999)
    game = Game(white_player_id=test_user_1.id, black_player_id=test_user_2.id, status=GameStatus.COMPLETED,
                base_time_ms=180000, increment_ms=0, is_rated=False, result="1-0", pgn=SHORT_PGN)
    db_session.add(game)
    await db_session.commit()
    game_id = game.id
    first = await analysis_service.analyze_full_game(db_session, game_id)
    assert first["game_id"] == game_id and game.analysis_json
    # The repeat is taken from the stored review, without a new calculation.
    monkeypatch.setattr(module, "evaluate_pgn", lambda pgn: pytest.fail("the review must come from the cache"))
    assert (await analysis_service.analyze_full_game(db_session, game_id))["game_id"] == game_id
    # A corrupted cache is recalculated; a save failure is only written to the log.
    game.analysis_json = "{not json"
    await db_session.commit()

    async def fresh(pgn):
        return {"format_version": module.ANALYSIS_FORMAT_VERSION, "moves": []}

    real_commit = db_session.commit
    commits: list[int] = []

    async def failing_commit():
        commits.append(1)
        if len(commits) == 1:      # end_reads before the engine (task 45.11): the read transaction ends normally
            return await real_commit()
        raise RuntimeError("database unavailable")

    monkeypatch.setattr(module, "evaluate_pgn", fresh)
    monkeypatch.setattr(db_session, "commit", failing_commit)
    report = await analysis_service.analyze_full_game(db_session, game_id)
    assert report["game_id"] == game_id
    assert f"Stored analysis of game {game_id} is not valid JSON" in caplog.text
