#!/usr/bin/env bash
# An update of the running production stack leaves the site without an API answer for at most MAX_GAP_S (task 39.113).
#
# It runs the real update script (scripts/deploy/update.sh) against the stack CI has just started, with new image ids
# for the API and web (a label on top of the built images, so `up -d` recreates them as a release does), and probes an
# API path through nginx every PROBE_S: the API answers 404 for it, anything else (a 502 from nginx, no connection while
# `web` restarts) is a gap. A player's WebSocket is held open through nginx all along (scripts/ci/ws_holder.py): an open
# socket is what keeps the old nginx alive on its graceful stop. It fails when the longest gap is longer than MAX_GAP_S,
# when nginx answered 502 at all (it had no API to reach), when the API or web container was not replaced or no socket
# was held (the check would prove nothing), or when the update leaves more than one API or the drain on. The 0.19.26 deploy, with a plain `up -d`, had a 17 s gap.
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
holder=""
cleanup() {
  [ -n "$probe_pid" ] && kill "$probe_pid" 2>/dev/null
  [ -n "$holder" ] && docker rm -f "$holder" >/dev/null 2>&1
  rm -f "$log"
}
trap cleanup EXIT

[ "$(curl -s -o /dev/null -w '%{http_code}' -m 2 "$PROBE")" = 404 ] || { echo "the probe path does not answer 404 before the update"; exit 1; }

# New image ids, as a release has: the same content with one more label.
for image in regence-backend:latest regence-web:latest; do
  printf 'FROM %s\nLABEL regence.redeploy-check="%s"\n' "$image" "$(date +%s%N)" | docker build -q -t "$image" - >/dev/null
done
api_before=$(docker compose ps -q api)
web_before=$(docker compose ps -q web)

network=$(docker inspect -f '{{range $name, $_ := .NetworkSettings.Networks}}{{$name}}{{end}}' "$web_before")
ci_dir=$(cygpath -m "$PWD/scripts/ci" 2>/dev/null || echo "$PWD/scripts/ci")   # Docker's path on a Windows machine
holder=$(MSYS_NO_PATHCONV=1 docker run -d --network "$network" -v "$ci_dir:/ci:ro" --entrypoint python regence-backend:latest \
  /ci/ws_holder.py http://web)
for _ in $(seq 1 60); do docker logs "$holder" 2>&1 | grep -qx open && break; sleep 0.5; done
docker logs "$holder" 2>&1 | grep -qx open || { echo "no WebSocket could be held open"; docker logs "$holder"; exit 1; }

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
[ "$(docker compose ps -aq api | wc -l)" -eq 1 ] || { echo "more than one API container is left"; exit 1; }
curl -fsS "$BASE_URL/health" | grep -q '"drain":"off"' || { echo "the update left the drain on"; exit 1; }
# One open at the start, one after the old API stopped, one after the old web stopped: a socket spanned both restarts.
opens=$(docker logs "$holder" 2>&1 | grep -cx open || true)
echo "WebSocket opens during the check: $opens"
[ "$opens" -ge 3 ] || { echo "the WebSocket was not open across both restarts"; docker logs "$holder" | tail -10; exit 1; }

# The longest stretch from the last 404 before a failed probe to the first 404 after it.
read -r gap_ms bad <<<"$(awk '
  $2 == "404" { if (down) { gap = $1 - last; if (gap > worst) worst = gap; down = 0 } last = $1; next }
  { down = 1; bad++ }
  END { if (down) worst = -1; print worst + 0, bad + 0 }' "$log")"
[ "$gap_ms" -ge 0 ] || { echo "the API did not answer again after the update"; tail -20 "$log"; exit 1; }
echo "probes without an API answer: $bad; longest gap: ${gap_ms} ms (limit ${MAX_GAP_S} s)"
awk '$2 != "404"' "$log" | head -40
[ "$gap_ms" -le $(( MAX_GAP_S * 1000 )) ]
# A 502 is nginx with no API it can reach: with the old and the new API both known to it, the swap gives none. The
# release 0.19.27 run had 4.5 s of them - the old API stopped before nginx had looked the new one up (task 39.114).
bad_gateway=$(grep -c ' 502$' "$log" || true)
[ "$bad_gateway" -eq 0 ] || { echo "nginx answered 502 $bad_gateway times: it lost every API during the swap"; exit 1; }
