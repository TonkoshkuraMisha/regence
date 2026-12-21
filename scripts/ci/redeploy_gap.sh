#!/usr/bin/env bash
# An update of the running production stack leaves the site without an API answer for at most MAX_GAP_S (task 39.113).
#
# It runs the real update script (scripts/deploy/update.sh) against the stack CI has just started, with new image ids
# for the API and web (a label on top of the built images, so `up -d` recreates them as a release does), and probes an
# API path through nginx every PROBE_S: the API answers 404 for it, anything else (a 502 from nginx, no connection while
# `web` restarts) is a gap. It fails when the longest gap is longer than MAX_GAP_S, or when the API or web container was
# not replaced (the check would prove nothing). The 0.19.26 deploy, with a plain `up -d`, had a 17 s gap.
#
# Usage (from the repository root, the stack up on BASE_URL): bash scripts/ci/redeploy_gap.sh
set -euo pipefail

BASE_URL=${BASE_URL:-http://localhost:8080}
MAX_GAP_S=${MAX_GAP_S:-5}
PROBE_S=0.25
PROBE="$BASE_URL/api/v1/redeploy-probe"
export COMPOSE_FILE=${COMPOSE_FILE:-docker-compose.prod.yml}

log=$(mktemp)
probe_pid=""
cleanup() { [ -n "$probe_pid" ] && kill "$probe_pid" 2>/dev/null; rm -f "$log"; }
trap cleanup EXIT

[ "$(curl -s -o /dev/null -w '%{http_code}' -m 2 "$PROBE")" = 404 ] || { echo "the probe path does not answer 404 before the update"; exit 1; }

# New image ids, as a release has: the same content with one more label.
for image in regence-backend:latest regence-web:latest; do
  printf 'FROM %s\nLABEL regence.redeploy-check="%s"\n' "$image" "$(date +%s%N)" | docker build -q -t "$image" - >/dev/null
done
api_before=$(docker compose ps -q api)
web_before=$(docker compose ps -q web)

( while true; do
    printf '%s %s\n' "$(date +%s%3N)" "$(curl -s -o /dev/null -w '%{http_code}' -m 2 "$PROBE" || true)"
    sleep "$PROBE_S"
  done ) > "$log" &
probe_pid=$!

SKIP_BUILD=1 bash scripts/deploy/update.sh
sleep 3
kill "$probe_pid"; probe_pid=""

[ "$(docker compose ps -q api)" != "$api_before" ] || { echo "the API container was not replaced"; exit 1; }
[ "$(docker compose ps -q web)" != "$web_before" ] || { echo "the web container was not replaced"; exit 1; }

# The longest stretch from the last 404 before a failed probe to the first 404 after it.
read -r gap_ms bad <<<"$(awk '
  $2 == "404" { if (down) { gap = $1 - last; if (gap > worst) worst = gap; down = 0 } last = $1; next }
  { down = 1; bad++ }
  END { if (down) worst = -1; print worst + 0, bad + 0 }' "$log")"
[ "$gap_ms" -ge 0 ] || { echo "the API did not answer again after the update"; tail -20 "$log"; exit 1; }
echo "probes without an API answer: $bad; longest gap: ${gap_ms} ms (limit ${MAX_GAP_S} s)"
awk '$2 != "404"' "$log" | head -40
[ "$gap_ms" -le $(( MAX_GAP_S * 1000 )) ]
