# --- FILE: scripts/refresh_lichess_data.py ---
"""
The monthly refresh of the imported Lichess dumps (task 54.8; the rules - src/services/data_refresh.py): the
data-refresh service of docker-compose.prod.yml runs `loop`; the owner may run a check by hand.

    python -m scripts.refresh_lichess_data loop     # check every DATA_REFRESH_CHECK_HOURS (the service's low CPU weight)
    python -m scripts.refresh_lichess_data once     # one check now: refresh what is new, print the outcomes
    python -m scripts.refresh_lichess_data status   # what was imported when, and the last failure; no network

IMPORTERS maps each source of data_refresh.SOURCES to the import it runs on the checked dump: puzzles - the resumable
load of scripts/import_lichess_puzzles.py; evals - scripts/build_eval_store.py into DATA_REFRESH_EVAL_OUTPUT (written
as a partial file and renamed over the old one, so the API's mapped file is never touched; get_store reopens the new one).
"""

import argparse
import asyncio
import json
import logging
import os
import pathlib
import struct
import sys

from scripts import build_eval_store, import_lichess_puzzles
from src.core.config import settings
from src.core.logging_setup import setup_logging
from src.core.types import JsonObject
from src.services import data_refresh
from src.services.eval_store import HEADER, MAGIC

logger = logging.getLogger(__name__)

LOWEST_PRIORITY = 19  # os.nice: the live site's processes always come first
# A rebuilt evaluation base must keep at least this share of the base it replaces (a dump whose format changed would
# keep nothing and switch the base off silently - review of 54.8); with no base yet, at least one record.
MIN_KEPT_SHARE = 0.5


def _current_count(output: pathlib.Path) -> int:
    """The number of positions in the base being replaced; 0 when there is none or it is not this format."""
    try:
        with output.open("rb") as file:
            magic, count = HEADER.unpack(file.read(HEADER.size))
    except (OSError, ValueError, struct.error):
        return 0
    return int(count) if magic == MAGIC else 0



async def import_puzzles(dump: pathlib.Path) -> JsonObject:
    """The puzzle dump through the resumable load (new puzzles added, present ones skipped, the summary rebuilt)."""
    return await import_lichess_puzzles.run(dump, limit=None, count_only=False, retag=False)


async def build_evals(dump: pathlib.Path) -> JsonObject:
    """The evaluation dump into the base file, in a worker thread (hours of CPU; the event loop stays free)."""
    output = pathlib.Path(settings.DATA_REFRESH_EVAL_OUTPUT)
    await asyncio.to_thread(output.parent.mkdir, parents=True, exist_ok=True)
    floor = max(1, int(await asyncio.to_thread(_current_count, output) * MIN_KEPT_SHARE))
    counts = await asyncio.to_thread(build_eval_store.build, dump, output, tmp=output.parent, min_kept=floor)
    return dict(counts)


IMPORTERS: dict[str, data_refresh.Importer] = {"puzzles": import_puzzles, "evals": build_evals}


async def loop() -> None:
    """
    Checks now and then every DATA_REFRESH_CHECK_HOURS, for ever. A check that fails unexpectedly is logged and the loop
    waits for the next one: exiting would restart the service and check again at once, over and over.
    """
    while True:
        try:
            await data_refresh.refresh(IMPORTERS)
        except Exception:  # noqa: BLE001 - the loop's last line: logged with its traceback, retried next check
            logger.exception("refresh_lichess check failed unexpectedly")
            await data_refresh.alert("all", "check_failed")
        await asyncio.sleep(settings.DATA_REFRESH_CHECK_HOURS * 3600)


def main() -> None:
    """Parses the command and runs it."""
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("command", choices=("loop", "once", "status"))
    args = parser.parse_args()
    setup_logging("data-refresh")  # the JSON lines Grafana reads, like the API's and the workers'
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
