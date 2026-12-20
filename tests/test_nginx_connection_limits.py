"""
The web image sets nginx's connection limits itself (TD-38, cold audit 20.12.2026) instead of the stock 1024 per worker.

The guard reads the shipped files: the Dockerfile installs frontend/nginx-main.conf as the main config, the main config
still loads the site (conf.d/*.conf) and the MIME types, its connection ceiling is well above the stock one, and each
worker may open enough files for its connections (two descriptors each are the worst case: a WebSocket and its upstream
count as two connections already, so one file per connection plus the static files being sent).
`nginx -t` on the built image runs in CI's production stack job.
"""

import re
from pathlib import Path

FRONTEND = Path(__file__).resolve().parent.parent / "frontend"
STOCK_WORKER_CONNECTIONS = 1024
# The ceiling the main config must at least give one worker: a few thousand concurrent games per worker.
MIN_WORKER_CONNECTIONS = 8192


def _main() -> str:
    return (FRONTEND / "nginx-main.conf").read_text(encoding="utf-8")


def _number(directive: str) -> int:
    match = re.search(rf"^\s*{directive}\s+(\d+);", _main(), flags=re.M)
    assert match, f"{directive} is not set in nginx-main.conf"
    return int(match.group(1))


def test_the_image_installs_the_main_config():
    dockerfile = (FRONTEND / "Dockerfile").read_text(encoding="utf-8")
    assert "COPY nginx-main.conf /etc/nginx/nginx.conf" in dockerfile
    assert "COPY nginx.conf /etc/nginx/conf.d/default.conf" in dockerfile


def test_the_main_config_still_loads_the_site():
    main = _main()
    assert "include /etc/nginx/conf.d/*.conf;" in main
    assert "include       /etc/nginx/mime.types;" in main
    assert re.search(r"^\s*worker_processes\s+auto;", main, flags=re.M)


def test_the_connection_ceiling_is_set_and_files_are_enough_for_it():
    connections = _number("worker_connections")
    assert connections >= MIN_WORKER_CONNECTIONS > STOCK_WORKER_CONNECTIONS
    assert _number("worker_rlimit_nofile") > connections
