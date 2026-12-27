"""
The review schedule of the endgame trainer as pure rules (task 53.2, src/services/endgame_review_rules.py): a position
played comes back after a day, a week, a month, then every quarter; a miss brings it back the next day; a solve before it
is due changes nothing. Time is an argument here, so each test walks past the due moments it names.
"""

import datetime as dt

from src.services.endgame_review_rules import INTERVALS_DAYS, ReviewState, after_attempt, interval_days, is_due

START = dt.datetime(2026, 12, 25, 18, 0, tzinfo=dt.UTC)


def days(n: int) -> dt.timedelta:
    return dt.timedelta(days=n)


def test_the_first_attempt_solved_or_not_brings_the_exercise_back_the_next_day():
    for solved in (True, False):
        assert after_attempt(None, solved, START) == ReviewState(0, START + days(1))


def test_solved_on_time_it_comes_back_after_a_week_a_month_then_every_quarter():
    assert INTERVALS_DAYS == (1, 7, 30, 90)
    state = after_attempt(None, True, START)
    gaps = []
    for _ in range(6):
        now = state.due_at                               # replayed the moment it is due
        state = after_attempt(state, True, now)
        gaps.append((state.due_at - now).days)
    assert gaps == [7, 30, 90, 90, 90, 90]               # the last interval repeats: it never ends


def test_a_solve_before_it_is_due_changes_nothing():
    state = after_attempt(None, True, START)
    for early in (dt.timedelta(minutes=1), dt.timedelta(hours=23, minutes=59)):
        assert after_attempt(state, True, START + early) == state


def test_a_miss_brings_it_back_the_next_day_from_the_first_interval_due_or_not():
    quarterly = ReviewState(3, START + days(90))
    assert after_attempt(quarterly, False, START + days(10)) == ReviewState(0, START + days(11))   # before it is due
    assert after_attempt(quarterly, False, START + days(95)) == ReviewState(0, START + days(96))   # after it


def test_due_from_its_moment_on_and_a_late_solve_counts_from_the_solve():
    state = after_attempt(None, True, START)
    assert not is_due(state, START + days(1) - dt.timedelta(minutes=1))
    assert is_due(state, START + days(1)) and is_due(state, START + days(15))
    late = START + days(15)                              # two weeks late, solved
    assert after_attempt(state, True, late) == ReviewState(1, late + days(7))


def test_a_place_past_the_end_reads_as_the_last_interval():
    assert interval_days(7) == 90 and interval_days(-1) == 1
    assert after_attempt(ReviewState(7, START), True, START) == ReviewState(3, START + days(90))
