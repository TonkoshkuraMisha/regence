# --- FILE: scripts/import_puzzles.py ---
"""
Loading the puzzle database (task 13.1) from data/puzzles/lichess_subset.csv.gz (with the lichess_themes_extra supplement and
our own endgame technique endgame_generated) and the defence drills (task 13.6) from data/puzzles/defense_drills.csv.gz
into the server database. Run after
migrations at deployment (idempotent: puzzles already loaded are skipped). The catalogue summary
(src/services/puzzle_stats.py) is rebuilt once at the end when it is marked stale or empty.

    python -m scripts.import_puzzles [--limit N]
"""

import argparse
import asyncio
import itertools
import time

from src.db.session import AsyncSessionLocal
from src.services import puzzle_stats
from src.services.defense_drills import import_drills, read_drills
from src.services.puzzle_import import (
    ENDGAME,
    EXTRA,
    GENERATED_SOURCE,
    backfill_theme_ratings,
    import_rows,
    read_subset,
    retag_outdated,
)

# Puzzles re-tagged per deploy at most (about 3.5 minutes of one core at 4.3 ms a puzzle): with the full open database
# (6.2 million puzzles, task 54.2) a TAG_VERSION bump would cost ~7 CPU hours beside the live site. The rest is
# re-tagged by the following deploys or at once by scripts/import_lichess_puzzles.py --retag, at the lowest priority.
RETAG_AT_DEPLOY = 50_000


async def main() -> None:
    """Loads the puzzle selection and defence drills into the DB at deployment."""
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--limit", type=int, default=None, help="load at most N puzzles (for a check)")
    args = parser.parse_args()
    rows = read_subset()
    if EXTRA.exists():  # a supplement for themes without database tags (scripts/dev/build_theme_extra.py, task 27.8)
        rows = itertools.chain(rows, read_subset(EXTRA))
    if args.limit:
        rows = itertools.islice(rows, args.limit)
    started = time.monotonic()
    async with AsyncSessionLocal() as db:
        added, skipped = await import_rows(db, rows, refresh_summary=False)
        if ENDGAME.exists() and not args.limit:  # our own endgame technique (scripts/dev/build_endgame_puzzles.py)
            own_added, own_skipped = await import_rows(db, read_subset(ENDGAME), GENERATED_SOURCE, refresh_summary=False)
            added, skipped = added + own_added, skipped + own_skipped
        # Before re-tagging, so the two never hold rows of the same puzzles at once (task 54.2 b; idle once filled).
        rated = await backfill_theme_ratings(db)
        retagged = await retag_outdated(db, refresh_summary=False, limit=RETAG_AT_DEPLOY)
        # One rebuild after all steps (task 54.2): a step that changed something marked the summary stale, and so may
        # have an interrupted earlier run or a long load still running; the first deploy after the migration finds it
        # empty.
        if await puzzle_stats.needs_refresh(db):
            await puzzle_stats.refresh(db)
        drills = await import_drills(db, read_drills())
    print(f"Puzzles: added {added}, skipped {skipped}, theme ratings filled {rated}, retagged {retagged} "
          f"in {time.monotonic() - started:.1f}s")
    print("Defense drills: " + ", ".join(f"{name} {count}" for name, count in drills.items()))


if __name__ == "__main__":
    asyncio.run(main())
