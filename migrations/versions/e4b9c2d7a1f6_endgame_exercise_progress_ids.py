"""endgame exercises' own progress records: the four that shared a school lesson's id (task 39.175)

The endgame trainer wrote an exercise's progress as the lesson "endgame-<id>" ("_" as "-"), and four school lessons have
exactly those ids (the Lucena position, the wrong bishop, bishop against knight, rook against pawn): a passed lesson
marked the exercise passed and the other way round, each save of one reset the other's step count, and a Big Course
module with both steps counted them as one. The four exercises now write their own identifiers ("progress" in
frontend/src/content/endgames.json, written by scripts/build_endgames.py from PROGRESS_IDS).

The schema does not change - only data. A completed shared record is copied to the exercise's own identifier with its
completion time, so nobody loses what the trainer shows as passed today, and the shared record stays the lesson's. Who
wrote a shared record cannot be told apart, so a player keeps both credits. An incomplete record is the lesson's alone
(the trainer writes a record only when the exercise is solved) and is not copied. A record already under a new
identifier is left as it is (ON CONFLICT DO NOTHING on the "player - lesson" key), so a run beside a save in flight, or
a second run, changes nothing more. Production had three shared records on 26.12.2026, all completed. The copies
are not held to the API's ceiling of records per player (MAX_LESSON_RECORDS in src/api/learn.py, 300): at most four
per player, and production's most active player had 29 records that day.

Revision ID: e4b9c2d7a1f6
Revises: d3a9f6b2c7e1
Create Date: 2026-12-26 01:00:00.000000

"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = 'e4b9c2d7a1f6'
down_revision: str | Sequence[str] | None = 'd3a9f6b2c7e1'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# (the shared identifier, the exercise's own): the catalogue when this ran; tests/test_endgame_progress_ids.py holds the
# pairs to endgames.json. Frozen: renaming an exercise's own identifier later takes a migration of its own.
PAIRS = (
    ('endgame-lucena', 'endgame-exercise-lucena'),
    ('endgame-wrong-bishop', 'endgame-exercise-wrong-bishop'),
    ('endgame-bishop-vs-knight', 'endgame-exercise-bishop-vs-knight'),
    ('endgame-rook-vs-pawn', 'endgame-exercise-rook-vs-pawn'),
)
# The trainer's own record of a solved exercise: step 0 of 1, completed (EndgameTrainer.tsx saves exactly that).
COPY = sa.text(
    "INSERT INTO lesson_progress (user_id, lesson_id, step, steps_total, completed_at, updated_at) "
    "SELECT user_id, :exercise, 0, 1, completed_at, updated_at FROM lesson_progress "
    "WHERE lesson_id = :shared AND completed_at IS NOT NULL "
    "ON CONFLICT (user_id, lesson_id) DO NOTHING"
)


def upgrade() -> None:
    """Copy each completed shared record to the exercise's own identifier."""
    bind = op.get_bind()
    for shared, exercise in PAIRS:
        bind.execute(COPY, {"shared": shared, "exercise": exercise})


def downgrade() -> None:
    """
    Nothing to undo: the previous code reads only the shared identifiers and ignores the copies, and a new upgrade finds
    them in place (ON CONFLICT DO NOTHING). Deleting them would drop the exercises solved after the upgrade.
    """
