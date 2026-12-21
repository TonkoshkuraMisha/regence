#!/usr/bin/env bash
# The update of a running server (DEPLOY.md, "Update"): no game is lost and the site keeps answering (tasks 35.10, 39.113).
#
# 1. The new images are built while the old ones serve.
# 2. A drain: no new live game, the running ones finish (scripts/deploy/drain.py).
# 3. The migrations run from the new image (the migrate service; alembic upgrade is idempotent).
# 4. A rolling API: a second API container from the new image starts beside the old one; nginx resolves `api` to both
#    (frontend/nginx.conf, `server api:8000 resolve`). Only when the new one is healthy is the old one stopped. With a
#    plain `up -d` the old API stopped first and the new one took ~10 s to listen - the 0.19.26 deploy answered 502 and
#    then, while `web` waited for the API to be healthy (depends_on), nothing at all for 15 s.
# 5. The other services from the new images, without their dependencies; then `web` alone, so it is down only for its own
#    restart (~1 s). A plain `up -d` here recreated the one-shot migrate too, and `web` started only after the chain
#    migrate -> api healthy had been waited for again (measured: 5-6 s without an answer). A last `up -d` converges what
#    is left (it runs the idempotent migrate once more and changes nothing that serves).
# 6. The drain ends.
# A new API that does not become healthy within HEALTH_WAIT_S is removed and the script fails: the old API keeps serving.
#
# Usage on the server: cd /opt/regence && git pull && bash scripts/deploy/update.sh
# .env names the compose files (COMPOSE_FILE); CI sets it in the environment instead. SKIP_BUILD=1 skips step 1.
set -euo pipefail

HEALTH_WAIT_S=${HEALTH_WAIT_S:-180}
STOP_GRACE_S=30      # the old API's uvicorn finishes its requests (the drain has already ended the games)

compose() { docker compose "$@"; }
health() { docker inspect -f '{{if .State.Health}}{{.State.Health.Status}}{{else}}none{{end}}' "$1" 2>/dev/null || echo gone; }

if [ -z "${SKIP_BUILD:-}" ]; then
  compose build -q
fi
compose exec -T api python scripts/deploy/drain.py start
compose exec -T api python scripts/deploy/drain.py wait
compose run --rm migrate

old=$(compose ps -q api)
[ "$(echo "$old" | wc -w)" -eq 1 ] || { echo "expected one running API container, found: $old"; exit 1; }
compose up -d --no-deps --no-recreate --scale api=2 api
new=$(compose ps -q api | grep -vx "$old" || true)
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

docker stop -t "$STOP_GRACE_S" "$old" >/dev/null
docker rm "$old" >/dev/null
# shellcheck disable=SC2046  # one argument per service name
compose up -d --no-deps $(compose config --services | grep -vxE 'api|web|migrate')
compose up -d --no-deps web
compose up -d
compose exec -T api python scripts/deploy/drain.py stop
compose ps --format '{{.Service}} {{.Status}}'
