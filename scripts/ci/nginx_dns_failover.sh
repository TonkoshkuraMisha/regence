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
# Old API gone, new one not in DNS yet: about what the deploy of 0.19.25 took. Longer than `resolver ... valid=10s`, so
# nginx looks the name up and meets the SERVFAIL during it.
GAP_S=13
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
# The DNS answer, switched in one rename: fake_dns.py never reads a half-written file.
set_dns() { echo "$1" > "$work/mode.tmp"; mv -f "$work/mode.tmp" "$work/ctl/mode"; }
set_dns 172.31.250.10
chmod -R a+rX "$work"     # mktemp makes it 0700; the backend image's servers run as an unprivileged user
grep -q '^resolver 127.0.0.11 ' "$root/frontend/nginx.conf" ||
  { echo "frontend/nginx.conf has no 'resolver 127.0.0.11' line to point at the fake DNS"; exit 1; }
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
# A short cut-off: a probe nginx still sends to the stopped API's address waits for the network to give up.
answer() { curl -s -m 0.5 "http://127.0.0.1:$PORT$PROBE" || true; }
web_log() { compose logs web 2>&1 | tail -20; }

compose up -d --quiet-pull 2>&1 | tail -5
for _ in $(seq 1 60); do [ "$(answer)" = old ] && break; sleep 0.5; done
[ "$(answer)" = old ] || { echo "nginx never reached the old API"; web_log; exit 1; }

compose stop -t 1 api_old >/dev/null 2>&1
set_dns servfail
sleep "$GAP_S"
set_dns 172.31.250.11
start=$(date +%s%N)
switched=""
while [ $(( ($(date +%s%N) - start) / 1000000000 )) -lt 40 ]; do
  if [ "$(answer)" = new ]; then switched=$(( ($(date +%s%N) - start) / 1000000 )); break; fi
  sleep 0.25
done

# The log is read whole first: `grep -q` quitting early would kill `compose logs` with SIGPIPE under pipefail.
log=$(compose logs web 2>&1)
if ! grep -q "could not be resolved (2: Server failure)" <<<"$log"; then
  echo "nginx never met the SERVFAIL - the check proved nothing"; web_log; exit 1
fi
if [ -z "$switched" ]; then echo "nginx did not reach the new API in 40 s"; web_log; exit 1; fi
echo "nginx reached the new API ${switched} ms after its address was in DNS (limit ${FAILOVER_MAX_S} s)"
[ "$switched" -le $(( FAILOVER_MAX_S * 1000 )) ]
