# --- FILE: scripts/refresh_lichess_data.py ---
"""
The monthly refresh of the imported Lichess dumps (task 54.8; the rules - src/services/data_refresh.py): the
data-refresh service of docker-compose.prod.yml runs `loop`; the owner may run a check by hand.

    python -m scripts.refresh_lichess_data loop     # check every DATA_REFRESH_CHECK_HOURS, at the lowest CPU priority
    python -m scripts.refresh_lichess_data once     # one check now: refresh what is new, print the outcomes
    python -m scripts.refresh_lichess_data status   # what was imported when, and the last failure; no network

IMPORTERS maps each source of data_refresh.SOURCES to the import it runs on the checked dump: puzzles - the resumable
load of scripts/import_lichess_puzzles.py; evals - scripts/build_eval_store.py into DATA_REFRESH_EVAL_OUTPUT (written
as a partial file and renamed over the old one, so the API's mapped file is never touched; get_store reopens the new one).
"""

import argparse
import asyncio
import json
import os
import pathlib
import sys

from scripts import build_eval_store, import_lichess_puzzles
from src.core.config import settings
from src.core.types import JsonObject
from src.services import data_refresh

LOWEST_PRIORITY = 19  # os.nice: the live site's processes always come first


async def import_puzzles(dump: pathlib.Path) -> JsonObject:
    """The puzzle dump through the resumable load (new puzzles added, present ones skipped, the summary rebuilt)."""
    return await import_lichess_puzzles.run(dump, limit=None, count_only=False, retag=False)


async def build_evals(dump: pathlib.Path) -> JsonObject:
    """The evaluation dump into the base file, in a worker thread (hours of CPU; the event loop stays free)."""
    output = pathlib.Path(settings.DATA_REFRESH_EVAL_OUTPUT)
    output.parent.mkdir(parents=True, exist_ok=True)
    counts = await asyncio.to_thread(build_eval_store.build, dump, output, tmp=output.parent)
    return dict(counts)


IMPORTERS: dict[str, data_refresh.Importer] = {"puzzles": import_puzzles, "evals": build_evals}


async def loop() -> None:
    """Checks now and then every DATA_REFRESH_CHECK_HOURS, for ever (the service restarts it if it ever stops)."""
    while True:
        await data_refresh.refresh(IMPORTERS)
        await asyncio.sleep(settings.DATA_REFRESH_CHECK_HOURS * 3600)


def main() -> None:
    """Parses the command and runs it."""
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("command", choices=("loop", "once", "status"))
    args = parser.parse_args()
    if args.command == "status":
        print(json.dumps(data_refresh.read_state(), indent=2, sort_keys=True))
        sys.exit(0)
    if hasattr(os, "nice"):
        os.nice(LOWEST_PRIORITY)
    if args.command == "once":
        outcomes = asyncio.run(data_refresh.refresh(IMPORTERS))
        print(json.dumps(outcomes, sort_keys=True))
        failed = [code for code in outcomes.values() if code not in ("imported", "current")]
        sys.exit(1 if failed else 0)
    asyncio.run(loop())


if __name__ == "__main__":
    main()
