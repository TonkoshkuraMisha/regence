# --- FILE: tests/test_anticheat_thresholds.py ---
"""
Task 41.17: the anti-cheat thresholds come from the server's settings (AC_THRESHOLDS), not from the code.

Checks: the JSON block from the environment overrides only the fields it names; an inconsistent or misspelt block stops
the start; the detector follows the configured numbers; no threshold number is left as a literal in
src/services/anticheat.py (the guard of this class); the generator of the production block gives valid values close to
the defaults.
"""

import io
import json
import random
import tokenize
from pathlib import Path

import pytest
from pydantic import ValidationError

from scripts.make_anticheat_thresholds import MAX_SHIFT, STRICTER_ONLY, draw_thresholds
from src.core.anticheat_thresholds import AntiCheatThresholds
from src.core.config import Settings, settings
from src.models.move import Move
from src.services.anticheat import compute_telemetry_penalty

ROOT = Path(__file__).resolve().parent.parent


def _steady_moves(count: int = 12, ms: int = 4000) -> list[Move]:
    """A perfectly even engine-like rhythm without focus loss."""
    return [
        Move(game_id=1, player_id=1, move_number=i + 10, notation="e2e4", san="e4", time_taken_ms=ms,
             window_blurred_before_move=False, is_premove=False)
        for i in range(count)
    ]


def test_env_block_overrides_only_named_fields(monkeypatch):
    monkeypatch.setenv("AC_THRESHOLDS", json.dumps({"cv_strong": 0.1, "penalty_strong": 33}))
    block = Settings().AC_THRESHOLDS
    assert block.cv_strong == 0.1 and block.penalty_strong == 33
    assert block.cv_weak == AntiCheatThresholds().cv_weak


@pytest.mark.parametrize("bad", [
    {"cv_strong": 0.3},  # above cv_weak: the strong tier would never fire
    {"blur_low": 0.8},  # tiers out of order
    {"pacing_min_ms": 20000},  # empty pacing window
    {"cv_strogn": 0.1},  # a typo must not silently keep the default
])
def test_inconsistent_block_stops_the_start(monkeypatch, bad):
    monkeypatch.setenv("AC_THRESHOLDS", json.dumps(bad))
    with pytest.raises(ValidationError):
        Settings()


def test_detector_follows_the_configured_thresholds(monkeypatch):
    moves = _steady_moves()
    assert compute_telemetry_penalty(moves)["penalty"] == AntiCheatThresholds().penalty_strong
    monkeypatch.setattr(settings, "AC_THRESHOLDS", AntiCheatThresholds(penalty_strong=31))
    assert compute_telemetry_penalty(moves)["penalty"] == 31
    # Outside the configured pacing window the same rhythm is not engine-like.
    monkeypatch.setattr(settings, "AC_THRESHOLDS", AntiCheatThresholds(pacing_min_ms=5000))
    assert compute_telemetry_penalty(moves)["penalty"] == 0
    monkeypatch.setattr(settings, "AC_THRESHOLDS", AntiCheatThresholds(min_moves=20))
    assert compute_telemetry_penalty(moves)["penalty"] == 0


def test_no_threshold_literal_left_in_the_detector():
    source = (ROOT / "src" / "services" / "anticheat.py").read_text(encoding="utf-8")
    literals = {
        float(token.string)
        for token in tokenize.generate_tokens(io.StringIO(source).readline)
        if token.type == tokenize.NUMBER
    }
    defaults = {float(value) for value in AntiCheatThresholds().model_dump().values()}
    assert not literals & defaults, f"threshold numbers written in anticheat.py: {sorted(literals & defaults)}"


def test_generated_block_is_valid_and_close_to_the_defaults():
    defaults = AntiCheatThresholds().model_dump()
    for seed in range(20):
        block = draw_thresholds(random.Random(seed)).model_dump()
        for name, value in block.items():
            # Integers are rounded after the shift, so allow one unit on top of the relative bound.
            assert abs(value - defaults[name]) <= defaults[name] * MAX_SHIFT + 1, name
    assert draw_thresholds(random.Random(1)) != AntiCheatThresholds()


def test_the_engine_match_thresholds_only_get_stricter():
    """A drawn block never asks about a lower share or fewer positions than the public defaults (task 58.1)."""
    defaults = AntiCheatThresholds()
    shares, counts = set(), set()
    for seed in range(300):
        block = draw_thresholds(random.Random(seed))
        assert defaults.engine_match_share <= block.engine_match_share <= (
            defaults.engine_match_share + STRICTER_ONLY["engine_match_share"])
        assert defaults.engine_match_min_positions <= block.engine_match_min_positions
        shares.add(block.engine_match_share)
        # Win trading (task 41.6): never looser than the defaults on the share or the game count.
        assert defaults.win_trading_share <= block.win_trading_share <= (
            defaults.win_trading_share + STRICTER_ONLY["win_trading_share"])
        assert block.win_trading_min_games >= defaults.win_trading_min_games
        counts.add(block.engine_match_min_positions)
    assert len(shares) > 10 and len(counts) > 1    # still secret: the values do move
