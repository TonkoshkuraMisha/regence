# --- FILE: src/db/sampling.py ---
"""
One random row of a filtered query without ORDER BY random() (task 43.14, P2-18; an even choice - task 39.70, cold audit
12.12). ORDER BY random() LIMIT 1 reads and sorts every row that matches: on the puzzle table (a rating window or a
theme) that is a scan of the whole match set on every request, up to five times per request.

How, in two regimes split by EXACT_PICK_LIMIT:
- Up to EXACT_PICK_LIMIT matching rows (a theme, a stage of defence drills): the ids of the matches are read (at most
  EXACT_PICK_LIMIT + 1 of them, ids only), one of the distinct ids is chosen evenly and its row is read by primary key -
  exactly even whatever order the rows were imported in, and a row a join yields several times (a puzzle with several
  of the requested themes) is not weighted by that.
- More matches (a rating window over the puzzle table): PIVOT_CANDIDATES random ids between the smallest and the largest
  id OF THE MATCHES are tried in one query, and the first candidate (in the order drawn) that is a match is taken -
  exactly even over the matches, because every candidate is an even draw over the range. Only when none of them hits
  (the matches are under a few per cent of their id range) does the old pivot step decide: the first match at or after
  a random id, chosen in proportion to the gap before it - as good as even for a large set imported in an order
  unrelated to the filter.

Why not a pivot over the whole table's ids (43.14 did so): the rows of one filter value stored as one contiguous block -
the defence drills file is eight blocks of 100, one per kind and stage; the generated puzzles come after the shuffled
subset - get the gap of the rest of the table before the first or after the last row of the block, so one drill came
back seven times in eight (task 39.70). The cost: reading the ids walks the matches only until EXACT_PICK_LIMIT + 1 of
them are found; how many non-matching rows that passes depends on the filter's index, as for any filtered query.
Used by src/services/puzzles.py and src/services/defense_drills.py.
"""

import random

from sqlalchemy import Select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import InstrumentedAttribute

# The process-wide generator; a test passes its own seeded random.Random.
_RNG = random.Random()

# Up to this many matching rows the pick is made from the list of their ids (at most this many + 1 ids are read); above
# it, the candidates over the matches' own id range.
EXACT_PICK_LIMIT = 2000
# Random ids tried in one query in the large regime. With matches at 8 % of their id range all of them miss in 0.5 % of
# picks (0.92 ** 64), and only then the gap-weighted pivot decides.
PIVOT_CANDIDATES = 64


async def pick_random[Row](db: AsyncSession, query: Select[tuple[Row]], id_column: InstrumentedAttribute[int],
                      rng: random.Random | None = None) -> Row | None:
    """A random row of query (the entity it selects), or None when nothing matches. id_column - the table's integer id."""
    rng = rng or _RNG
    ids = list((await db.scalars(query.with_only_columns(id_column).order_by(None).limit(EXACT_PICK_LIMIT + 1))).all())
    if not ids:
        return None
    if len(ids) <= EXACT_PICK_LIMIT:
        chosen = rng.choice(sorted(set(ids)))
        found = await db.scalar(query.where(id_column == chosen).limit(1))
        # The row removed between the two reads (an import pruning the set): the first match instead.
        return found if found is not None else await db.scalar(query.order_by(id_column).limit(1))
    first = await db.scalar(query.order_by(id_column).limit(1))
    last = await db.scalar(query.order_by(id_column.desc()).limit(1))
    if first is None or last is None:
        return first
    key = id_column.key
    low, high = getattr(first, key), getattr(last, key)
    candidates = [rng.randint(low, high) for _ in range(PIVOT_CANDIDATES)]
    hits = {getattr(row, key): row for row in (await db.scalars(query.where(id_column.in_(set(candidates))))).all()}
    for candidate in candidates:
        if candidate in hits:
            return hits[candidate]
    found = await db.scalar(query.where(id_column >= rng.randint(low, high)).order_by(id_column).limit(1))
    return found if found is not None else first
