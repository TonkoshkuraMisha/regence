"""
Only files whose address names their content are cached for a year (cold audit 20.12, task 39.102). `location /assets/`
used to send `immutable` for a year to everything under /assets/, but frontend/public/assets/ (pieces, textures,
patterns, champions) is copied by Vite without a hash, at fixed addresses, and is replaced in place: browsers and
Cloudflare kept the old file next to new ones. This guard reads the shipped files:

- the year-long `immutable` location matches only files directly in /assets/ (where Vite writes its hashed build files);
- the subfolders get a short cache, and so does their fallback to an earlier release;
- frontend/public/assets/ holds only folders (an unhashed file directly in /assets/ would be cached for a year);
- the Vite config does not move its hashed files into a subfolder (they would lose the year).

`nginx -t` on these files runs in CI's production stack job (the image is built from them).
"""

import re
from pathlib import Path

FRONTEND = Path(__file__).resolve().parent.parent / "frontend"
LOCATIONS = (FRONTEND / "nginx_locations.inc").read_text(encoding="utf-8")
HASHED = '"^/assets/[^/]+$"'
YEAR = "max-age=31536000, immutable"


def _body(header: str) -> str:
    start = LOCATIONS.index(header)
    return LOCATIONS[start : LOCATIONS.index("}", start)]


def test_only_files_directly_in_assets_are_immutable():
    assert YEAR in _body(f"location ~ {HASHED} {{")
    assert YEAR in _body("location @previous_release {")
    assert YEAR not in _body("location /assets/ {")
    assert YEAR not in _body("location @previous_release_unhashed {")
    assert LOCATIONS.count(YEAR) == 2  # no other location hands out a year
    pattern = re.compile(HASHED.strip('"'))
    assert pattern.match("/assets/ArenaPages-cIWJloNC.js")
    assert pattern.match("/assets/index-B2x9_kQe.css")
    assert not pattern.match("/assets/pieces/lewis/wK.svg")
    assert not pattern.match("/assets/textures/wood.webp")


def test_the_unhashed_subfolders_are_cached_briefly_and_fall_back_briefly():
    for header in ("location /assets/ {", "location @previous_release_unhashed {"):
        assert 'add_header Cache-Control "public, max-age=3600";' in _body(header)
    assert "try_files $uri @previous_release_unhashed;" in _body("location /assets/ {")


def test_public_assets_hold_only_folders():
    loose = [path.name for path in (FRONTEND / "public" / "assets").iterdir() if not path.is_dir()]
    assert loose == [], "an unhashed file directly in /assets/ would be cached for a year: put it in a subfolder"


def test_vite_keeps_its_hashed_files_directly_in_assets():
    config = (FRONTEND / "vite.config.ts").read_text(encoding="utf-8")
    for option in ("assetsDir", "assetFileNames", "chunkFileNames", "entryFileNames"):
        assert option not in config, f"{option} may move hashed files out of /assets/: update nginx_locations.inc too"
