"""
nginx's connection counters reach the metrics and never the outside (TD-38: the part left on 20.12.2026, "scrape
stub_status, a metric and an alert near the ceiling").

The web image serves nginx's stub_status page on port 8081 (frontend/nginx-status.conf), which no compose file
publishes, and its allow list repeats that inside nginx. The nginx-exporter service (profile "observability", pinned by
digest, no capability, a read-only filesystem, nothing of the host) turns the page into Prometheus series; the agent
scrapes them as job "nginx" and keeps only the counters and `up` (ops/alloy/config.alloy). The alert
RegenceNginxConnectionsHigh fires at half the ceiling of frontend/nginx-main.conf, so it moves with the ceiling.

This guard reads the shipped files. What they do when running is proved elsewhere: CI's production stack job starts the
exporter beside the stack and reads `nginx_up 1` inside the network while the published port shows no status page, and
promtool replays the alerts over time (ops/prometheus/alerts_test.yml).
"""

import re
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
FRONTEND = ROOT / "frontend"
STATUS_PORT = 8081
STATUS_PATH = "/stub_status"
EXPORTER_PORT = 9113  # the exporter's default --web.listen-address, which the service does not change
# DEPLOY.md section 0: the production server (Hetzner CPX32) has 4 vCPU, and nginx runs one worker per CPU.
SERVER_CPUS = 4
# The ranges Docker gives its networks, and loopback: the only addresses the status page answers.
PRIVATE_SOURCES = {"127.0.0.1", "10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16"}
COMPOSE_FILES = ("docker-compose.prod.yml", "docker-compose.tls.yml", "docker-compose.yml")


def _services(name: str) -> dict:
    return yaml.safe_load((ROOT / name).read_text(encoding="utf-8")).get("services") or {}


def _exporter() -> dict:
    return _services("docker-compose.prod.yml")["nginx-exporter"]


def _status_conf() -> str:
    return (FRONTEND / "nginx-status.conf").read_text(encoding="utf-8")


def _alerts() -> dict:
    groups = yaml.safe_load((ROOT / "ops/prometheus/alerts.yml").read_text(encoding="utf-8"))["groups"]
    return {rule["alert"]: rule for group in groups for rule in group["rules"] if "alert" in rule}


def _alloy() -> str:
    return (ROOT / "ops/alloy/config.alloy").read_text(encoding="utf-8")


def test_the_image_installs_the_status_page_where_the_main_config_loads_it():
    dockerfile = (FRONTEND / "Dockerfile").read_text(encoding="utf-8")
    assert "COPY nginx-status.conf /etc/nginx/conf.d/status.conf" in dockerfile
    assert "include /etc/nginx/conf.d/*.conf;" in (FRONTEND / "nginx-main.conf").read_text(encoding="utf-8")


def test_the_status_page_answers_only_private_addresses_and_is_not_logged():
    conf = _status_conf()
    assert re.search(rf"^\s*listen\s+{STATUS_PORT};", conf, flags=re.M)
    assert re.search(r"^\s*access_log\s+off;", conf, flags=re.M)
    location = re.search(rf"location = {STATUS_PATH} \{{(.*?)\}}", conf, flags=re.S)
    assert location, f"no exact location {STATUS_PATH}"
    body = location.group(1)
    assert re.search(r"^\s*stub_status;", body, flags=re.M)
    assert set(re.findall(r"^\s*allow\s+([^;]+);", body, flags=re.M)) == PRIVATE_SOURCES
    # nginx takes the first matching rule: "deny all" must come after every allow.
    assert body.rstrip().endswith("deny all;")
    # Nothing else on the port: any other path is 404.
    assert re.search(r"location / \{\s*return 404;\s*\}", conf)


def test_no_compose_file_publishes_the_status_page():
    for name in COMPOSE_FILES:
        for service, spec in _services(name).items():
            for mapping in spec.get("ports", []):
                container_port = str(mapping).split(":")[-1].split("/")[0]
                assert container_port != str(STATUS_PORT), f"{name}: {service} publishes the status page ({mapping})"


def test_the_exporter_reads_the_page_and_holds_nothing_of_the_host():
    exporter = _exporter()
    assert re.fullmatch(r"nginx/nginx-prometheus-exporter:\d+\.\d+\.\d+@sha256:[0-9a-f]{64}", exporter["image"])
    assert exporter["profiles"] == ["observability"]
    assert exporter["command"] == [f"--nginx.scrape-uri=http://web:{STATUS_PORT}{STATUS_PATH}"]
    assert exporter["cap_drop"] == ["ALL"] and not exporter.get("cap_add")
    assert "no-new-privileges:true" in exporter["security_opt"] and exporter["read_only"] is True
    for key in ("ports", "volumes", "environment", "env_file", "secrets", "user"):
        assert key not in exporter, f"the exporter needs no {key}"
    assert exporter["mem_limit"] and exporter["pids_limit"] and exporter["restart"] == "unless-stopped"


def test_the_agent_scrapes_the_exporter_as_its_own_job_and_keeps_only_the_counters():
    alloy = _alloy()
    scrape = re.search(r'prometheus\.scrape "nginx" \{(.*?)\n\}', alloy, flags=re.S)
    assert scrape, "the agent does not scrape the exporter"
    assert f'"__address__" = "nginx-exporter:{EXPORTER_PORT}"' in scrape.group(1)
    assert 'job_name        = "nginx"' in scrape.group(1)
    assert "forward_to      = [prometheus.relabel.nginx_only.receiver]" in scrape.group(1)
    relabel = re.search(r'prometheus\.relabel "nginx_only" \{(.*?)\n\}', alloy, flags=re.S)
    assert relabel and 'action        = "keep"' in relabel.group(1)
    assert "forward_to = [prometheus.relabel.server.receiver]" in relabel.group(1)
    keep = re.compile(re.search(r'regex\s+=\s+"([^"]+)"', relabel.group(1)).group(1))
    # A Prometheus regex is anchored at both ends, as fullmatch is.
    kept = ["nginx_connections_active", "nginx_connections_accepted", "nginx_connections_handled",
            "nginx_connections_reading", "nginx_connections_writing", "nginx_connections_waiting",
            "nginx_http_requests_total", "nginx_up", "up"]
    dropped = ["go_goroutines", "process_resident_memory_bytes", "promhttp_metric_handler_requests_total",
               "nginx_exporter_build_info", "scrape_duration_seconds", "nginx_up_total"]
    assert all(keep.fullmatch(name) for name in kept)
    assert not any(keep.fullmatch(name) for name in dropped)


def test_the_connection_alert_moves_with_the_ceiling():
    main = (FRONTEND / "nginx-main.conf").read_text(encoding="utf-8")
    worker_connections = int(re.search(r"^\s*worker_connections\s+(\d+);", main, flags=re.M).group(1))
    assert re.search(r"^\s*worker_processes\s+auto;", main, flags=re.M)
    assert f"{SERVER_CPUS} shared AMD vCPU" in (ROOT / "DEPLOY.md").read_text(encoding="utf-8")
    # A proxied client holds two connections (its own and the upstream); the warning comes at half the client ceiling.
    half_of_the_client_ceiling = SERVER_CPUS * worker_connections // 2 // 2
    alerts = _alerts()
    assert alerts["RegenceNginxConnectionsHigh"]["expr"] == (
        f'max(nginx_connections_active{{job="nginx"}}) > {half_of_the_client_ceiling}')
    assert "nginx_up" in alerts["RegenceNginxStatusDown"]["expr"]
    assert 'up{job="nginx"}' in alerts["RegenceNginxStatusDown"]["expr"]


def test_the_alerts_are_replayed_over_time_in_ci():
    tests = yaml.safe_load((ROOT / "ops/prometheus/alerts_test.yml").read_text(encoding="utf-8"))
    assert tests["rule_files"] == ["alerts.yml"]
    replayed = {case["alertname"] for test in tests["tests"] for case in test["alert_rule_test"]}
    assert {"RegenceNginxConnectionsHigh", "RegenceNginxStatusDown"} <= replayed
    ci = (ROOT / ".github/workflows/ci.yml").read_text(encoding="utf-8")
    assert re.search(r"PROMETHEUS_IMAGE: prom/prometheus:v[\d.]+@sha256:[0-9a-f]{64}", ci)
    assert 'test rules /r/alerts_test.yml' in ci and 'check rules /r/alerts.yml' in ci
    assert "--profile observability up -d --no-deps nginx-exporter" in ci
