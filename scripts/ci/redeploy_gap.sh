#!/usr/bin/env bash
# An update of the running production stack leaves the site without an API answer for at most MAX_GAP_S (task 39.113).
#
# It runs the real update script (scripts/deploy/update.sh) against the stack CI has just started, with new image ids
# for the API and web (a label on top of the built images, so `up -d` recreates them as a release does), and probes an
# API path through nginx every PROBE_S: the API answers 404 for it, anything else (a 502 from nginx, no connection while
# `web` restarts) is a gap. A player's WebSocket is held open through nginx all along (scripts/ci/ws_holder.py): an open
# socket is what keeps the old nginx alive on its graceful stop. It fails when the longest gap is longer than MAX_GAP_S,
# when nginx answered 502 before `web` was recreated (it had no API to reach during the API swap), when the API or web
# container was not replaced or no socket was held (the check would prove nothing), or when the update leaves more
# than one API or the drain on. The 0.19.26 deploy, with a plain `up -d`, had a 17 s gap.
#
# It also reads the drain every 0.25 s straight from the API over the stack's network (scripts/ci/drain_watch.py - nginx
# limits /health to 30 requests a minute) and fails when new games were refused (the drain on) longer than MAX_PAUSE_S
# at a stretch, or when no drain was seen at all (the measurement would prove nothing): an update must not stop play
# (owner decision of 22.12.2026). The update's drain then began before the migrations and waited for every running
# game, and as the site's arenas run around the clock the 0.19.30 update refused every new game for 10 minutes; its
# only drain now covers the old API's stop (a few seconds).
#
# It reports how long each close left the held socket without one (ws_holder.py "gap <ms> <code>", task 39.131) and
# fails when the gap after the old API's own close (1012, service restart) is longer than MAX_RESTART_GAP_MS, or when no
# such close was seen: the site's client comes back within 0.6 s of a 1012 (frontend/src/services/gameSocket.ts), counting
# on the new API to take the socket - and a player to move pays every second of that gap from their clock, unrefunded.
# The limit leaves room for one refused attempt on a slow runner (the holder's 0.6 s, a ticket, a retry 0.5 s later).
# It also fails when the gap after the old nginx's drop (no close frame, "none") is longer than MAX_WEB_GAP_MS, or when
# no such drop was seen (task 39.137): a live game's client retries within half a second for QUICK_WINDOW_MS after a
# drop, and a new nginx that listens only later sends its players back to the long, doubling pauses.
#
# Usage (from the repository root, the stack up on BASE_URL): bash scripts/ci/redeploy_gap.sh
set -euo pipefail

BASE_URL=${BASE_URL:-http://localhost:8080}
MAX_GAP_S=${MAX_GAP_S:-5}
MAX_PAUSE_S=${MAX_PAUSE_S:-20}
MAX_RESTART_GAP_MS=${MAX_RESTART_GAP_MS:-2000}
MAX_WEB_GAP_MS=${MAX_WEB_GAP_MS:-3000}
PROBE_S=0.25
PROBE="$BASE_URL/api/v1/redeploy-probe"
export COMPOSE_FILE=${COMPOSE_FILE:-docker-compose.prod.yml}

log=$(mktemp)
drain_log=$(mktemp)  # "<ms> draining|off|unknown <database>" from the API (drain_watch.py); empty is no answer
web_mark=$(mktemp)   # when the update starts recreating `web`: a new nginx's first lookup may 502, the swap may not
probe_pid=""
holder=""
watcher=""
cleanup() {
  [ -n "$probe_pid" ] && kill "$probe_pid" 2>/dev/null
  [ -n "$holder" ] && docker rm -f "$holder" >/dev/null 2>&1
  [ -n "$watcher" ] && docker rm -f "$watcher" >/dev/null 2>&1
  rm -f "$log" "$drain_log" "$web_mark"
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
watcher=$(MSYS_NO_PATHCONV=1 docker run -d --network "$network" -v "$ci_dir:/ci:ro" --entrypoint python regence-backend:latest \
  /ci/drain_watch.py http://api:8000)
for _ in $(seq 1 60); do docker logs "$watcher" 2>&1 | grep -q ' off ' && break; sleep 0.5; done
docker logs "$watcher" 2>&1 | grep -q ' off ' || { echo "the API's drain state could not be read"; docker logs "$watcher" | tail -5; exit 1; }

( while true; do
    printf '%s %s\n' "$(date +%s%3N)" "$(curl -s -o /dev/null -w '%{http_code}' -m 2 "$PROBE" || true)"
    sleep "$PROBE_S"
  done ) > "$log" &
probe_pid=$!

SKIP_BUILD=1 bash scripts/deploy/update.sh | while IFS= read -r line; do
  printf '%s\n' "$line"
  if [ "$line" = "recreating web" ]; then date +%s%3N > "$web_mark"; fi
done
sleep 3
kill "$probe_pid"; probe_pid=""
docker logs "$watcher" > "$drain_log" 2>&1

[ "$(docker compose ps -q api)" != "$api_before" ] || { echo "the API container was not replaced"; exit 1; }
[ "$(docker compose ps -q web)" != "$web_before" ] || { echo "the web container was not replaced"; exit 1; }
[ "$(docker compose ps -aq api | wc -l)" -eq 1 ] || { echo "more than one API container is left"; exit 1; }
curl -fsS "$BASE_URL/health" | grep -q '"drain":"off"' || { echo "the update left the drain on"; exit 1; }
# One open at the start, one after the old API stopped, one after the old web stopped: a socket spanned both restarts.
opens=$(docker logs "$holder" 2>&1 | grep -cx open || true)
echo "WebSocket opens during the check: $opens"
[ "$opens" -ge 3 ] || { echo "the WebSocket was not open across both restarts"; docker logs "$holder" | tail -10; exit 1; }
gaps=$(docker logs "$holder" 2>&1 | grep '^gap ' || true)
echo "time without a socket after each close (gap, ms, close code):"
echo "$gaps"
restart_gap=$(echo "$gaps" | awk '$3 == "1012" { seen = 1; if ($2 > worst) worst = $2 } END { print seen ? worst + 0 : -1 }')
[ "$restart_gap" -ge 0 ] || { echo "no socket was closed with 1012 by the old API: the measurement proves nothing"; exit 1; }
[ "$restart_gap" -le "$MAX_RESTART_GAP_MS" ] || {
  echo "after the old API's close the socket waited ${restart_gap} ms for the new API (limit ${MAX_RESTART_GAP_MS} ms)"; exit 1; }
web_gap=$(echo "$gaps" | awk '$3 == "none" { seen = 1; if ($2 > worst) worst = $2 } END { print seen ? worst + 0 : -1 }')
[ "$web_gap" -ge 0 ] || { echo "no socket was dropped by the old nginx: the measurement proves nothing"; exit 1; }
[ "$web_gap" -le "$MAX_WEB_GAP_MS" ] || {
  echo "after the old nginx dropped the socket it waited ${web_gap} ms for the new one (limit ${MAX_WEB_GAP_MS} ms)"; exit 1; }

# The longest stretch from the last 404 before a failed probe to the first 404 after it.
read -r gap_ms bad <<<"$(awk '
  $2 == "404" { if (down) { gap = $1 - last; if (gap > worst) worst = gap; down = 0 } last = $1; next }
  { down = 1; bad++ }
  END { if (down) worst = -1; print worst + 0, bad + 0 }' "$log")"
[ "$gap_ms" -ge 0 ] || { echo "the API did not answer again after the update"; tail -20 "$log"; exit 1; }
# A 502 is nginx with no API it can reach: with the old and the new API both known to it, the swap gives none. The
# release 0.19.27 run had 4.5 s of them - the old API stopped before nginx had looked the new one up (task 39.114).
[ -s "$web_mark" ] || { echo "the update never reached the web step"; exit 1; }
swap_502=$(awk -v until="$(cat "$web_mark")" '$1 < until && $2 == "502"' "$log" | wc -l)
echo "probes without an API answer: $bad; longest gap: ${gap_ms} ms (limit ${MAX_GAP_S} s)"
echo "502 answers while the API was swapped: $swap_502"
awk '$2 != "404"' "$log" | head -40
[ "$swap_502" -eq 0 ] || { echo "nginx answered 502 while the API was swapped: it knew no live API"; exit 1; }

# The longest stretch of refused starts: from a first "draining" to the first "off" after it (a probe without an
# answer, or "unknown", is neither, so it does not cut a stretch short). The states are src/main.py's _drain_state.
read -r pause_ms on_probes <<<"$(awk '
  $2 == "draining" { if (!on) { since = $1; on = 1 } seen++; next }
  $2 == "off" { if (on) { if ($1 - since > worst) worst = $1 - since; on = 0 } }
  END { if (on) worst = -1; print worst + 0, seen + 0 }' "$drain_log")"
echo "new games refused (the drain on) for ${pause_ms} ms at most, over ${on_probes} probes (limit ${MAX_PAUSE_S} s)"
[ "$pause_ms" -ge 0 ] || { echo "the drain was still on when the update ended"; tail -5 "$drain_log"; exit 1; }
# The handover drain lasts at least the old API's stop and two short commands: a check that saw none measured nothing.
[ "$on_probes" -ge 1 ] || { echo "no drain was seen during the update: the measurement proves nothing"; exit 1; }
[ "$pause_ms" -le $(( MAX_PAUSE_S * 1000 )) ] || { echo "the update refused new games too long: it must not stop play"; exit 1; }
[ "$gap_ms" -le $(( MAX_GAP_S * 1000 )) ] || { echo "the site was without an API answer too long"; exit 1; }
