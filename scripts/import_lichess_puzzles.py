# --- FILE: scripts/import_lichess_puzzles.py ---
"""
Loading the full open puzzle database (task 54.2) from its dump as downloaded from https://database.lichess.org/#puzzles
(lichess_db_puzzle.csv.zst, CC0 - ATTRIBUTION.md, "Data") into the puzzles table.

Only puzzles that meet the quality floor (src/services/puzzle_import.meets_quality) are taken; they are validated and
tagged exactly like the shipped subset (puzzle_import.import_rows). The run is idempotent and resumable: puzzles already
present are skipped, and every chunk of BATCH puzzles is committed. The catalogue summary (src/services/puzzle_stats.py)
is marked stale as the load writes - the puzzle page keeps serving the previous one - and rebuilt once at the end; the
API processes read the new counts after their next restart (puzzles.stage_counts keeps them per process).

Not run at deploy: tagging costs ~4.3 ms of CPU a puzzle, hours for the whole dump. The monthly refresh (task 54.8,
scripts/refresh_lichess_data.py) runs it on each new dump; by hand, run it at the lowest priority, one core (DEPLOY.md,
"The full open puzzle database"):

    nice -n 19 python -m scripts.import_lichess_puzzles /path/to/lichess_db_puzzle.csv.zst [--limit N]
    python -m scripts.import_lichess_puzzles DUMP --count     # how many rows pass the floor; no database
    nice -n 19 python -m scripts.import_lichess_puzzles --retag   # re-tag every outdated puzzle, without the deploy's cap
"""

import argparse
import asyncio
import itertools
import pathlib
import time
from collections.abc import Iterable, Iterator

from src.core.types import JsonObject
from src.db.session import AsyncSessionLocal
from src.services import puzzle_stats
from src.services.puzzle_import import import_rows, meets_quality, read_subset, retag_outdated

# Progress is printed every this many rows of the dump read.
REPORT_EVERY = 100_000


def passing(rows: Iterable[JsonObject], counters: dict[str, int]) -> Iterator[JsonObject]:
    """The rows that meet the quality floor; counters["read"] and counters["passed"] count as the stream goes."""
    started = time.monotonic()
    for row in rows:
        counters["read"] += 1
        if counters["read"] % REPORT_EVERY == 0:
            print(f"read {counters['read']}, passed {counters['passed']}, {time.monotonic() - started:.0f}s", flush=True)
        if meets_quality(row):
            counters["passed"] += 1
            yield row


async def run(dump: pathlib.Path | None, *, limit: int | None, count_only: bool, retag: bool) -> JsonObject:
    """Does what the arguments ask and returns the counts it printed (for the tests)."""
    counters = {"read": 0, "passed": 0}
    result: JsonObject = {}
    if dump is not None:
        rows: Iterable[JsonObject] = passing(read_subset(dump), counters)
        if limit is not None:
            rows = itertools.islice(rows, limit)
        if count_only:
            for _ in rows:
                pass
        else:
            async with AsyncSessionLocal() as db:
                result["added"], result["skipped"] = await import_rows(db, rows, refresh_summary=False)
        result.update(counters)
    if retag and not count_only:
        async with AsyncSessionLocal() as db:
            result["retagged"] = await retag_outdated(db, refresh_summary=False)
    if not count_only:
        async with AsyncSessionLocal() as db:
            # Always after a change (a deploy may have rebuilt the summary in the middle of this load and dropped the
            # mark), and whenever it is marked stale or empty.
            if result.get("added") or result.get("retagged") or await puzzle_stats.needs_refresh(db):
                result["summary_rows"] = await puzzle_stats.refresh(db)
    return result


async def main() -> None:
    """Parses the arguments and runs the load."""
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("dump", nargs="?", type=pathlib.Path, help="lichess_db_puzzle.csv.zst (or .csv / .csv.gz)")
    parser.add_argument("--limit", type=int, default=None, help="load at most N puzzles that pass the floor")
    parser.add_argument("--count", action="store_true", help="only count the rows that pass the floor")
    parser.add_argument("--retag", action="store_true", help="re-tag every outdated puzzle, without the deploy's cap")
    args = parser.parse_args()
    if args.dump is None and not args.retag:
        parser.error("give the dump, --retag, or both")
    if args.count and (args.retag or args.dump is None):
        parser.error("--count only reads a dump: give the dump, without --retag")
    if args.limit is not None and args.limit < 1:
        parser.error("--limit must be at least 1")
    started = time.monotonic()
    result = await run(args.dump, limit=args.limit, count_only=args.count, retag=args.retag)
    print(", ".join(f"{key} {value}" for key, value in result.items()) + f" in {time.monotonic() - started:.0f}s")


if __name__ == "__main__":
    asyncio.run(main())
