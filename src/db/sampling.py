# --- FILE: src/db/sampling.py ---
"""
One random row of a filtered query without ORDER BY random() (task 43.14, P2-18; an even choice - task 39.70, cold audit
12.12). ORDER BY random() LIMIT 1 reads and sorts every row that matches: on the puzzle table (a rating window or a
theme) that is a scan of the whole match set on every request, up to five times per request.

How, in two regimes split by EXACT_PICK_LIMIT:
- Up to EXACT_PICK_LIMIT matching rows (a theme, a stage of defence drills): the matches are counted with that bound and
  the row at a random offset in id order is taken - exactly even, whatever order the rows were imported in. The cost is
  bounded by EXACT_PICK_LIMIT rows, never the whole table.
- More matches (a rating window over the puzzle table): a random pivot between the smallest and the largest id OF THE
  MATCHES (two index walks) and the first match at or after it. A row is then chosen in proportion to the gap of
  non-matching ids before it; for a large set imported in an order unrelated to the filter (the shuffled puzzle subset
  by rating) the gaps are even and the choice is as good as even.

Why not a pivot over the whole table's ids (43.14 did so): the rows of one filter value stored as one contiguous block -
the defence drills file is eight blocks of 100, one per kind and stage - get the gap of the rest of the table before
the first or after the last row of the block, so one drill came back seven times in eight (task 39.70).
Used by src/services/puzzles.py and src/services/defense_drills.py.
"""

import random

from sqlalchemy import Select, func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import InstrumentedAttribute

# The process-wide generator; a test passes its own seeded random.Random.
_RNG = random.Random()

# Up to this many matching rows the pick is exactly even (a bounded count, then an offset); above it, the pivot over the
# matches' own id range. It bounds the rows one pick reads: the count and the offset walk at most this many matches.
EXACT_PICK_LIMIT = 2000


async def pick_random[Row](db: AsyncSession, query: Select[tuple[Row]], id_column: InstrumentedAttribute[int],
                      rng: random.Random | None = None) -> Row | None:
    """A random row of query (the entity it selects), or None when nothing matches. id_column - the table's integer id."""
    rng = rng or _RNG
    bounded = query.order_by(None).limit(EXACT_PICK_LIMIT + 1).subquery()
    matches = await db.scalar(select(func.count()).select_from(bounded)) or 0
    if matches == 0:
        return None
    ordered = query.order_by(id_column)
    if matches <= EXACT_PICK_LIMIT:
        found = await db.scalar(ordered.offset(rng.randrange(matches)).limit(1))
        # Rows removed between the count and the pick (an import pruning the set): the first match instead.
        return found if found is not None else await db.scalar(ordered.limit(1))
    first = await db.scalar(ordered.limit(1))
    last = await db.scalar(query.order_by(id_column.desc()).limit(1))
    if first is None or last is None:
        return first
    key = id_column.key
    pivot = rng.randint(getattr(first, key), getattr(last, key))
    found = await db.scalar(query.where(id_column >= pivot).order_by(id_column).limit(1))
    return found if found is not None else first
