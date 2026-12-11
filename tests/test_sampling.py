"""
One random row without ORDER BY random() (src/db/sampling.py, task 43.14 P2-18): the pick respects the filter, can
reach every matching row, wraps round past the last match, and gives None when nothing matches.
"""

import random
from pathlib import Path

from sqlalchemy import select

from src.db.sampling import pick_random
from src.models.puzzle import Puzzle

START = "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1"
# The modules whose single-row picks used ORDER BY random() over a whole table.
SAMPLED = ("src/services/puzzles.py", "src/services/defense_drills.py")


async def _puzzles(db, ratings: list[int]) -> list[int]:
    rows = [Puzzle(source="test", source_id=f"s{i}", fen=START, moves="e2e4", rating=r) for i, r in enumerate(ratings)]
    db.add_all(rows)
    await db.commit()
    return [p.id for p in rows]


async def test_the_pick_keeps_to_the_filter_and_reaches_every_match(db_session):
    ids = await _puzzles(db_session, [1000, 1500, 1000, 1500, 1000, 1500])
    matching = {pid for pid, r in zip(ids, [1000, 1500] * 3, strict=True) if r == 1500}
    query = select(Puzzle).where(Puzzle.rating == 1500)
    rng = random.Random(7)
    seen = {(await pick_random(db_session, query, Puzzle.id, rng)).id for _ in range(60)}
    assert seen == matching


async def test_a_pivot_past_the_last_match_wraps_round(db_session):
    ids = await _puzzles(db_session, [1500, 1000, 1000, 1000])

    class Last(random.Random):
        def randint(self, a, b):
            return b                                  # the pivot lands on the last id, after the only match

    found = await pick_random(db_session, select(Puzzle).where(Puzzle.rating == 1500), Puzzle.id, Last())
    assert found is not None and found.id == ids[0]


async def test_nothing_matching_is_none(db_session):
    assert await pick_random(db_session, select(Puzzle), Puzzle.id) is None          # an empty table
    await _puzzles(db_session, [1000])
    assert await pick_random(db_session, select(Puzzle).where(Puzzle.rating == 2000), Puzzle.id) is None


def test_no_whole_table_random_sort_in_the_sampled_modules():
    for path in SAMPLED:
        assert "func.random()" not in Path(path).read_text(encoding="utf-8"), path
