"""
Runtime switches and the maintenance banner (task 41.10, before launch): the owner pauses a heavy feature during an
incident, or announces maintenance, without a deploy or a restart.

* Switches (SWITCHES): a registry of features that can be paused - heavy game analysis, game import, arenas, the house
  bots. A paused one answers 503 feature_paused (switch_guard, a route dependency; the house bots' runner reads it
  itself); everything else keeps working. Stored in the
  Redis hash switches:paused (name -> when); read through a CACHE_S in-process cache, so a request costs no Redis call
  most of the time and a switch takes effect within CACHE_S on every process.
* The banner: the moment of the next maintenance (Redis key site:maintenance_at, ISO time). Every page shows it
  (GET /api/v1/site-status, frontend components/MaintenanceBanner.tsx); the text is the client's (en/uk), the server
  sends only the time.
* The owner works them with scripts/site_switches.py (pause, resume, announce, clear, status - with the length of the
  Celery queues). The drain mode before a deploy (task 35.10) stays separate.

The feature flags of src/core/feature_flags.py remain for risky code paths chosen at start; these are for incidents.
"""

from __future__ import annotations

import time
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime

from fastapi import HTTPException, status

from src.core.errors import error_payload
from src.db import redis as redis_module

# What can be paused: name -> what it stops (for the owner's script and the log). A new one is one more entry plus the
# switch_guard dependency on its routes.
SWITCHES: dict[str, str] = {
    "game_analysis": "full engine analysis of a game (played or imported)",
    "game_import": "importing games from other sites and PGN",
    "arenas": "joining arenas and pairing in them (games already running go on)",
    "house_bots": "new pairs of the house bots in arenas (their running games are played to the end; task 41.36)",
}
PAUSED_KEY = "switches:paused"
MAINTENANCE_KEY = "site:maintenance_at"
# How long a process trusts its copy of the paused set, seconds.
CACHE_S = 5.0

_cache: tuple[float, frozenset[str]] = (0.0, frozenset())


async def paused() -> frozenset[str]:
    """The paused switches (cached CACHE_S; Redis unavailable - nothing is paused, the site keeps working)."""
    global _cache
    now = time.monotonic()
    if now < _cache[0]:
        return _cache[1]
    try:
        names = frozenset(await redis_module.redis_client.hkeys(PAUSED_KEY)) & SWITCHES.keys()
    except Exception:  # an incident tool must not become one: without Redis nothing is paused
        names = frozenset()
    _cache = (now + CACHE_S, names)
    return names


def forget_cache() -> None:
    """Drops the in-process copy (tests, and the owner's script in the same process)."""
    global _cache
    _cache = (0.0, frozenset())


async def pause(name: str) -> None:
    """Pauses a switch (the owner's script)."""
    if name not in SWITCHES:
        raise KeyError(name)
    await redis_module.redis_client.hset(PAUSED_KEY, mapping={name: datetime.now(UTC).isoformat()})
    forget_cache()


async def resume(name: str) -> None:
    """Resumes a paused switch."""
    await redis_module.redis_client.hdel(PAUSED_KEY, name)
    forget_cache()


def switch_guard(name: str) -> Callable[[], Awaitable[None]]:
    """A route dependency: 503 feature_paused while the switch is paused."""
    if name not in SWITCHES:
        raise KeyError(name)

    async def guard() -> None:
        if name in await paused():
            raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, detail=error_payload("feature_paused", feature=name))
    return guard


async def maintenance_at() -> datetime | None:
    """The announced maintenance moment, or None (none, or it has passed)."""
    try:
        raw = await redis_module.redis_client.get(MAINTENANCE_KEY)
    except Exception:
        return None
    if not raw:
        return None
    moment = datetime.fromisoformat(raw)
    moment = moment if moment.tzinfo else moment.replace(tzinfo=UTC)
    return moment if moment > datetime.now(UTC) else None


async def announce(moment: datetime | None) -> None:
    """Sets (or with None clears) the maintenance moment; it expires a day after the moment by itself."""
    if moment is None:
        await redis_module.redis_client.delete(MAINTENANCE_KEY)
        return
    moment = moment if moment.tzinfo else moment.replace(tzinfo=UTC)
    seconds = max(60, int((moment - datetime.now(UTC)).total_seconds()) + 24 * 3600)
    await redis_module.redis_client.set(MAINTENANCE_KEY, moment.isoformat(), ex=seconds)
