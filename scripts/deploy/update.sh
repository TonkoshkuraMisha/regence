#!/usr/bin/env bash
# The update of a running server (DEPLOY.md, "Update"): play goes on, no game is lost and the site keeps answering
# (tasks 35.10, 39.113; owner decision of 22.12.2026 - an update must not stop a tournament).
#
# 1. The new images are built while the old ones serve.
# 2. The migrations run from the new image while the old API serves and games go on (the migrate service; alembic
#    upgrade is idempotent). So a migration must not hold a lock on a table players write for long (DEPLOY.md).
# 3. A rolling API: a second API container from the new image starts beside the old one; nginx resolves `api` to both
#    (frontend/nginx.conf, `server api:8000 resolve`). Only when the new one is healthy, and nginx has looked `api` up
#    again since (NGINX_RESOLVE_WAIT_S), is the old one stopped. With a
#    plain `up -d` the old API stopped first and the new one took ~10 s to listen - the 0.19.26 deploy answered 502 and
#    then, while `web` waited for the API to be healthy (depends_on), nothing at all for 15 s.
# 4b. A data store whose compose entry changed (db, redis: a setting, a limit, the image) is recreated on its own, under a
#    short drain like the handover's, before the other services (task 39.222). The plain `up -d` of step 5 recreated it with
#    no drain: PostgreSQL was down ~7 s while new games started and failed instead of waiting through "the server is
#    restarting" - the 0.19.92 deploy (39.213's archive_command) had to do it by hand. Which stores changed is asked of
#    compose before anything is built (`up --dry-run` says Recreate), so a compose that cannot tell fails the update
#    before it starts. Running games go on: moves are in Redis (a Redis restart keeps them - AOF, fsync always - and a
#    client resends an unanswered move); the drain ends once the new API reads PostgreSQL and Redis again (/health/ready).
# 5. The other services from the new images, without their dependencies; then `web` alone, so it is down only for its own
#    restart (worker_shutdown_timeout in frontend/nginx-main.conf). A plain `up -d` here recreated the one-shot migrate
#    too, and `web` started only after the chain migrate -> api healthy had been waited for again (measured: 5-6 s
#    without an answer). migrate is left as step 2 ran it.
# 6. The observability agent, when it runs, re-reads its config (SIGHUP, task 39.133): a pull changes the mounted
#    ops/alloy/config.alloy, which `up -d` does not notice.
# The handover inside step 4: only while the old API stops does no new game start (a drain of a few seconds,
# scripts/deploy/drain.py), so no start is cut off midway on the API that stops - a game row committed with no live state
# behind it. Running games go on: their state is in Redis, and their players' sockets reconnect to the new API (the
# client resends an unanswered move first). The drain ends as soon as the old API is gone; an arena player's search
# waits through it instead of failing (src/services/arena.py), and a round due meanwhile opens on the next minute's pass.
# A new API that does not become healthy within HEALTH_WAIT_S is removed and the script fails: the old API keeps serving.
# Whatever step fails, the drain is ended on the way out, so new games start again on the API still serving.
#
# Until 22.12.2026 the drain began before the migrations and waited up to DRAIN_MAX_S (15 minutes) for every running
# game to end: no game could start meanwhile, and as the site's arenas run around the clock, every update stopped a
# tournament - the 0.19.30 update blocked starts for 10 minutes before it was stopped by hand. CI's production stack job
# fails when an update keeps the drain on longer than scripts/ci/redeploy_gap.sh's MAX_PAUSE_S.
#
# For at most HEALTH_WAIT_S + NGINX_RESOLVE_WAIT_S + STOP_GRACE_S two API versions serve side by side: a release must read
# the Redis keys and pub/sub messages of the previous one (DEPLOY.md). Their steady pools (DB_POOL_SIZE per process) fit
# max_connections beside everything else; the burst overflow of both at once would not (tests/test_db_budget.py), and the
# pools open connections on demand - 10 of 120 were in use on 22.12.2026. A new API that cannot connect is not healthy
# and is removed as above.
#
# Usage on the server: cd /opt/regence && git pull && bash scripts/deploy/update.sh
# .env names the compose files (COMPOSE_FILE); CI sets it in the environment instead. SKIP_BUILD=1 skips step 1.
set -euo pipefail

HEALTH_WAIT_S=${HEALTH_WAIT_S:-180}
STOP_GRACE_S=30      # the old API's uvicorn finishes its requests; its players' sockets move to the new API
# The handover drain's own lifetime, s: the script ends it as soon as the old API is gone (a few seconds); this bounds it
# should the script and its trap both die - the Redis key expires by itself.
HANDOVER_DRAIN_S=60
# nginx looks `api` up again only when its answer expires: the resolver's valid=10s, plus resolver_timeout 2s for each
# lookup that fails - Docker's DNS answers SERVFAIL while a container is replaced (frontend/nginx.conf). A new API
# healthy sooner than that may be unknown to nginx; stopping the old one then left nginx with no address but a dead one
# - 4.5 s of 502 in CI (release 0.19.27, task 39.114). A fixed wait, not a check: nginx does not say what it resolved.
# tests/test_deploy_commands.py keeps it above valid plus two failed lookups.
NGINX_RESOLVE_WAIT_S=15
# Whether the API reads PostgreSQL and Redis (its own readiness probe, scripts/api_healthcheck.py): step 4b's drain ends
# on it, so new games start again only when a recreated store answers.
READY_CHECK='import sys; from scripts.api_healthcheck import READY_URL, answers; sys.exit(0 if answers(READY_URL) else 1)'

compose() { docker compose "$@"; }
finished=""
draining=""
end_drain_on_failure() {
  if [ -n "$draining" ] && [ -z "$finished" ]; then
    echo "the update stopped midway: the drain is ended, the API still running serves new games"
    docker exec "$new" python scripts/deploy/drain.py stop \
      || echo "WARNING: the drain could not be ended; it ends by itself within ${HANDOVER_DRAIN_S} s - or now:" \
        "docker compose exec api python scripts/deploy/drain.py stop"
  fi
}
trap end_drain_on_failure EXIT
health() { docker inspect -f '{{if .State.Health}}{{.State.Health.Status}}{{else}}none{{end}}' "$1" 2>/dev/null || echo gone; }

# The data stores step 4b recreates: those whose running container differs from their compose entry.
stores=""
for store in db redis; do
  plan=$(compose up -d --no-deps --dry-run "$store" 2>&1) || { echo "compose could not plan $store's update:"; echo "$plan"; exit 1; }
  if printf '%s\n' "$plan" | grep -qE "[[:space:]]Recreate[[:space:]]*$"; then stores="$stores $store"; fi
done
[ -z "$stores" ] || echo "their compose entry changed, recreated under a short drain after the API:$stores"

if [ -z "${SKIP_BUILD:-}" ]; then
  compose build -q
fi
compose run --rm migrate

old=$(compose ps -q api)
[ "$(echo "$old" | wc -w)" -eq 1 ] || { echo "expected one running API container, found: $old"; exit 1; }
compose up -d --no-deps --no-recreate --scale api=2 api
new=$(compose ps -aq api | grep -vx "$old" || true)
[ -n "$new" ] || { echo "no second API container was started"; exit 1; }

echo "waiting for the new API ($new) to be healthy"
deadline=$(( $(date +%s) + HEALTH_WAIT_S ))
until [ "$(health "$new")" = healthy ]; do
  if [ "$(date +%s)" -ge "$deadline" ] || [ "$(health "$new")" = gone ]; then
    echo "the new API did not become healthy in ${HEALTH_WAIT_S} s: it is removed, the old one keeps serving"
    docker logs --tail 40 "$new" || true
    docker rm -f "$new" >/dev/null || true
    exit 1
  fi
  sleep 2
done

echo "the new API is healthy; waiting ${NGINX_RESOLVE_WAIT_S} s for nginx to look it up"
sleep "$NGINX_RESOLVE_WAIT_S"
# The handover: no game may start on the API that stops, so starts pause only for its stop. The drain is set and ended
# through the new API, the one container known to be running: with two replicas `compose exec api` may pick the old one,
# which a failed stop or removal leaves stopped.
draining=1
docker exec "$new" python scripts/deploy/drain.py start --seconds "$HANDOVER_DRAIN_S"
docker stop -t "$STOP_GRACE_S" "$old" >/dev/null
docker rm "$old" >/dev/null
docker exec "$new" python scripts/deploy/drain.py stop
draining=""
echo "the old API is gone; new games start again"
if [ -n "$stores" ]; then
  echo "recreating$stores under a short drain"
  draining=1
  docker exec "$new" python scripts/deploy/drain.py start --seconds "$HANDOVER_DRAIN_S"
  # shellcheck disable=SC2086  # one argument per store
  compose up -d --no-deps $stores
  deadline=$(( $(date +%s) + HANDOVER_DRAIN_S ))
  until docker exec "$new" python -c "$READY_CHECK"; do
    [ "$(date +%s)" -lt "$deadline" ] || { echo "the API does not reach$stores ${HANDOVER_DRAIN_S} s after their restart"; exit 1; }
    sleep 0.5
  done
  docker exec "$new" python scripts/deploy/drain.py stop
  draining=""
  echo "$stores answer again; new games start again"
fi
# shellcheck disable=SC2046  # one argument per service name
compose up -d --no-deps $(compose config --services | grep -vxE 'api|web|migrate|data-refresh')
# The monthly refresh of the Lichess dumps (task 54.8) is recreated only when idle: a rebuild runs for hours, and a
# killed one starts its 22.6 GB download again. data/lichess/refresh.busy exists while it refreshes a source.
if compose config --services | grep -qx data-refresh; then
  if [ -f data/lichess/refresh.busy ] && [ -n "$(compose ps -q --status running data-refresh 2>/dev/null)" ]; then
    echo "data-refresh is refreshing $(cat data/lichess/refresh.busy): it stays on its image until the next update"
  else
    compose up -d --no-deps data-refresh
  fi
fi
echo "recreating web"
compose up -d --no-deps web
# The observability agent reads ops/alloy/config.alloy only when it starts or on SIGHUP (task 39.133). Its folder is
# mounted, so the pull changed the file under it, but `up -d` recreates a container only when its compose entry changed:
# the 0.19.31 update left the agent on its old config, without the job "nginx" of TD-38. A reload keeps it running - no
# gap in the metrics - and the site does not depend on the agent, so a failed reload only warns.
if [ -n "$(compose ps -q --status running alloy 2>/dev/null)" ]; then
  compose kill -s SIGHUP alloy >/dev/null || echo "WARNING: the agent did not reload its config: docker compose restart alloy"
else
  echo "no running observability agent: no config to reload"
fi
finished=1
compose ps --format '{{.Service}} {{.Status}}'
