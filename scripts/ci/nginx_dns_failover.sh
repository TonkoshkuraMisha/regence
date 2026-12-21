#!/usr/bin/env bash
# The API container replaced on a deploy is reached through nginx within FAILOVER_MAX_S (task 39.109).
#
# On the production server Docker's DNS answers SERVFAIL for a container name between the old container's removal and
# the new one's start. nginx keeps the old address after a SERVFAIL and asks again only after `resolver_timeout`; with
# the default 30 s the deploy of 0.19.25 answered 502 for 27 s after the new API was up. This check runs the shipped web
# image with the shipped frontend/nginx.conf - only the resolver's address is pointed at scripts/ci/fake_dns.py - and
# plays the deploy: the old API stops, the name answers SERVFAIL for GAP_S, then it points at the new API. It fails when
# nginx takes longer than FAILOVER_MAX_S to answer from the new API, or when nginx never met the SERVFAIL (the check
# would prove nothing).
#
# Usage (from the repository root, after the images are built): bash scripts/ci/nginx_dns_failover.sh
# WEB_IMAGE and PY_IMAGE choose the images (the production stack's own by default; any image with python3 does for
# PY_IMAGE).
set -euo pipefail

WEB_IMAGE=${WEB_IMAGE:-regence-web:latest}
PY_IMAGE=${PY_IMAGE:-regence-backend:latest}
FAILOVER_MAX_S=${FAILOVER_MAX_S:-5}
GAP_S=13                 # old API gone, new one not in DNS yet: about what the deploy of 0.19.25 took
CACHE_EXPIRE_S=11        # past `resolver ... valid=10s`, so nginx looks the name up during the gap
PORT=18089
PROBE=/api/v1/dns-failover-probe

# Paths as Docker sees them: on a Windows developer machine (Git Bash) /c/... must be passed as C:/...
host_path() { cygpath -m "$1" 2>/dev/null || echo "$1"; }
root=$(pwd)
work=$(mktemp -d)
mount_root=$(host_path "$root")
mount_work=$(host_path "$work")
project="dnsfailover$$"
cleanup() { docker compose -p "$project" -f "$work/compose.yml" down -t 1 >/dev/null 2>&1 || true; rm -rf "$work"; }
trap cleanup EXIT

mkdir -p "$work/ctl" "$work/old/api/v1" "$work/new/api/v1"
echo old > "$work/old$PROBE"
echo new > "$work/new$PROBE"
echo 172.31.250.10 > "$work/ctl/mode"
grep -q '^resolver 127.0.0.11 ' "$root/frontend/nginx.conf"
sed 's/^resolver 127.0.0.11 /resolver 172.31.250.53 /' "$root/frontend/nginx.conf" > "$work/default.conf"

cat > "$work/compose.yml" <<YAML
networks:
  net:
    ipam:
      config: [{subnet: 172.31.250.0/24}]
services:
  dns:
    image: $PY_IMAGE
    user: root
    entrypoint: ["python3", "/ci/fake_dns.py", "/ctl/mode"]
    volumes: ["$mount_root/scripts/ci:/ci:ro", "$mount_work/ctl:/ctl:ro"]
    networks: {net: {ipv4_address: 172.31.250.53}}
  api_old:
    image: $PY_IMAGE
    entrypoint: ["python3", "-m", "http.server", "8000", "--directory", "/srv"]
    volumes: ["$mount_work/old:/srv:ro"]
    networks: {net: {ipv4_address: 172.31.250.10}}
  api_new:
    image: $PY_IMAGE
    entrypoint: ["python3", "-m", "http.server", "8000", "--directory", "/srv"]
    volumes: ["$mount_work/new:/srv:ro"]
    networks: {net: {ipv4_address: 172.31.250.11}}
  web:
    image: $WEB_IMAGE
    volumes: ["$mount_work/default.conf:/etc/nginx/conf.d/default.conf:ro"]
    ports: ["127.0.0.1:$PORT:80"]
    networks: {net: {ipv4_address: 172.31.250.20}}
YAML

compose() { docker compose -p "$project" -f "$work/compose.yml" "$@"; }
answer() { curl -s -m 2 "http://127.0.0.1:$PORT$PROBE" || true; }

compose up -d >/dev/null 2>&1
for _ in $(seq 1 60); do [ "$(answer)" = old ] && break; sleep 0.5; done
[ "$(answer)" = old ] || { echo "nginx never reached the old API"; compose logs web | tail -20; exit 1; }

sleep "$CACHE_EXPIRE_S"
compose stop -t 1 api_old >/dev/null 2>&1
echo servfail > "$work/ctl/mode"
sleep "$GAP_S"
echo 172.31.250.11 > "$work/ctl/mode"
start=$(date +%s%N)
switched=""
while [ $(( ($(date +%s%N) - start) / 1000000000 )) -lt 40 ]; do
  if [ "$(answer)" = new ]; then switched=$(( ($(date +%s%N) - start) / 1000000 )); break; fi
  sleep 0.25
done

if ! compose logs web 2>&1 | grep -q "could not be resolved (2: Server failure)"; then
  echo "nginx never met the SERVFAIL - the check proved nothing"; compose logs web | tail -20; exit 1
fi
if [ -z "$switched" ]; then echo "nginx did not reach the new API in 40 s"; exit 1; fi
echo "nginx reached the new API ${switched} ms after its address was in DNS (limit ${FAILOVER_MAX_S} s)"
[ "$switched" -le $(( FAILOVER_MAX_S * 1000 )) ]
