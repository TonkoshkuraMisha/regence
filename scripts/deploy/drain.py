# --- FILE: scripts/deploy/drain.py ---
"""
Deploy without losing games (task 35.10): the drain before a restart, run inside the api container.

    docker compose exec api python scripts/deploy/drain.py start [--seconds 900]
    docker compose exec api python scripts/deploy/drain.py wait [--timeout 900]
    docker compose exec api python scripts/deploy/drain.py stop
    docker compose exec api python scripts/deploy/drain.py status

start - no new live games from now on, every connected player sees the warning (src/services/drain.py); wait - polls
the number of running games (table active_game_players) every WAIT_POLL_S seconds until it is zero (exit code 0) or
the timeout passes (exit code 1: the operator decides - restart anyway, the clocks of the rest are compensated by
35.2, or wait more); stop - new games start again. The drain ends by itself after DRAIN_MAX_S. An update
(scripts/deploy/update.sh) runs only start --seconds and stop, around its old API's stop, so play goes on through it;
start, wait and stop together are for a planned stop of the whole site (DEPLOY.md).
"""

import argparse
import asyncio
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

# How often "wait" counts the running games.
WAIT_POLL_S = 5


async def _active_games() -> int:
    from src.db.session import AsyncSessionLocal
    from src.services import drain

    async with AsyncSessionLocal() as db:
        return await drain.active_games(db)


async def main(command: str, seconds: int | None, wait_s: int | None) -> int:
    """Runs one drain command; returns the process exit code."""
    from src.core.config import settings
    from src.services import drain
    from src.services.connection_manager import manager

    if command == "start":
        current = await drain.start(manager, seconds)
        print(f"Draining until {time.strftime('%H:%M:%S', time.localtime(current['deadline_ms'] / 1000))}; "
              f"running games: {await _active_games()}")
    elif command == "stop":
        await drain.stop(manager)
        print("Drain stopped: new games start again")
    elif command == "status":
        current = await drain.status()
        print(f"drain: {'on until ' + str(current['deadline_ms']) if current else 'off'}; "
              f"running games: {await _active_games()}")
    else:  # wait
        deadline = time.monotonic() + (wait_s or settings.DRAIN_MAX_S)
        while (running := await _active_games()) > 0:
            if time.monotonic() >= deadline:
                print(f"Timeout: {running} game(s) still running")
                return 1
            print(f"Waiting: {running} game(s) running")
            await asyncio.sleep(WAIT_POLL_S)
        print("No games running: safe to restart")
    return 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("command", choices=["start", "wait", "stop", "status"])
    parser.add_argument("--seconds", type=int, help="drain length for start (at most DRAIN_MAX_S)")
    parser.add_argument("--timeout", type=int, help="the longest wait for wait (default DRAIN_MAX_S)")
    args = parser.parse_args()
    sys.exit(asyncio.run(main(args.command, args.seconds, args.timeout)))
