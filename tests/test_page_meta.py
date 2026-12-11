"""
Guard for task 48.11: the page metadata a crawler or a messenger reads. The client is built in the browser, so the
static tags of frontend/index.html are all a link preview or a search engine sees: a description, Open Graph and
Twitter cards with an absolute image, the canonical address and the hreflang alternates of both site languages
(?lang= is read by frontend/src/i18n/index.tsx). Removing one of them fails here.
"""

import re
from html.parser import HTMLParser
from pathlib import Path

INDEX = Path(__file__).resolve().parent.parent / "frontend" / "index.html"
SITE = "https://regence.club/"
LANGUAGES_FILE = Path(__file__).resolve().parent.parent / "frontend" / "src" / "i18n" / "core.ts"


class _Head(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.meta: dict[str, str] = {}
        self.links: list[dict[str, str]] = []

    def handle_starttag(self, tag, attrs):
        values = {k: v or "" for k, v in attrs}
        if tag == "meta":
            name = values.get("name") or values.get("property")
            if name:
                self.meta[name] = values.get("content", "")
        elif tag == "link":
            self.links.append(values)


def _head() -> _Head:
    parser = _Head()
    parser.feed(INDEX.read_text(encoding="utf-8"))
    return parser


def test_the_preview_and_search_tags_are_there():
    meta = _head().meta
    for name in ("description", "og:type", "og:site_name", "og:title", "og:description", "og:url", "og:image",
                 "twitter:card", "twitter:title", "twitter:description", "twitter:image"):
        assert meta.get(name), f"index.html lacks {name}"
    assert meta["og:image"].startswith("https://") and meta["twitter:image"].startswith("https://")
    assert meta["og:url"] == SITE


def test_canonical_and_an_alternate_for_every_site_language():
    links = _head().links
    assert {"rel": "canonical", "href": SITE}.items() <= next(link for link in links if link.get("rel") == "canonical").items()
    alternates = {link["hreflang"]: link["href"] for link in links
                  if link.get("rel") == "alternate" and "hreflang" in link}
    languages = re.search(r"LANGUAGES = \[([^\]]+)\]", LANGUAGES_FILE.read_text(encoding="utf-8"))
    assert languages, "the language list of i18n/core.ts was not found"
    for code in re.findall(r"'(\w+)'", languages.group(1)):
        assert alternates.get(code) == f"{SITE}?lang={code}", f"no hreflang alternate for {code}"
    assert alternates.get("x-default") == SITE
