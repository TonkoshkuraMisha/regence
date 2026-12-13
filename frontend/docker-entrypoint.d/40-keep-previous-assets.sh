#!/bin/sh
# --- FILE: frontend/docker-entrypoint.d/40-keep-previous-assets.sh ---
# Keeps the lazily loaded files of earlier releases (task 44.9, owner report of 08.12.2026: a page opened before a
# deploy asked for a part of itself that the new image no longer had, reloaded in the middle of a game, and the game
# chat was lost). The official nginx image runs /docker-entrypoint.d/*.sh before it starts serving.
#
# How: the current release's /assets/ files are copied into the volume web_previous_assets (docker-compose.prod.yml,
# mounted at PREVIOUS_DIR) without overwriting; files no release has needed for KEEP_DAYS days are removed (a copy keeps
# the time of its first deploy). nginx serves /assets/ from the current release first and from this archive second
# (nginx_locations.inc, @previous_release). The directories are variables so tests/test_previous_assets.py can run it.
# Keeping old files is a convenience: when the copy or the cleanup fails (a full or read-only volume) the script warns and
# lets nginx start - before, `set -e` stopped the entrypoint and web restarted in a loop (cold audit 13.12, task 39.77).
set -eu

ASSETS_DIR="${ASSETS_DIR:-/usr/share/nginx/html/assets}"
PREVIOUS_DIR="${PREVIOUS_DIR:-/usr/share/nginx/previous/assets}"
# How long a file of an older release stays reachable: longer than any tab stays open without a reload.
KEEP_DAYS="${KEEP_DAYS:-14}"

if [ ! -d "$ASSETS_DIR" ] || [ ! -d "$PREVIOUS_DIR" ]; then
    echo "keep-previous-assets: $ASSETS_DIR or $PREVIOUS_DIR is missing, nothing kept" >&2
    exit 0
fi
if ! cp -R -n "$ASSETS_DIR"/. "$PREVIOUS_DIR"/; then
    echo "keep-previous-assets: copying into $PREVIOUS_DIR failed (full or read-only?), this release is not kept" >&2
fi
if ! find "$PREVIOUS_DIR" -type f -mtime +"$KEEP_DAYS" -delete; then
    echo "keep-previous-assets: removing old files from $PREVIOUS_DIR failed" >&2
fi
echo "keep-previous-assets: $(find "$PREVIOUS_DIR" -type f | wc -l) files of this and earlier releases kept" >&2
