#!/usr/bin/env bash
# Loads the alert rules of ops/prometheus/alerts.yml into Grafana Cloud as Grafana-managed rules (owner decision
# 09.12.2026, DEPLOY.md section 6 "Grafana Cloud"). Run on the server from the project folder after the first setup and
# after every change of alerts.yml:
#
#   bash scripts/deploy/load_alert_rules.sh
#
# Why Grafana-managed and not the stack's Prometheus ruler (found 15.12.2026): rules in the ruler notify through the
# ruler's own Alertmanager, which on this stack has no receiver, so a firing rule reached nobody. Grafana-managed rules
# go through Grafana's Alertmanager, where the contact point (e-mail) and the default notification policy are set. The
# rules are written through Grafana's Prometheus-compatible import (/api/convert/), still from the Prometheus file, and
# query the stack's Prometheus data source; they land in the folder "regence" and replace what is there (mimirtool rules
# sync), so a rule deleted from the file is deleted in Grafana too.
#
# It reads GRAFANA_URL (the stack's address) and, optionally, GRAFANA_ALERTING_DATASOURCE_UID from .env, and the token
# from GRAFANA_ALERTING_TOKEN_FILE: a Grafana service account token (Administration -> Service accounts) whose account
# may read and write alert rules, set their provisioning status, read data sources and create, read and write folders.
# The token is passed to the tool as an environment variable, never on the command line.
set -euo pipefail

MIMIRTOOL_IMAGE="grafana/mimirtool:2.17.0@sha256:2b77e04dd666461d47613f7a7f6ab35720744dc673c55cdbaee931b1155f3ff9"
NAMESPACE="regence"
RULES="ops/prometheus/alerts.yml"
# The Prometheus data source every Grafana Cloud stack has under this UID; .env may name another one.
DEFAULT_DATASOURCE_UID="grafanacloud-prom"
# Grafana's import endpoint always serves tenant 1, and parallel group writes make it fail (Grafana's documentation).
GRAFANA_IMPORT_TENANT="1"
GRAFANA_IMPORT_CONCURRENCY="1"

env_value() {  # one KEY=value of .env, without sourcing the whole file (its values are not shell syntax)
  # A missing key is an empty value (the check below explains it), not a silent exit of `set -e`; a CRLF file and
  # quotes around the value are tolerated.
  { grep -E "^$1=" .env || true; } | tail -1 | cut -d= -f2- | tr -d '\r' | sed -e 's/^"\(.*\)"$/\1/' -e "s/^'\(.*\)'\$/\1/"
}

[ -f .env ] && [ -f "$RULES" ] || { echo "run from the project folder (.env and $RULES are needed)" >&2; exit 1; }
grafana_url="$(env_value GRAFANA_URL)"
token_file="$(env_value GRAFANA_ALERTING_TOKEN_FILE)"
datasource_uid="$(env_value GRAFANA_ALERTING_DATASOURCE_UID)"
datasource_uid="${datasource_uid:-$DEFAULT_DATASOURCE_UID}"
[ -n "$grafana_url" ] || { echo "GRAFANA_URL is not set in .env (the stack's address, https://<stack>.grafana.net)" >&2; exit 1; }
[ -n "$token_file" ] && [ -s "$token_file" ] || { echo "GRAFANA_ALERTING_TOKEN_FILE must name a non-empty token file" >&2; exit 1; }

work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT
{ echo "namespace: $NAMESPACE"; grep -v '^#' "$RULES"; } > "$work/rules.yml"
chmod 755 "$work" && chmod 644 "$work/rules.yml"   # readable by the tool whatever user its image runs as

docker run --rm -v "$work:/r:ro" "$MIMIRTOOL_IMAGE" rules lint --dry-run /r/rules.yml
MIMIR_AUTH_TOKEN="$(cat "$token_file")" docker run --rm -e MIMIR_AUTH_TOKEN -v "$work:/r:ro" "$MIMIRTOOL_IMAGE" \
  rules sync --address="${grafana_url%/}/api/convert/" --id="$GRAFANA_IMPORT_TENANT" \
  --extra-headers="X-Grafana-Alerting-Datasource-UID=$datasource_uid" \
  --concurrency="$GRAFANA_IMPORT_CONCURRENCY" /r/rules.yml
echo "alert rules loaded into the Grafana folder $NAMESPACE"
