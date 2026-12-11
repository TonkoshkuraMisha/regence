# --- FILE: src/db/sampling.py ---
"""
One random row of a filtered query without ORDER BY random() (task 43.14, P2-18). ORDER BY random() LIMIT 1 reads and
sorts every row that matches: on the puzzle table (hundreds of thousands of rows, a rating window or a theme) that is a
full scan on every request, up to five times per request.

How: a random pivot between the table's smallest and largest id (two index lookups), then the first matching row at or
after it in id order, wrapping round to the first matching row before it. The database walks the primary key index from
the pivot and stops at the first match, so the cost is about one over the share of matching rows, not the whole set.

The price: a row is chosen in proportion to the gap of non-matching ids before it, not exactly uniformly. For rows
imported in an order unrelated to the filter (puzzles by rating or theme) the gaps are even and the choice is as good as
uniform for training; every matching row can still be chosen. Used by src/services/puzzles.py and defense_drills.py.
"""

import random

from sqlalchemy import Select, func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import InstrumentedAttribute

# The process-wide generator; a test passes its own seeded random.Random.
_RNG = random.Random()


async def pick_random[Row](db: AsyncSession, query: Select[tuple[Row]], id_column: InstrumentedAttribute[int],
                      rng: random.Random | None = None) -> Row | None:
    """A random row of query (the entity it selects), or None when nothing matches. id_column - the table's integer id."""
    low, high = (await db.execute(select(func.min(id_column), func.max(id_column)))).one()
    if low is None:
        return None
    pivot = (rng or _RNG).randint(low, high)
    found = await db.scalar(query.where(id_column >= pivot).order_by(id_column).limit(1))
    if found is None:
        found = await db.scalar(query.where(id_column < pivot).order_by(id_column.desc()).limit(1))
    return found
