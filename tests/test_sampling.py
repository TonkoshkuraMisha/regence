"""
One random row without ORDER BY random() (src/db/sampling.py, task 43.14 P2-18; task 39.70): the pick respects the
filter, reaches every matching row, is even inside a contiguous block of ids in both regimes (the list of ids and the
candidates over the matches' own range, also with outliers before the block), does not weight a row a join yields several
times, survives rows vanishing between the reads, and gives None when nothing matches.
"""

import random
from collections import Counter
from pathlib import Path

import pytest
from sqlalchemy import select

from src.db import sampling
from src.db.sampling import pick_random
from src.models.puzzle import Puzzle, PuzzleTheme

START = "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1"
# The modules whose single-row picks used ORDER BY random() over a whole table.
SAMPLED = ("src/services/puzzles.py", "src/services/defense_drills.py")


async def _puzzles(db, ratings: list[int], tag: str = "s") -> list[int]:
    rows = [Puzzle(source="test", source_id=f"{tag}{i}", fen=START, moves="e2e4", rating=r) for i, r in enumerate(ratings)]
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


async def test_a_row_gone_between_the_two_reads_still_gives_a_match(db_session):
    ids = await _puzzles(db_session, [1500, 1000, 1000, 1000])

    class Gone(random.Random):
        def choice(self, seq):
            return max(seq) + 1000                    # an id no longer there, as after an import pruned it

    found = await pick_random(db_session, select(Puzzle).where(Puzzle.rating == 1500), Puzzle.id, Gone())
    assert found is not None and found.id == ids[0]


async def test_in_the_large_regime_all_misses_fall_back_to_a_match(db_session, monkeypatch):
    monkeypatch.setattr(sampling, "EXACT_PICK_LIMIT", 1)
    ids = await _puzzles(db_session, [1500, 1000, 1500, 1000])

    class PastTheRange(random.Random):
        def randint(self, a, b):
            return b + 1                              # every candidate and the pivot miss, as after rows were removed

    found = await pick_random(db_session, select(Puzzle).where(Puzzle.rating == 1500), Puzzle.id, PastTheRange())
    assert found is not None and found.id == ids[0]


# Four contiguous blocks of BLOCK rows, one rating each - the shape of the defence drills file (one block per stage).
BLOCK = 50
BLOCK_RATINGS = (1000, 1100, 1200, 1300)
DRAWS = 1000


async def _blocks(db) -> dict[int, list[int]]:
    ratings = [rating for rating in BLOCK_RATINGS for _ in range(BLOCK)]
    ids = await _puzzles(db, ratings)
    return {rating: [pid for pid, r in zip(ids, ratings, strict=True) if r == rating] for rating in BLOCK_RATINGS}


async def _draw(db, rating: int) -> Counter:
    query = select(Puzzle).where(Puzzle.rating == rating)
    rng = random.Random(3970)
    return Counter([(await pick_random(db, query, Puzzle.id, rng)).id for _ in range(DRAWS)])


def _even(seen: Counter, block: list[int]) -> None:
    assert set(seen) == set(block)
    # Even: no row is drawn more than three times its share (the whole-table pivot gave one row 75 % of the draws).
    assert max(seen.values()) <= 3 * DRAWS // BLOCK, seen.most_common(3)


async def test_a_contiguous_block_is_drawn_evenly(db_session):
    blocks = await _blocks(db_session)
    _even(await _draw(db_session, 1000), blocks[1000])      # the first block: the old pivot past it took its last row
    _even(await _draw(db_session, 1200), blocks[1200])      # a block inside the table


async def test_above_the_exact_limit_the_pivot_stays_inside_the_matches(db_session, monkeypatch):
    monkeypatch.setattr(sampling, "EXACT_PICK_LIMIT", 5)    # 50 matches: the pivot regime
    blocks = await _blocks(db_session)
    _even(await _draw(db_session, 1100), blocks[1100])
    _even(await _draw(db_session, 1300), blocks[1300])      # the last block: the old pivot before it took its first row


@pytest.mark.parametrize("candidates", [sampling.PIVOT_CANDIDATES, 0])    # 0: the gap-weighted pivot alone decides
async def test_the_large_regime_keeps_to_the_filter(db_session, monkeypatch, candidates):
    monkeypatch.setattr(sampling, "EXACT_PICK_LIMIT", 1)
    monkeypatch.setattr(sampling, "PIVOT_CANDIDATES", candidates)
    ids = await _puzzles(db_session, [1000, 1500, 1000, 1500, 1000, 1500])
    matching = {pid for pid, r in zip(ids, [1000, 1500] * 3, strict=True) if r == 1500}
    rng = random.Random(7)
    seen = {(await pick_random(db_session, select(Puzzle).where(Puzzle.rating == 1500), Puzzle.id, rng)).id
            for _ in range(60)}
    assert seen == matching


async def test_above_the_exact_limit_a_block_with_outliers_is_drawn_evenly(db_session, monkeypatch):
    """A large theme of spread puzzles plus the generated block after them: a pivot over the matches' range would land in
    the gap before the block and take its first row nearly every time (independent review of #910)."""
    monkeypatch.setattr(sampling, "EXACT_PICK_LIMIT", 5)
    outliers = await _puzzles(db_session, [1300, 1300, 1300], tag="outlier")
    blocks = await _blocks(db_session)
    _even(await _draw(db_session, 1300), outliers + blocks[1300])


async def test_a_puzzle_joined_several_times_is_not_weighted_by_it(db_session):
    many, one = await _puzzles(db_session, [1000, 1000])
    db_session.add_all([PuzzleTheme(puzzle_id=many, theme=code, rating=1000) for code in ("fork", "pin", "skewer")]
                       + [PuzzleTheme(puzzle_id=one, theme="fork", rating=1000)])
    await db_session.commit()
    query = select(Puzzle).join(PuzzleTheme).where(PuzzleTheme.theme.in_(("fork", "pin", "skewer")))
    rng = random.Random(3970)
    seen = Counter([(await pick_random(db_session, query, Puzzle.id, rng)).id for _ in range(400)])
    assert set(seen) == {many, one}
    assert abs(seen[many] - seen[one]) <= 80, seen          # even, not three to one


async def test_nothing_matching_is_none(db_session):
    assert await pick_random(db_session, select(Puzzle), Puzzle.id) is None          # an empty table
    await _puzzles(db_session, [1000])
    assert await pick_random(db_session, select(Puzzle).where(Puzzle.rating == 2000), Puzzle.id) is None


def test_no_whole_table_random_sort_in_the_sampled_modules():
    for path in SAMPLED:
        assert "func.random()" not in Path(path).read_text(encoding="utf-8"), path
