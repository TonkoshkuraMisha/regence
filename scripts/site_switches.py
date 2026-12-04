# --- FILE: scripts/site_switches.py ---
"""
The owner's incident tool (task 41.10): pause a heavy part of the site, announce maintenance, see the queues - no
deploy, no restart (src/services/switches.py; a switch takes effect within a few seconds on every process).

    python scripts/site_switches.py status
    python scripts/site_switches.py pause game_analysis      # game_analysis | game_import | arenas
    python scripts/site_switches.py resume game_analysis
    python scripts/site_switches.py announce 2026-12-05T03:00Z   # the banner on every page until then
    python scripts/site_switches.py clear                         # remove the banner

On the server: docker compose -f docker-compose.prod.yml exec api python scripts/site_switches.py status
"""

import argparse
import asyncio
import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


async def main(command: str, value: str | None) -> list[str]:
    """Runs one command; returns the lines it reports."""
    from src.db import redis as redis_module
    from src.services import switches
    from src.worker.celery_app import ANALYSIS_QUEUE, SIMULATION_QUEUE

    if command == "pause" and value:
        await switches.pause(value)
        return [f"paused: {value}"]
    if command == "resume" and value:
        await switches.resume(value)
        return [f"resumed: {value}"]
    if command == "announce" and value:
        await switches.announce(datetime.fromisoformat(value.replace("Z", "+00:00")))
        return [f"maintenance announced for {value}"]
    if command == "clear":
        await switches.announce(None)
        return ["maintenance banner removed"]
    if command == "status":
        paused = await switches.paused()
        lines = [f"{name}: {'PAUSED' if name in paused else 'on'} - {what}" for name, what in switches.SWITCHES.items()]
        moment = await switches.maintenance_at()
        lines.append(f"maintenance: {moment.isoformat() if moment else 'none announced'}")
        for queue in (ANALYSIS_QUEUE, SIMULATION_QUEUE):
            lines.append(f"queue {queue}: {await redis_module.redis_client.llen(queue)} waiting")
        return lines
    raise SystemExit(f"unknown command or missing value: {command} {value or ''}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("command", choices=["status", "pause", "resume", "announce", "clear"])
    parser.add_argument("value", nargs="?")
    args = parser.parse_args()
    for line in asyncio.run(main(args.command, args.value)):
        print(line)
