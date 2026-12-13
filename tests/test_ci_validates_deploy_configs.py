"""
CI checks every configuration production runs (cold audit 13.12, task 39.76). The server runs docker-compose.prod.yml
with the TLS overlay docker-compose.tls.yml, and nginx with frontend/nginx-tls.conf on top of the image's own config;
the production stack job validated only the first of each, so a broken TLS file passed every gate and stopped `web` on
the first deploy. This guard reads .github/workflows/ci.yml: each deploy compose file is in a `config` check, and the
TLS server config is mounted into an `nginx -t` run.
"""

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CI = (ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
# The compose files the production server combines (COMPOSE_FILE written by scripts/deploy/make_env.py).
DEPLOY_COMPOSE_FILES = ("docker-compose.prod.yml", "docker-compose.tls.yml")


def test_the_production_server_combines_these_compose_files():
    make_env = (ROOT / "scripts" / "deploy" / "make_env.py").read_text(encoding="utf-8")
    assert ":".join(DEPLOY_COMPOSE_FILES) in make_env


def test_every_deploy_compose_file_is_validated():
    checks = re.findall(r"docker compose ((?:-f \S+ )+)config --quiet", CI)
    validated = {name for check in checks for name in re.findall(r"-f (\S+)", check)}
    assert set(DEPLOY_COMPOSE_FILES) <= validated
    assert any("docker-compose.tls.yml" in check and "docker-compose.prod.yml" in check for check in checks)


def test_the_tls_server_config_goes_through_nginx_t():
    step = CI[CI.index("name: Validate nginx TLS config"):]
    step = step[:step.index("\n      - name:")] if "\n      - name:" in step else step
    assert "frontend/nginx-tls.conf:/etc/nginx/conf.d/tls.conf" in step
    assert "/etc/nginx/certs" in step and "nginx -t" in step
