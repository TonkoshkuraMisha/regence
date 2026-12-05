"""
The site's status for every page (task 41.10): the announced maintenance moment, read by the banner on every page
(frontend/src/components/MaintenanceBanner.tsx). No sign-in; the time only - the text is the client's (en/uk). Data:
src/services/switches.py (set by the owner's scripts/site_switches.py).
"""

from typing import Any

from fastapi import APIRouter

from src.services import switches

router = APIRouter()


# dict[str, Any], not the JsonObject alias: the alias would become a named OpenAPI schema.
@router.get("")
async def site_status() -> dict[str, Any]:
    """{"maintenance_at": ISO time or null}."""
    moment = await switches.maintenance_at()
    return {"maintenance_at": moment.isoformat() if moment else None}
