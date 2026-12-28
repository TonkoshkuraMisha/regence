#!/usr/bin/env bash
# An update that changes a data store's compose entry recreates it under a short drain (task 39.222).
#
# The 0.19.92 deploy carried a new PostgreSQL archive_command (task 39.213): scripts/deploy/update.sh's plain `up -d`
# would have recreated `db` after the handover's drain had ended, so new games started into ~7 s without a database and
# failed instead of waiting through "the server is restarting"; it was done by hand. Now the script asks compose which
# stores changed before it builds anything and recreates them on their own, under a drain that ends once the API reads
# them again.
#
# This check runs the real update script against the stack CI has started, with a different DB_SHM_SIZE: the db entry
# changes as a release's would, Redis's does not. It reads the drain every 0.25 s straight from the API
# (scripts/ci/drain_watch.py) and fails when the db container was not replaced, when Redis was (only a changed store may
# restart), when the new db does not have the new /dev/shm (task 39.222's own setting), when no drain stretch covers the
# new db's start (new games could start without a database), when new games were refused longer than MAX_PAUSE_S at a
# stretch, when the drain is left on, or when the new db does not archive WAL (task 39.213's command, run there).
#
# Usage (from the repository root, after scripts/ci/redeploy_gap.sh on the running stack): bash scripts/ci/redeploy_store.sh
set -euo pipefail

BASE_URL=${BASE_URL:-http://localhost:8080}
MAX_PAUSE_S=${MAX_PAUSE_S:-20}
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
for _ in $(seq 1 60); do docker logs "$watcher" 2>&1 | grep -q ' off$' && break; sleep 0.5; done
docker logs "$watcher" 2>&1 | grep -q ' off$' || { echo "the API's drain state could not be read"; docker logs "$watcher" | tail -5; exit 1; }

DB_SHM_SIZE="${NEW_SHM_MB}m" SKIP_BUILD=1 bash scripts/deploy/update.sh | tee "$update_log"
sleep 2
docker logs "$watcher" > "$drain_log" 2>&1

db_after=$(docker compose ps -q db)
[ -n "$db_after" ] && [ "$db_after" != "$db_before" ] || { echo "the db container was not replaced"; exit 1; }
[ "$(docker compose ps -q redis)" = "$redis_before" ] || { echo "Redis was recreated, though its entry did not change"; exit 1; }
grep -qx "recreating db under a short drain" "$update_log" || { echo "the update did not take the store step"; exit 1; }
shm_mb=$(docker exec "$db_after" df -m /dev/shm | awk 'NR == 2 { print $2 }')
echo "the new db's /dev/shm: ${shm_mb} MB"
[ "$shm_mb" = "$NEW_SHM_MB" ] || { echo "the new db does not have its compose /dev/shm (${NEW_SHM_MB} MB)"; exit 1; }
curl -fsS "$BASE_URL/health" | grep -q '"drain":"off"' || { echo "the update left the drain on"; exit 1; }

# Each stretch of refused starts, "<from ms> <to ms>": from a first "draining" to the first "off" after it.
stretches=$(awk '
  $2 == "draining" { if (!on) { since = $1; on = 1 } next }
  $2 == "off" { if (on) { print since, $1; on = 0 } }
  END { if (on) print since, -1 }' "$drain_log")
echo "drain stretches (ms):"
echo "$stretches"
started=$(docker inspect -f '{{.State.StartedAt}}' "$db_after")
started_ms=$(( $(date -d "$started" +%s%N) / 1000000 ))
covered=$(echo "$stretches" | awk -v t="$started_ms" '$1 <= t && ($2 >= t || $2 == -1) { print "yes" }')
[ "$covered" = yes ] || { echo "no drain covered the new db's start at ${started_ms}: new games could start without it"; exit 1; }
worst=$(echo "$stretches" | awk '$2 == -1 { open = 1 } $2 - $1 > w { w = $2 - $1 } END { print open ? -1 : w + 0 }')
[ "$worst" -ge 0 ] || { echo "the drain was still on when the update ended"; exit 1; }
echo "new games refused for ${worst} ms at most (limit ${MAX_PAUSE_S} s)"
[ "$worst" -le $(( MAX_PAUSE_S * 1000 )) ] || { echo "the update refused new games too long: it must not stop play"; exit 1; }

# The recreated db archives WAL (task 39.213's command, run there): the segment a switch closes reaches the archive.
db_sql() {
  docker exec -i "$db_after" sh -c 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -v ON_ERROR_STOP=1 -tA'
}
segment=$(echo "SELECT pg_walfile_name(pg_switch_wal());" | db_sql)
archived=""
for _ in $(seq 1 30); do
  archived=$(echo "SELECT coalesce(last_archived_wal >= '$segment', false) FROM pg_stat_archiver;" | db_sql)
  [ "$archived" = t ] && break
  sleep 1
done
echo "SELECT archived_count, failed_count, last_archived_wal, last_failed_wal FROM pg_stat_archiver;" | db_sql
[ "$archived" = t ] || { echo "the recreated db did not archive WAL segment $segment"; exit 1; }
