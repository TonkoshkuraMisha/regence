# --- FILE: src/core/anticheat_thresholds.py ---
"""
The numbers of the telemetry anti-cheat (src/services/anticheat.py) as one settings block (task 41.17).

Why a setting and not constants: a player who knows the exact rhythm and focus thresholds can tune a cheating tool to
stay just under them. On the server the block comes from the environment variable AC_THRESHOLDS (a JSON object in
`.env`, never in git; settings.AC_THRESHOLDS, src/core/config.py). Fields left out keep the defaults below; the
deployment sets its own values with scripts/make_anticheat_thresholds.py (DEPLOY.md).

The defaults are the values the detector was tuned with and that tests check. They were in the public repository
until 03.12.2026, so a production server must not rely on them.

Rules: the rhythm is "engine-like" when the average move time is inside [pacing_min_ms, pacing_max_ms]; a coefficient of
variation up to cv_strong gives penalty_strong, up to cv_weak gives penalty_weak. Only then the share of moves with
window focus loss adds a penalty (blur tiers, highest tier first) and the combo bonus. Below review_trust_below a
moderator gets a review request. The engine match of a reviewed game (task 58.1) asks for one when enough real choices
followed the engine's first line (engine_match_*). Win trading (task 41.6, src/services/rating_abuse.py) asks about the
player who took rating points from one opponent over many lopsided, mostly short rated games (win_trading_*). The
validator refuses an inconsistent block so a typo in `.env` stops the start instead of silently switching detection off.
"""

from pydantic import BaseModel, ConfigDict, Field, model_validator


class AntiCheatThresholds(BaseModel):
    """The detection thresholds and penalty weights of the telemetry anti-cheat."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    # Fewer player moves in a game - the rhythm is not evaluated.
    min_moves: int = Field(default=5, ge=3)
    # The focus-loss share is counted over moves after this move number (the opening is played from memory).
    opening_move_cutoff: int = Field(default=8, ge=0)
    # Trust factor below this value - a review request to a moderator (never the is_cheater flag itself).
    review_trust_below: int = Field(default=30, gt=0, lt=100)
    # Engine requests by one other account from the player's address during one game from which a moderator gets a
    # review request (task 42.12; per account since 39.58). A signal, never a penalty: different people may share a network.
    review_same_ip_engine_requests: int = Field(default=5, ge=1)
    # All other accounts together (task 39.58, independent review of #777): an accomplice who rotates accounts, each
    # below review_same_ip_engine_requests, still reaches a moderator once the address asked about this many positions
    # in one game - about one per move of a whole game, more than a class analysing its own games usually asks.
    review_same_ip_engine_total: int = Field(default=30, ge=1)

    # Average move time window of an engine-like rhythm, server milliseconds.
    pacing_min_ms: float = Field(default=1500.0, gt=0)
    pacing_max_ms: float = Field(default=15000.0, gt=0)
    # Coefficient of variation tiers of the move time and their penalties.
    cv_strong: float = Field(default=0.12, gt=0)
    penalty_strong: int = Field(default=40, ge=0, le=100)
    cv_weak: float = Field(default=0.22, gt=0)
    penalty_weak: int = Field(default=22, ge=0, le=100)

    # Focus-loss share tiers (only on top of an engine-like rhythm) and their penalties.
    blur_high: float = Field(default=0.75, gt=0, le=1)
    penalty_blur_high: int = Field(default=45, ge=0, le=100)
    blur_mid: float = Field(default=0.50, gt=0, le=1)
    penalty_blur_mid: int = Field(default=25, ge=0, le=100)
    blur_low: float = Field(default=0.35, gt=0, le=1)
    penalty_blur_low: int = Field(default=12, ge=0, le=100)
    # Combo: a high focus-loss share together with a very even rhythm.
    combo_blur: float = Field(default=0.65, gt=0, le=1)
    combo_cv: float = Field(default=0.20, gt=0)
    penalty_combo: int = Field(default=15, ge=0, le=100)

    # Engine match (task 58.1, src/services/engine_match.py): a position counts only within this many centipawns of
    # equality (in a decided position many moves win); a side with at least engine_match_min_positions counted positions
    # and this share of the review's first-line moves or more gets a review request.
    engine_match_decided_cp: int = Field(default=300, gt=0)
    engine_match_min_positions: int = Field(default=25, ge=5)
    engine_match_share: float = Field(default=0.9, gt=0, le=1)

    # Win trading (task 41.6, src/services/rating_abuse_rules.py): over the sweep's window two players met in at least
    # win_trading_min_games rated games, one of them won at least win_trading_share of them, at least
    # win_trading_short_share of the games were shorter than win_trading_short_plies half-moves (a resignation in the
    # opening, a lost flag on purpose), and the winner took at least win_trading_min_points rating points from them.
    win_trading_min_games: int = Field(default=8, ge=3)
    win_trading_share: float = Field(default=0.8, gt=0.5, le=1)
    win_trading_short_plies: int = Field(default=30, ge=2)
    win_trading_short_share: float = Field(default=0.5, gt=0, le=1)
    win_trading_min_points: int = Field(default=40, ge=1)

    @model_validator(mode="after")
    def _check_order(self) -> AntiCheatThresholds:
        """The tiers must be ordered, otherwise a lower tier would hide a higher one."""
        if not self.review_same_ip_engine_requests <= self.review_same_ip_engine_total:
            raise ValueError("AC_THRESHOLDS: review_same_ip_engine_total must not be below review_same_ip_engine_requests")
        if not self.pacing_min_ms < self.pacing_max_ms:
            raise ValueError("AC_THRESHOLDS: pacing_min_ms must be below pacing_max_ms")
        if not self.cv_strong < self.cv_weak:
            raise ValueError("AC_THRESHOLDS: cv_strong must be below cv_weak")
        if not self.penalty_weak <= self.penalty_strong:
            raise ValueError("AC_THRESHOLDS: penalty_weak must not exceed penalty_strong")
        if not self.blur_low < self.blur_mid < self.blur_high:
            raise ValueError("AC_THRESHOLDS: blur tiers must rise: blur_low < blur_mid < blur_high")
        if not self.penalty_blur_low <= self.penalty_blur_mid <= self.penalty_blur_high:
            raise ValueError("AC_THRESHOLDS: blur penalties must not fall as the tier rises")
        return self
