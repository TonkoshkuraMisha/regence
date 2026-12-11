# --- FILE: src/api/themes.py ---
"""The registry of tactical themes (task 13.0): the client gets codes, sections, parents and minimums; the texts are on its
side."""

from typing import Any

from fastapi import APIRouter, Depends

from src.api.rate_limit import section_limit
from src.services.themes import SECTIONS, registry_payload

router = APIRouter(dependencies=[Depends(section_limit("themes"))])


# dict[str, Any], not the JsonObject alias: the alias would become a named OpenAPI schema.
@router.get("")
async def list_themes() -> dict[str, Any]:
    """Sections A-L and all registry themes in catalogue order."""
    return {"sections": list(SECTIONS), "themes": registry_payload()}
