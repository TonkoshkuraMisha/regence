#!/usr/bin/env bash
# First setup of a fresh Ubuntu 24.04 LTS server for regence (DEPLOY.md, section 0): system updates, daily unattended
# security updates, UTC time, the kernel's memory overcommit for Redis, Docker Engine with the compose plugin from
# Docker's own signed repository
# (docs.docker.com/engine/install/ubuntu), and the code cloned to REGENCE_DIR (default /opt/regence) from the release
# branch (REGENCE_BRANCH, default master - the branch production runs). Run once as root on the server:
#
#   bash scripts/deploy/bootstrap_ubuntu.sh          (after copying the file over)
#
# It is safe to rerun: every step checks what is already there. It changes nothing about SSH or the firewall - those
# are set in section 0 before (SSH on 2222, keys only; the Hetzner Cloud Firewall). It never writes .env: secrets are
# made on the server by hand (section 1).
set -euo pipefail

REGENCE_DIR="${REGENCE_DIR:-/opt/regence}"
# The kernel settings of the host, in a file of their own that sysctl reads at every boot.
SYSCTL_FILE=/etc/sysctl.d/90-regence.conf
REGENCE_BRANCH="${REGENCE_BRANCH:-master}"
REPO_URL="https://github.com/TonkoshkuraMisha/regence.git"
DOCKER_KEY=/etc/apt/keyrings/docker.asc

[ "$(id -u)" -eq 0 ] || { echo "run as root" >&2; exit 1; }
# shellcheck source=/dev/null
. /etc/os-release
[ "${ID:-}" = ubuntu ] || { echo "this script is for Ubuntu (found ${ID:-unknown})" >&2; exit 1; }
[ "${VERSION_ID:-}" = "24.04" ] || echo "warning: written for Ubuntu 24.04, found ${VERSION_ID:-unknown}" >&2

export DEBIAN_FRONTEND=noninteractive
echo "== system updates"
apt-get update -q
apt-get upgrade -yq
apt-get install -yq ca-certificates curl git unattended-upgrades

echo "== daily unattended security updates"
cat > /etc/apt/apt.conf.d/20auto-upgrades <<'CONF'
APT::Periodic::Update-Package-Lists "1";
APT::Periodic::Unattended-Upgrade "1";
CONF
systemctl enable --now unattended-upgrades

echo "== time zone UTC (logs, backups and the game clocks are in UTC)"
timedatectl set-timezone UTC

echo "== memory overcommit for Redis ($SYSCTL_FILE)"
# Redis writes its snapshots and rewrites its append-only file from a forked copy of itself. With the kernel's default
# (vm.overcommit_memory = 0) such a fork may be refused under memory pressure - the server has no swap - and with
# stop-writes-on-bgsave-error (Redis's default) a refused snapshot stops every write: no move, clock or chat line is
# stored until a snapshot succeeds. Redis asks for 1 in its start-up log. Applied now and at every boot.
echo "vm.overcommit_memory = 1" > "$SYSCTL_FILE"
sysctl --quiet --load="$SYSCTL_FILE"

echo "== Docker Engine and the compose plugin"
if ! command -v docker >/dev/null 2>&1; then
    install -m 0755 -d /etc/apt/keyrings
    curl -fsSL https://download.docker.com/linux/ubuntu/gpg -o "$DOCKER_KEY"
    chmod a+r "$DOCKER_KEY"
    echo "deb [arch=$(dpkg --print-architecture) signed-by=$DOCKER_KEY] https://download.docker.com/linux/ubuntu ${UBUNTU_CODENAME:-$VERSION_CODENAME} stable" \
        > /etc/apt/sources.list.d/docker.list
    apt-get update -q
    apt-get install -yq docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin
fi
systemctl enable --now docker
docker compose version

echo "== the code in $REGENCE_DIR ($REGENCE_BRANCH)"
if [ -d "$REGENCE_DIR/.git" ]; then
    git -C "$REGENCE_DIR" fetch --quiet origin
    echo "already cloned; current commit: $(git -C "$REGENCE_DIR" rev-parse --short HEAD) (update with section 3)"
else
    git clone --quiet --branch "$REGENCE_BRANCH" "$REPO_URL" "$REGENCE_DIR"
fi

echo "== Cloudflare addresses for nginx (deploy/cloudflare_real_ip.inc)"
# The TLS override mounts this file; if it is missing Docker mounts a directory in its place and nginx cannot start
# (cold audit 06.12, task 39.35). Rerun monthly (DEPLOY.md, section 4).
(cd "$REGENCE_DIR" && bash scripts/deploy/cloudflare_ips.sh nginx)

cat <<NEXT

Done. Next (DEPLOY.md):
  1. cd $REGENCE_DIR && python3 scripts/deploy/make_env.py - the secrets are drawn for you; then fill in what it lists
     (the SMTP login and key, section 8a) and AC_THRESHOLDS (section 1).
  2. The Cloudflare origin certificate into $REGENCE_DIR/deploy/certs/ (section 4, step 2).
  3. docker compose up -d --build - .env sets COMPOSE_FILE, so HTTPS is always included (sections 2 and 4).
  4. Hetzner Cloud Firewall: TCP 80 and 443 from the Cloudflare ranges only (section 4, step 5).
NEXT
