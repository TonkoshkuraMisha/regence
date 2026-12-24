"""
/sitemap.xml (task 48.25): the public pages a search engine is given, through the client's real path (an HTTP request),
and the rules behind it - where the pages come from, the language versions, lastmod from the content file's time (an
injected file time, not the machine's clock), and the mirrors that must not drift: the server's site languages against
the client's, every listed app page against the client's routes.
"""

import json
import os
import re
from datetime import UTC, date, datetime
from pathlib import Path
from xml.etree import ElementTree

from src.core.config import settings
from src.core.languages import DEFAULT_LANGUAGE, SITE_LANGUAGES
from src.services import sitemap
from src.services.client_content import LESSON_COURSES_FILE
from src.services.mate_course import COURSE

ROOT = Path(__file__).resolve().parent.parent
NS = {"s": sitemap.SITEMAP_NS, "x": sitemap.XHTML_NS}
OTHER = next(language for language in SITE_LANGUAGES if language != DEFAULT_LANGUAGE)


def _entries(body: bytes) -> dict[str, dict]:
    tree = ElementTree.fromstring(body)
    entries = {}
    for url in tree.findall("s:url", NS):
        lastmod = url.find("s:lastmod", NS)
        entries[url.findtext("s:loc", namespaces=NS)] = {
            "lastmod": lastmod.text if lastmod is not None else None,
            "alternates": {link.get("hreflang"): link.get("href") for link in url.findall("x:link", NS)},
        }
    return entries


def test_the_sitemap_lists_the_public_pages_in_every_language(client):
    response = client.get("/sitemap.xml")
    assert response.status_code == 200
    assert response.headers["content-type"] == "application/xml"
    entries = _entries(response.content)
    base = settings.PUBLIC_BASE_URL.rstrip("/")

    classic = sorted((sitemap.CONTENT_ROOT / "classics").glob("*.json"))[0].stem
    exercise = json.loads((sitemap.CONTENT_ROOT / "endgames.json").read_text(encoding="utf-8"))[0]["id"]
    lesson = json.loads(next(file for file in sorted((sitemap.CONTENT_ROOT / "lessons").glob("*.json"))
                             if file.name != LESSON_COURSES_FILE).read_text(encoding="utf-8"))["id"]
    for path in ("/", "/learn", "/puzzles", "/terms", f"/learn/mates/{COURSE[0]}", f"/learn/classics/{classic}",
                 f"/learn/endgames/{exercise}", f"/learn/{lesson}"):
        plain, other = f"{base}{path}", f"{base}{path}?lang={OTHER}"
        assert plain in entries and other in entries, path
        alternates = {DEFAULT_LANGUAGE: plain, OTHER: other, sitemap.X_DEFAULT: plain}
        assert entries[plain]["alternates"] == alternates == entries[other]["alternates"], path

    assert not [loc for loc in entries if re.search(r"/(messages|moderation|design|challenge|study)(/|$|\?)", loc)]
    assert not [loc for loc in entries if loc.endswith(("/learn/courses", "/learn/courses?lang=uk"))]
    assert len(entries) == len(sitemap.site_pages()) * len(SITE_LANGUAGES)


def test_lastmod_is_the_day_the_page_s_own_content_file_was_written(tmp_path):
    (tmp_path / "classics").mkdir()
    (tmp_path / "lessons").mkdir()
    classic = tmp_path / "classics" / "a-b-1900.json"
    classic.write_text("{}", encoding="utf-8")
    endgames = tmp_path / "endgames.json"
    endgames.write_text(json.dumps([{"id": "kq-k"}, {"id": "kr-k"}]), encoding="utf-8")
    lesson = tmp_path / "lessons" / "first.json"
    lesson.write_text(json.dumps({"id": "first-steps"}), encoding="utf-8")
    (tmp_path / "lessons" / LESSON_COURSES_FILE).write_text("[]", encoding="utf-8")
    written = {classic: datetime(2026, 11, 20, 23, 30, tzinfo=UTC), endgames: datetime(2026, 12, 1, tzinfo=UTC),
               lesson: datetime(2026, 12, 19, 8, tzinfo=UTC)}
    for file, moment in written.items():
        os.utime(file, (moment.timestamp(), moment.timestamp()))

    assert sitemap.content_pages(tmp_path) == [
        sitemap.Page("/learn/classics/a-b-1900", date(2026, 11, 20)),
        sitemap.Page("/learn/endgames/kq-k", date(2026, 12, 1)),
        sitemap.Page("/learn/endgames/kr-k", date(2026, 12, 1)),
        sitemap.Page("/learn/first-steps", date(2026, 12, 19)),
    ]
    entries = _entries(sitemap.render("https://example.org/", sitemap.content_pages(tmp_path)))
    assert entries["https://example.org/learn/first-steps"]["lastmod"] == "2026-12-19"
    assert entries[f"https://example.org/learn/first-steps?lang={OTHER}"]["lastmod"] == "2026-12-19"
    # The app's own pages have no content file: no date is made up for them.
    assert _entries(sitemap.render("https://example.org", [sitemap.Page("/learn")]))["https://example.org/learn"][
        "lastmod"] is None


def test_a_broken_content_file_leaves_out_only_its_own_pages(tmp_path, caplog):
    (tmp_path / "classics").mkdir()
    (tmp_path / "lessons").mkdir()
    (tmp_path / "classics" / "a-b-1900.json").write_text("{}", encoding="utf-8")
    (tmp_path / "lessons" / "good.json").write_text(json.dumps({"id": "good"}), encoding="utf-8")
    (tmp_path / "lessons" / "torn.json").write_text("{not json", encoding="utf-8")
    (tmp_path / "lessons" / "nameless.json").write_text(json.dumps({"steps": []}), encoding="utf-8")
    # endgames.json is missing altogether.

    with caplog.at_level("ERROR", logger="src.services.sitemap"):
        paths = [page.path for page in sitemap.content_pages(tmp_path)]

    assert paths == ["/learn/classics/a-b-1900", "/learn/good"]
    logged = " ".join(record.getMessage() for record in caplog.records)
    assert "endgames.json" in logged and "torn.json" in logged and "nameless.json" in logged


def test_the_server_site_languages_match_the_client():
    core = (ROOT / "frontend" / "src" / "i18n" / "core.ts").read_text(encoding="utf-8")
    languages = re.search(r"export const LANGUAGES = \[([^\]]+)\]", core)
    default = re.search(r"export const DEFAULT_LANGUAGE: Language = '(\w+)'", core)
    assert languages and default, "the language list of i18n/core.ts was not found"
    assert tuple(re.findall(r"'(\w+)'", languages.group(1))) == SITE_LANGUAGES
    assert default.group(1) == DEFAULT_LANGUAGE


def test_every_listed_app_page_is_a_client_route():
    routes = set(re.findall(r'path="([^"]*)"', (ROOT / "frontend" / "src" / "App.tsx").read_text(encoding="utf-8")))
    assert set(sitemap.PUBLIC_PATHS) <= routes, set(sitemap.PUBLIC_PATHS) - routes
    for prefix in ("/learn/mates/:theme", "/learn/classics/:gameId", "/learn/endgames/:exerciseId", "/learn/:lessonId"):
        assert prefix in routes, prefix
