"""
/sitemap.xml (task 48.25): the site's public pages for a search engine, built by src/services/sitemap.py for the site's
public address (settings.PUBLIC_BASE_URL). Outside /api/v1, like /health: a crawler asks at the site root, and nginx
passes this one address to the API (frontend/nginx_locations.inc). Limited per address like any section.
"""

import asyncio

from fastapi import APIRouter, Depends, Response

from src.api.rate_limit import section_limit
from src.core.config import settings
from src.services import sitemap

router = APIRouter(dependencies=[Depends(section_limit("sitemap"))])

# A crawler and the CDN may keep the list for an hour: it changes only with a deploy.
SITEMAP_CACHE_SECONDS = 3600


@router.get("/sitemap.xml", include_in_schema=False)
async def sitemap_xml() -> Response:
    """The sitemap document; built once per process in a worker thread, since it reads the content files."""
    body = await asyncio.to_thread(sitemap.document, settings.PUBLIC_BASE_URL)
    return Response(body, media_type="application/xml",
                    headers={"Cache-Control": f"public, max-age={SITEMAP_CACHE_SECONDS}"})
