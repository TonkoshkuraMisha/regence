"""
Guard for tasks 48.11 and 48.25: the page metadata a crawler or a messenger reads. The client is built in the browser,
so the static tags of frontend/index.html are all a link preview sees: a description, Open Graph and Twitter cards with
an absolute image, robots, the title and the structured data (JSON-LD) of the site and of who runs it. index.html must
NOT carry a canonical address or hreflang alternates: it is served on every address, so a fixed one named the home page
everywhere (found on the live site 19.12); the client sets them per page (frontend/src/components/nav/PageHead.tsx).
Removing a tag, or putting a static canonical back, fails here.
"""

import json
import re
from html.parser import HTMLParser
from pathlib import Path

INDEX = Path(__file__).resolve().parent.parent / "frontend" / "index.html"
SITE = "https://regence.club/"
# The title a search result shows (owner, task 48.25): the bare "regence" there is an insurance company.
TITLE_START = "regence chess"


class _Head(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.meta: dict[str, str] = {}
        self.links: list[dict[str, str]] = []
        self.structured: list[str] = []
        self.title = ""
        self._in: str | None = None

    def handle_starttag(self, tag, attrs):
        values = {k: v or "" for k, v in attrs}
        if tag == "meta":
            name = values.get("name") or values.get("property")
            if name:
                self.meta[name] = values.get("content", "")
        elif tag == "link":
            self.links.append(values)
        elif tag == "script" and values.get("type") == "application/ld+json":
            self._in = "ld"
            self.structured.append("")
        elif tag == "title":
            self._in = "title"

    def handle_endtag(self, tag):
        if tag in ("script", "title"):
            self._in = None

    def handle_data(self, data):
        if self._in == "ld":
            self.structured[-1] += data
        elif self._in == "title":
            self.title += data


def _head() -> _Head:
    parser = _Head()
    parser.feed(INDEX.read_text(encoding="utf-8"))
    return parser


def test_the_preview_and_search_tags_are_there():
    head = _head()
    meta = head.meta
    for name in ("description", "robots", "og:type", "og:site_name", "og:title", "og:description", "og:url",
                 "og:image", "twitter:card", "twitter:title", "twitter:description", "twitter:image"):
        assert meta.get(name), f"index.html lacks {name}"
    assert meta["og:image"].startswith("https://") and meta["twitter:image"].startswith("https://")
    assert meta["og:url"] == SITE
    assert "max-image-preview:large" in meta["robots"] and "noindex" not in meta["robots"]
    assert head.title.startswith(TITLE_START) and meta["og:title"].startswith(TITLE_START)


def test_the_price_is_not_promised():
    # "Free for now": the price is not decided (owner, 06.12.2026; task 48.25).
    meta = _head().meta
    for name in ("description", "og:description", "twitter:description"):
        assert "free for now" in meta[name].lower(), name
        assert not re.search(r"for free|free chess for everyone", meta[name], re.I), name


def test_no_static_canonical_or_alternates():
    links = _head().links
    assert not [link for link in links if link.get("rel") == "canonical"]
    assert not [link for link in links if link.get("rel") == "alternate" and "hreflang" in link]


def test_the_structured_data_names_the_site_and_who_runs_it():
    graphs = [json.loads(block) for block in _head().structured]
    assert len(graphs) == 1 and graphs[0]["@context"] == "https://schema.org"
    nodes = {node["@type"]: node for node in graphs[0]["@graph"]}
    site, organization = nodes["WebSite"], nodes["Organization"]
    assert site["url"] == SITE and site["name"] == "regence"
    assert {"regence.club", TITLE_START} <= set(site["alternateName"])
    assert organization["url"] == SITE and organization["logo"].startswith("https://")
    assert organization["sameAs"] and all(page.startswith("https://") for page in organization["sameAs"])
