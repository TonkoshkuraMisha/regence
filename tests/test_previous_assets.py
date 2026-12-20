"""
A deploy keeps the lazily loaded files of earlier releases (task 44.9, owner report of 08.12.2026: a page opened before a
deploy asked for a part of itself the new image no longer had, reloaded in the middle of a game, and the game chat was
lost). The pieces must fit together, and the keeping script must keep new files, never overwrite old ones and drop only
files older than KEEP_DAYS:
- frontend/docker-entrypoint.d/40-keep-previous-assets.sh copies the release's /assets/ into the archive at start;
- frontend/Dockerfile ships it into /docker-entrypoint.d/ (the official nginx image runs it before serving);
- docker-compose.prod.yml mounts the volume web_previous_assets at the script's archive directory;
- nginx serves /assets/ from the release first and from the archive (@previous_release) second.
"""

import os
import re
import shutil
import subprocess
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "frontend" / "docker-entrypoint.d" / "40-keep-previous-assets.sh"
ARCHIVE = "/usr/share/nginx/previous/assets"
DAY_S = 24 * 3600


def test_the_pieces_point_at_the_same_archive():
    script = SCRIPT.read_text(encoding="utf-8")
    assert f'PREVIOUS_DIR="${{PREVIOUS_DIR:-{ARCHIVE}}}"' in script
    dockerfile = (ROOT / "frontend" / "Dockerfile").read_text(encoding="utf-8")
    assert "docker-entrypoint.d/40-keep-previous-assets.sh /docker-entrypoint.d/" in dockerfile
    assert f"mkdir -p {ARCHIVE}" in dockerfile
    compose = (ROOT / "docker-compose.prod.yml").read_text(encoding="utf-8")
    assert f"web_previous_assets:{ARCHIVE}" in compose
    assert re.search(r"^volumes:\n(?:  .+\n)*  web_previous_assets:", compose, re.MULTILINE)
    locations = (ROOT / "frontend" / "nginx_locations.inc").read_text(encoding="utf-8")
    for location, fallback in (('location ~ "^/assets/[^/]+$" {', "@previous_release"),
                               ("location /assets/ {", "@previous_release_unhashed")):
        assets = locations[locations.index(location):]
        assert f"try_files $uri {fallback};" in assets[:assets.index("}")]
        previous = locations[locations.index(f"location {fallback} {{"):]
        assert "root /usr/share/nginx/previous;" in previous[:previous.index("}")]


@pytest.mark.skipif(shutil.which("sh") is None, reason="no POSIX shell")
def test_the_script_keeps_new_files_never_overwrites_and_drops_only_old_ones(tmp_path):
    current, archive = tmp_path / "assets", tmp_path / "previous"
    current.mkdir()
    archive.mkdir()
    (current / "index-new.js").write_text("new release", encoding="utf-8")
    (current / "shared.js").write_text("rebuilt", encoding="utf-8")
    (archive / "shared.js").write_text("first deploy", encoding="utf-8")
    (archive / "chart-recent.js").write_text("a week ago", encoding="utf-8")
    (archive / "chart-ancient.js").write_text("a month ago", encoding="utf-8")
    now = time.time()
    os.utime(archive / "chart-recent.js", (now - 7 * DAY_S, now - 7 * DAY_S))
    os.utime(archive / "chart-ancient.js", (now - 30 * DAY_S, now - 30 * DAY_S))

    env = {**os.environ, "ASSETS_DIR": str(current), "PREVIOUS_DIR": str(archive), "KEEP_DAYS": "14"}
    subprocess.run([shutil.which("sh") or "sh", str(SCRIPT)], env=env, check=True, capture_output=True)

    assert sorted(path.name for path in archive.iterdir()) == ["chart-recent.js", "index-new.js", "shared.js"]
    assert (archive / "shared.js").read_text(encoding="utf-8") == "first deploy"     # never overwritten


@pytest.mark.skipif(shutil.which("sh") is None, reason="no POSIX shell")
def test_a_failed_copy_warns_and_lets_nginx_start(tmp_path):
    """
    Keeping old files is a convenience (cold audit 13.12, task 39.77): when the archive cannot take the release (here a
    file stands where a directory must go - the same refusal as a full or read-only volume), the script warns and exits
    0, so the nginx entrypoint goes on; before, `set -e` stopped it and web restarted in a loop.
    """
    current, archive = tmp_path / "assets", tmp_path / "previous"
    (current / "chunks").mkdir(parents=True)
    (current / "chunks" / "game.js").write_text("new release", encoding="utf-8")
    archive.mkdir()
    (archive / "chunks").write_text("not a directory", encoding="utf-8")

    env = {**os.environ, "ASSETS_DIR": str(current), "PREVIOUS_DIR": str(archive), "KEEP_DAYS": "14"}
    done = subprocess.run([shutil.which("sh") or "sh", str(SCRIPT)], env=env, capture_output=True, text=True)

    assert done.returncode == 0, done.stderr
    assert "copying into" in done.stderr and "failed" in done.stderr
