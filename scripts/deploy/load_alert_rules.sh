#!/usr/bin/env bash
# Loads the alert rules of ops/prometheus/alerts.yml into Grafana Cloud's Prometheus (owner decision 09.12.2026,
# DEPLOY.md section 6 "Grafana Cloud"), where the agent (ops/alloy/config.alloy) sends the metrics. Run on the server
# from the project folder after the first setup and after every change of alerts.yml:
#
#   bash scripts/deploy/load_alert_rules.sh
#
# It reads GRAFANA_CLOUD_PROM_URL and GRAFANA_CLOUD_PROM_USER from .env, and the token from GRAFANA_CLOUD_RULES_TOKEN_FILE
# (a Grafana Cloud access policy token with the scopes rules:read and rules:write - not the agent's write-only token).
# The rules go into the namespace "regence" and replace what is there (mimirtool rules sync), so a rule deleted from
# the file is deleted in the cloud too. The token is passed to the tool as an environment variable, never on the
# command line. Where the alerts are sent (e-mail, Telegram) is set once in Grafana Cloud: Alerting -> Contact points.
set -euo pipefail

MIMIRTOOL_IMAGE="grafana/mimirtool:2.17.0@sha256:2b77e04dd666461d47613f7a7f6ab35720744dc673c55cdbaee931b1155f3ff9"
NAMESPACE="regence"
RULES="ops/prometheus/alerts.yml"

env_value() {  # one KEY=value of .env, without sourcing the whole file (its values are not shell syntax)
  # A missing key is an empty value (the check below explains it), not a silent exit of `set -e`; a CRLF file and
  # quotes around the value are tolerated.
  { grep -E "^$1=" .env || true; } | tail -1 | cut -d= -f2- | tr -d '\r' | sed -e 's/^"\(.*\)"$/\1/' -e "s/^'\(.*\)'\$/\1/"
}

[ -f .env ] && [ -f "$RULES" ] || { echo "run from the project folder (.env and $RULES are needed)" >&2; exit 1; }
prom_url="$(env_value GRAFANA_CLOUD_PROM_URL)"
prom_user="$(env_value GRAFANA_CLOUD_PROM_USER)"
token_file="$(env_value GRAFANA_CLOUD_RULES_TOKEN_FILE)"
[ -n "$prom_url" ] && [ -n "$prom_user" ] || { echo "GRAFANA_CLOUD_PROM_URL and GRAFANA_CLOUD_PROM_USER are not set in .env" >&2; exit 1; }
[ -n "$token_file" ] && [ -s "$token_file" ] || { echo "GRAFANA_CLOUD_RULES_TOKEN_FILE must name a non-empty token file" >&2; exit 1; }

# The ruler lives at the Prometheus instance's base address; .env holds the push address of the agent.
address="${prom_url%/api/prom/push}"
work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT
{ echo "namespace: $NAMESPACE"; grep -v '^#' "$RULES"; } > "$work/rules.yml"
chmod 755 "$work" && chmod 644 "$work/rules.yml"   # readable by the tool whatever user its image runs as

docker run --rm -v "$work:/r:ro" "$MIMIRTOOL_IMAGE" rules lint --dry-run /r/rules.yml
MIMIR_API_KEY="$(cat "$token_file")" docker run --rm -e MIMIR_API_KEY -v "$work:/r:ro" "$MIMIRTOOL_IMAGE" \
  rules sync --address="$address" --id="$prom_user" /r/rules.yml
echo "alert rules loaded into namespace $NAMESPACE"
