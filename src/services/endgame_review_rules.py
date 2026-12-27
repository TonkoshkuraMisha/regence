# --- FILE: src/services/endgame_review_rules.py ---
"""
The review schedule of the endgame trainer (task 53.2) as pure rules: no database and no clock, the moment is an argument,
so a test can play "day 8, day 31, day 91". A position the player has played comes back after a day, a week, a month and
then every three months (INTERVALS_DAYS). It follows the repetition of the personal puzzles (src/services/personal_puzzles.py)
with one difference: a puzzle is done after two solves in a row, while an endgame technique is kept for years, so the last
interval repeats instead of ending.

- The first finished attempt, solved or not, puts the exercise on the schedule: it comes back the next day.
- A solved attempt once the exercise is due moves it one interval further; at the last interval it stays there.
- A solved attempt before it is due changes nothing: replaying an exercise at once does not jump it to three months.
- A failed attempt, due or not, brings it back the next day from the first interval.

The database side (table endgame_reviews, the routes) is src/services/endgame_reviews.py.
"""

import datetime as dt
from dataclasses import dataclass

# After how many days an exercise comes back, by its place in the schedule (endgame_reviews.interval_index): a day, a week,
# a month, then a quarter, which repeats.
INTERVALS_DAYS = (1, 7, 30, 90)


@dataclass(frozen=True)
class ReviewState:
    """Where an exercise stands: its place in INTERVALS_DAYS and the moment it is due again."""

    interval_index: int
    due_at: dt.datetime


def interval_days(index: int) -> int:
    """The interval of a place in the schedule; a place past the end (were the intervals ever shortened) reads as the last."""
    return INTERVALS_DAYS[min(max(index, 0), len(INTERVALS_DAYS) - 1)]


def after_attempt(state: ReviewState | None, solved: bool, now: dt.datetime) -> ReviewState:
    """The schedule after an attempt finished at `now`; state is None for an exercise not on the schedule yet."""
    if state is None or not solved:
        return ReviewState(0, now + dt.timedelta(days=INTERVALS_DAYS[0]))
    if now < state.due_at:
        return state
    index = min(state.interval_index + 1, len(INTERVALS_DAYS) - 1)
    return ReviewState(index, now + dt.timedelta(days=INTERVALS_DAYS[index]))


def is_due(state: ReviewState, now: dt.datetime) -> bool:
    """Whether the exercise is to be replayed now."""
    return now >= state.due_at
