#!/usr/bin/env bash
# An update that changes a data store's compose entry recreates it under a short drain (task 39.222).
#
# The 0.19.92 deploy carried a new PostgreSQL archive_command (task 39.213): scripts/deploy/update.sh would have
# recreated `db` with no drain - `compose run migrate` converges its dependencies first, and the plain `up -d` after the
# handover would too - so new games started into ~7 s without a database and failed instead of waiting through "the
# server is restarting"; it was done by hand. Now the script compares each store's compose config hash before it builds
# anything, runs migrate alone, and recreates a changed store inside the handover's drain, ending it once the API reads
# the store again.
#
# This check runs the real update script against the stack CI has started, with a different DB_SHM_SIZE: the db entry
# changes as a release's would, Redis's does not. It reads the drain every 0.25 s straight from the API
# (scripts/ci/drain_watch.py, with the API's database check) and fails when the db container was not replaced, when
# Redis was (only a changed store may restart), when the new db does not have the new /dev/shm (task 39.222's own
# setting), when the API ever reported the database unavailable while the drain was off (new games could start without
# it) or never saw it unavailable while Docker's own events cannot date the restart inside the drain either (the check
# would prove nothing; task 39.231: a probe every 0.25 s can miss a restart of about a second), when there was
# more than one stretch of refused starts or one longer than MAX_PAUSE_S, when the drain is left on, or when the new db
# does not archive a fresh WAL segment (task 39.213's command, run there).
#
# Usage (from the repository root, after scripts/ci/redeploy_gap.sh on the running stack): bash scripts/ci/redeploy_store.sh
set -euo pipefail

BASE_URL=${BASE_URL:-http://localhost:8080}
# The handover's few seconds plus PostgreSQL's restart on a CI runner.
MAX_PAUSE_S=${MAX_PAUSE_S:-30}
# Different from the compose default, so the db entry changes; a size /dev/shm can show exactly.
NEW_SHM_MB=320
export COMPOSE_FILE=${COMPOSE_FILE:-docker-compose.prod.yml}

drain_log=$(mktemp)
update_log=$(mktemp)
watcher=""
cleanup() {
  [ -n "$watcher" ] && docker rm -f "$watcher" >/dev/null 2>&1
  rm -f "$drain_log" "$update_log"
}
trap cleanup EXIT

db_before=$(docker compose ps -q db)
redis_before=$(docker compose ps -q redis)
api=$(docker compose ps -q api)
network=$(docker inspect -f '{{range $name, $_ := .NetworkSettings.Networks}}{{$name}}{{end}}' "$api")
ci_dir=$(cygpath -m "$PWD/scripts/ci" 2>/dev/null || echo "$PWD/scripts/ci")   # Docker's path on a Windows machine
watcher=$(MSYS_NO_PATHCONV=1 docker run -d --network "$network" -v "$ci_dir:/ci:ro" --entrypoint python regence-backend:latest \
  /ci/drain_watch.py http://api:8000)
for _ in $(seq 1 60); do docker logs "$watcher" 2>&1 | grep -q ' off ok$' && break; sleep 0.5; done
docker logs "$watcher" 2>&1 | grep -q ' off ok$' || { echo "the API's drain state could not be read"; docker logs "$watcher" | tail -5; exit 1; }

events_since=$(date +%s)
DB_SHM_SIZE="${NEW_SHM_MB}m" SKIP_BUILD=1 bash scripts/deploy/update.sh | tee "$update_log"
sleep 2
docker logs "$watcher" > "$drain_log" 2>&1

db_after=$(docker compose ps -q db)
[ -n "$db_after" ] && [ "$db_after" != "$db_before" ] || { echo "the db container was not replaced"; exit 1; }
[ "$(docker compose ps -q redis)" = "$redis_before" ] || { echo "Redis was recreated, though its entry did not change"; exit 1; }
grep -qx "recreating db inside the drain" "$update_log" || { echo "the update did not take the store step"; exit 1; }
shm_mb=$(docker exec "$db_after" df -m /dev/shm | awk 'NR == 2 { print $2 }')
echo "the new db's /dev/shm: ${shm_mb} MB"
[ "$shm_mb" = "$NEW_SHM_MB" ] || { echo "the new db does not have its compose /dev/shm (${NEW_SHM_MB} MB)"; exit 1; }
# nginx answers 504 while the recreated db is still starting and the API's check waits for it (train 259): ask again
# until an API answers, every 2 s so nginx's /health limit (30 a minute) is not reached, then read its drain.
health=""
for _ in $(seq 1 30); do health=$(curl -fsS "$BASE_URL/health" 2>/dev/null) && break; sleep 2; done
echo "$health" | grep -q '"drain":"off"' || { echo "the update left the drain on (or no API answered): $health"; exit 1; }

# Each stretch of refused starts, "<from ms> <to ms>": from a first "draining" to the first "off" after it.
stretches=$(awk '
  $2 == "draining" { if (!on) { since = $1; on = 1 } next }
  $2 == "off" { if (on) { print since, $1; on = 0 } }
  END { if (on) print since, -1 }' "$drain_log")
echo "drain stretches (ms):"
echo "$stretches"
# The invariant: PostgreSQL is never down while new games may start.
down_open=$(awk '$3 == "unavailable" && $2 != "draining"' "$drain_log" | wc -l)
down_seen=$(awk '$3 == "unavailable"' "$drain_log" | wc -l)
echo "probes with the database unavailable: $down_seen, of them with the drain off: $down_open"
# The restart must be seen, or the invariant above proves nothing. A probe every 0.25 s can miss a restart of about a
# second on a fast runner (trains 256 and 259, task 39.231): then Docker's own events date it instead - the old db's
# "die" no earlier than the first probe that saw the drain, and the new db's "healthy" no later than the first probe
# that saw it end (update.sh ends the drain only once the API reads the store again).
if [ "$down_seen" -eq 0 ]; then
  # --until counts whole seconds: one more, or the events of the current second are cut off.
  db_events=$(docker events --since "$events_since" --until "$(( $(date +%s) + 1 ))" --filter type=container \
    --filter label=com.docker.compose.service=db --format '{{.TimeNano}} {{.Action}}')
  echo "db events: $(echo "$db_events" | awk '{ print substr($1, 1, 13), $2, $3 }' | tr '\n' ';')"
  died_ms=$(echo "$db_events" | awk '$2 == "die" { print substr($1, 1, 13); exit }')
  healthy_ms=$(echo "$db_events" | awk -v d="${died_ms:-0}" \
    '$2 == "health_status:" && $3 == "healthy" && substr($1, 1, 13) + 0 > d + 0 { print substr($1, 1, 13); exit }')
  [ -n "$died_ms" ] && [ -n "$healthy_ms" ] || { echo "the restart was neither probed nor dated by Docker: the check proves nothing"; exit 1; }
  echo "$stretches" | awk -v d="$died_ms" -v h="$healthy_ms" '$1 <= d && $2 != -1 && h <= $2 { found = 1 } END { exit !found }' \
    || { echo "the db was down (${died_ms}-${healthy_ms} ms) outside the drain stretch"; exit 1; }
  echo "the restart fell between probes; Docker dates it inside the drain: ${died_ms}-${healthy_ms} ms"
fi
[ "$down_open" -eq 0 ] || { echo "the database was down while new games could start"; awk '$3 == "unavailable"' "$drain_log" | head; exit 1; }
# Backed by the container's own start time: the one stretch covers the new db's start.
started_ms=$(( $(date -d "$(docker inspect -f '{{.State.StartedAt}}' "$db_after")" +%s%N) / 1000000 ))
echo "$stretches" | awk -v t="$started_ms" '$1 <= t && ($2 >= t || $2 == -1) { found = 1 } END { exit !found }' \
  || { echo "no drain stretch covers the new db's start at ${started_ms} ms"; exit 1; }
[ "$(echo "$stretches" | grep -c .)" -eq 1 ] || { echo "new games paused more than once: the store restart is not inside the handover's drain"; exit 1; }
worst=$(echo "$stretches" | awk '$2 == -1 { open = 1 } $2 - $1 > w { w = $2 - $1 } END { print open ? -1 : w + 0 }')
[ "$worst" -ge 0 ] || { echo "the drain was still on when the update ended"; exit 1; }
echo "new games refused for ${worst} ms (limit ${MAX_PAUSE_S} s)"
[ "$worst" -le $(( MAX_PAUSE_S * 1000 )) ] || { echo "the update refused new games too long: it must not stop play"; exit 1; }

# The recreated db archives WAL (task 39.213's command, run there): a segment with fresh WAL in it reaches the archive.
db_sql() {
  docker exec -i "$db_after" sh -c 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -v ON_ERROR_STOP=1 -tA'
}
before=$(echo "SELECT archived_count FROM pg_stat_archiver;" | db_sql)
failed_before=$(echo "SELECT failed_count FROM pg_stat_archiver;" | db_sql)
# A row written to a probe table of CI's throwaway database makes WAL, so the switch closes a segment the new server has
# to archive itself (with no WAL since the last switch, pg_switch_wal changes nothing).
printf '%s\n' "CREATE TABLE IF NOT EXISTS ci_wal_probe (x int);" "INSERT INTO ci_wal_probe VALUES (1);" \
  "SELECT pg_switch_wal();" | db_sql >/dev/null
archived=""
for _ in $(seq 1 30); do
  archived=$(echo "SELECT archived_count > $before FROM pg_stat_archiver;" | db_sql)
  [ "$archived" = t ] && break
  sleep 1
done
echo "SELECT archived_count, failed_count, last_archived_wal, last_failed_wal FROM pg_stat_archiver;" | db_sql
[ "$archived" = t ] || { echo "the recreated db did not archive a fresh WAL segment"; exit 1; }
[ "$(echo "SELECT failed_count FROM pg_stat_archiver;" | db_sql)" = "$failed_before" ] \
  || { echo "the recreated db failed to archive a segment"; exit 1; }
