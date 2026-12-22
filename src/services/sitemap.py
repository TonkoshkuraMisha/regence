"""
The sitemap a search engine reads (task 48.25, owner 19.12.2026): /sitemap.xml lists the site's public pages, each in
every site language - the plain address is the default language, ?lang=<code> another one (the client reads it,
frontend/src/i18n/index.tsx) - with the hreflang alternates of the sitemap protocol, so the Ukrainian pages are found
without running the page's script. The client names the same canonical addresses (frontend/src/components/nav/
pageLinks.ts).

Where the pages come from:
* PUBLIC_PATHS - the app's public pages (the owner's list in task 48.25); the player's own pages are never listed (the
  client marks them noindex);
* the mating-pattern course - mate_course.COURSE (/learn/mates/<theme>);
* the client's content files, copied into the API image (Dockerfile): classic games (frontend/src/content/classics/
  <id>.json -> /learn/classics/<id>), endgame exercises (endgames.json -> /learn/endgames/<id>) and lessons
  (lessons/*.json -> /learn/<id>, except the course list courses.json).

lastmod only where the page has its own content file: the day that file was last written, which on the server's
long-lived checkout is the day a deploy brought its current text (git rewrites only the files that changed, and the image
keeps the time; a fresh clone dates every file to its own day once). The app's own pages and the mate course get none:
Google trusts lastmod only while it is accurate, so none is made up.

A content file that cannot be read or has no id leaves only its own pages out, logged with the file's name: the rest of
the sitemap is still served (the client's own tests check the content's form).
"""

import json
import logging
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import UTC, date, datetime
from functools import cache
from pathlib import Path
from xml.sax.saxutils import escape, quoteattr

from src.core.languages import DEFAULT_LANGUAGE, SITE_LANGUAGES
from src.services.mate_course import COURSE

logger = logging.getLogger(__name__)

# The client's content folder: in the repository, and at the same place under /app in the API image.
CONTENT_ROOT = Path(__file__).resolve().parents[2] / "frontend" / "src" / "content"
# The list of courses beside the lessons (frontend/src/content/lessons/index.ts skips it too): not a lesson.
LESSON_COURSES_FILE = "courses.json"

PUBLIC_PATHS: tuple[str, ...] = (
    "/", "/learn", "/learn/course", "/learn/basics", "/learn/mates", "/learn/classics", "/learn/endgames",
    "/puzzles", "/arenas", "/conferences", "/leaderboard", "/watch", "/rules", "/privacy", "/terms",
)

SITEMAP_NS = "http://www.sitemaps.org/schemas/sitemap/0.9"
XHTML_NS = "http://www.w3.org/1999/xhtml"
# The hreflang of the address a visitor of any other language gets: the plain one, which follows the browser.
X_DEFAULT = "x-default"


@dataclass(frozen=True)
class Page:
    """A public page: its path and, when the page has its own content file, the day that file was last written."""

    path: str
    lastmod: date | None = None


def _written_on(path: Path) -> date:
    return datetime.fromtimestamp(path.stat().st_mtime, UTC).date()


def _read(file: Path) -> object:
    """A content file's JSON, or None when it cannot be read - logged: its pages are left out, the rest is served."""
    try:
        return json.loads(file.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        logger.error("The sitemap leaves out %s: %s", file, exc)
        return None


def _ids(file: Path, items: object) -> list[str]:
    """The ids of content items (a list of objects with "id"); an item without one is logged and left out."""
    ids = []
    for item in items if isinstance(items, list) else []:
        if isinstance(item, dict) and isinstance(item.get("id"), str) and item["id"]:
            ids.append(item["id"])
        else:
            logger.error("The sitemap leaves out an item without an id in %s", file)
    return ids


def content_pages(root: Path = CONTENT_ROOT) -> list[Page]:
    """The pages made from the client's content files: classic games, endgame exercises, lessons."""
    pages = [Page(f"/learn/classics/{file.stem}", _written_on(file)) for file in sorted((root / "classics").glob("*.json"))]
    endgames = root / "endgames.json"
    exercises = _read(endgames)
    if exercises is not None:
        pages += [Page(f"/learn/endgames/{exercise}", _written_on(endgames)) for exercise in _ids(endgames, exercises)]
    for file in sorted((root / "lessons").glob("*.json")):
        if file.name != LESSON_COURSES_FILE and (lesson := _read(file)) is not None:
            pages += [Page(f"/learn/{lesson_id}", _written_on(file)) for lesson_id in _ids(file, [lesson])]
    return pages


def site_pages(root: Path = CONTENT_ROOT) -> list[Page]:
    """Every page of the sitemap: the app's public pages, the mate course, then the content pages."""
    return ([Page(path) for path in PUBLIC_PATHS] + [Page(f"/learn/mates/{theme}") for theme in COURSE]
            + content_pages(root))


def language_address(base: str, path: str, language: str) -> str:
    """The address of one language version: plain for the default language, ?lang=<code> for another."""
    page = f"{base}{path}"
    return page if language == DEFAULT_LANGUAGE else f"{page}?lang={language}"


def render(base_url: str, pages: Iterable[Page]) -> bytes:
    """The sitemap XML: a <url> per page and language, each naming all the language versions and x-default."""
    base = base_url.rstrip("/")
    lines = ['<?xml version="1.0" encoding="UTF-8"?>', f'<urlset xmlns="{SITEMAP_NS}" xmlns:xhtml="{XHTML_NS}">']
    for page in pages:
        versions = [(language, language_address(base, page.path, language)) for language in SITE_LANGUAGES]
        alternates = "".join(f'<xhtml:link rel="alternate" hreflang="{code}" href={quoteattr(address)}/>'
                             for code, address in [*versions, (X_DEFAULT, f"{base}{page.path}")])
        lastmod = f"<lastmod>{page.lastmod.isoformat()}</lastmod>" if page.lastmod else ""
        lines += [f"<url><loc>{escape(address)}</loc>{lastmod}{alternates}</url>" for _, address in versions]
    lines.append("</urlset>")
    return "\n".join(lines).encode()


@cache
def document(base_url: str) -> bytes:
    """The sitemap of this process: built once, since the content is part of the image (reads files - call it off the loop)."""
    return render(base_url, site_pages())
