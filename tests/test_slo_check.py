# --- FILE: tests/test_slo_check.py ---
"""
The load-test target check (task 40.7, gate G-8, scripts/loadtest/slo_check.py) reads the API's own histograms: the
share of the moves added by the load within 50 ms and of event-loop wake-ups within 20 ms, against p99, from the
/metrics text the API serves.
"""

from prometheus_client import CollectorRegistry, Histogram, generate_latest

from scripts.loadtest.slo_check import LOOP_TARGET_S, MOVE_TARGET_S, check


def _metrics(fast_moves: int, slow_moves: int, quick_wakeups: int, late_wakeups: int) -> str:
    registry = CollectorRegistry()
    moves = Histogram("regence_ws_action_seconds", "x", ["action"], registry=registry,
                      buckets=(0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0))
    lag = Histogram("regence_event_loop_lag_seconds", "x", registry=registry,
                    buckets=(0.001, 0.005, 0.01, 0.02, 0.05, 0.1, 0.25, 0.5, 1.0))
    for _ in range(fast_moves):
        moves.labels("make_move").observe(MOVE_TARGET_S / 2)
    for _ in range(slow_moves):
        moves.labels("make_move").observe(0.3)
    moves.labels("resign").observe(3.0)  # another action never counts
    for _ in range(quick_wakeups):
        lag.observe(LOOP_TARGET_S / 4)
    for _ in range(late_wakeups):
        lag.observe(0.2)
    return generate_latest(registry).decode()


def test_targets_met_and_missed():
    met = check(_metrics(995, 5, 1000, 0))
    assert [row[3] for row in met] == [True, True]
    assert met[0][1:3] == (0.995, 1000)
    missed = check(_metrics(980, 20, 900, 100))
    assert [row[3] for row in missed] == [False, False]


def test_only_what_the_load_added_counts():
    """Slow moves before the snapshot (a cold start) do not count against the load."""
    before = _metrics(0, 50, 0, 50)
    after = _metrics(1000, 50, 2000, 50)
    rows = check(after, before)
    assert [row[3] for row in rows] == [True, True] and rows[0][2] == 1000


def test_no_moves_is_not_a_pass():
    assert check(_metrics(0, 0, 10, 0))[0][3] is False
