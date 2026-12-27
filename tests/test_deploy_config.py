# --- FILE: tests/test_deploy_config.py ---
"""
Production readiness: /health checks dependencies, production mode does not start with a weak
SECRET_KEY and hides the documentation, CORS_ORIGINS is set from the environment.
"""

import pytest
from pydantic import ValidationError

from src import main as main_module
from src.core.config import Settings, settings

BASE_ENV = {
    "POSTGRES_USER": "u", "POSTGRES_PASSWORD": "p", "POSTGRES_SERVER": "db",
    "POSTGRES_PORT": "5432", "POSTGRES_DB": "d",
}
STRONG_KEY = "k3Jx9-" * 8


def _settings(monkeypatch, **env) -> Settings:
    for key, value in {**BASE_ENV, **env}.items():
        monkeypatch.setenv(key, value)
    return Settings(_env_file=None)


# --- /health ---------------------------------------------------------------------------------

# The database check answers by default in every test (autouse stub in conftest.py); the "down" test patches it.

def test_health_reports_ok_when_dependencies_answer(client):
    res = client.get("/health")
    assert res.status_code == 200
    assert res.json()["checks"] == {"database": "ok", "redis": "ok"}


def test_health_is_503_when_redis_is_down(client, monkeypatch):
    from src.db import redis as redis_module

    async def broken_ping():
        raise ConnectionError("redis is down")

    monkeypatch.setattr(redis_module.redis_client, "ping", broken_ping)
    res = client.get("/health")
    assert res.status_code == 503
    assert res.json()["checks"]["redis"] == "unavailable"


def test_health_is_503_when_database_is_down(client, monkeypatch):
    async def broken():
        raise OSError("connection refused")

    monkeypatch.setattr(main_module, "_check_database", broken)
    res = client.get("/health")
    assert res.status_code == 503
    assert res.json()["checks"]["database"] == "unavailable"


def test_debug_echo_websocket_is_gone():
    paths = {getattr(route, "path", None) for route in main_module.app.routes}
    assert "/ws/ping" not in paths


# --- Settings ---------------------------------------------------------------------------------

@pytest.mark.parametrize("weak_key", ["test", "change-me-dev-only-secret-key", "x" * 31])
def test_production_refuses_weak_secret_key(monkeypatch, weak_key):
    with pytest.raises(ValidationError, match="SECRET_KEY"):
        _settings(monkeypatch, ENVIRONMENT="production", SECRET_KEY=weak_key)


def test_production_accepts_strong_secret_key(monkeypatch):
    assert _settings(monkeypatch, ENVIRONMENT="production", SECRET_KEY=STRONG_KEY).is_production


def test_production_refuses_an_insecure_cookie_and_the_example_db_password(monkeypatch):
    """Task 45.20: a login cookie over plain HTTP and the repository's database password give accounts away."""
    with pytest.raises(ValidationError, match="COOKIE_SECURE"):
        _settings(monkeypatch, ENVIRONMENT="production", SECRET_KEY=STRONG_KEY, COOKIE_SECURE="false")
    monkeypatch.delenv("COOKIE_SECURE")
    with pytest.raises(ValidationError, match="POSTGRES_PASSWORD"):
        _settings(monkeypatch, ENVIRONMENT="production", SECRET_KEY=STRONG_KEY, POSTGRES_PASSWORD="regence_password")
    # Empty means Secure in production; true is allowed; development keeps both freedoms.
    assert _settings(monkeypatch, ENVIRONMENT="production", SECRET_KEY=STRONG_KEY, COOKIE_SECURE="true").is_production
    dev = _settings(monkeypatch, ENVIRONMENT="development", COOKIE_SECURE="false", POSTGRES_PASSWORD="regence_password")
    assert dev.COOKIE_SECURE is False


def test_development_allows_simple_secret_key(monkeypatch):
    assert not _settings(monkeypatch, ENVIRONMENT="development", SECRET_KEY="dev").is_production


@pytest.mark.parametrize("raw, expected", [
    ("https://a.example, https://b.example", ["https://a.example", "https://b.example"]),
    ('["https://c.example"]', ["https://c.example"]),
    ("", []),
])
def test_cors_origins_from_environment(monkeypatch, raw, expected):
    assert expected == _settings(monkeypatch, SECRET_KEY="dev", CORS_ORIGINS=raw).CORS_ORIGINS


def test_production_hides_api_docs(monkeypatch):
    monkeypatch.setattr(settings, "ENVIRONMENT", "production")
    app = main_module.create_app()
    assert app.docs_url is None
    assert app.openapi_url is None

    monkeypatch.setattr(settings, "ENVIRONMENT", "development")
    assert main_module.create_app().docs_url == "/docs"


# --- Dockerfile ----------------------------------------------------------------------------------


def test_dockerfile_cmd_is_valid_json_with_graceful_shutdown():
    """
    The API command must parse: a broken continuation (a literal backslash-n) once kept the API from starting. It runs the
    launcher (src/serve.py, task 39.138), which serves with the graceful shutdown the compose stop grace period outlasts.
    """
    import json
    from pathlib import Path

    lines = (Path(__file__).resolve().parents[1] / "Dockerfile").read_text(encoding="utf-8").splitlines()
    start = next(i for i, line in enumerate(lines) if line.startswith("CMD "))
    command = ""
    for line in lines[start:]:
        command += line.rstrip().removesuffix("\\")
        if not line.rstrip().endswith("\\"):
            break
    args = json.loads(command.removeprefix("CMD "))
    assert args == ["python", "-m", "src.serve"]
    from src.serve import UVICORN_SETTINGS

    assert UVICORN_SETTINGS["timeout_graceful_shutdown"] == 10


def _pulled_images(dockerfile_text: str) -> list[str]:
    """
    The registry images a Dockerfile pulls: every FROM and every COPY --from (wherever the flag stands among the COPY
    options), less the names of its own earlier stages. Instructions are case-insensitive, as Docker reads them.
    """
    import re

    flags = re.M | re.I
    stages = set(re.findall(r"^FROM\s+\S+\s+AS\s+(\S+)", dockerfile_text, flags))
    images = re.findall(r"^FROM\s+(?:--platform=\S+\s+)?(\S+)", dockerfile_text, flags)
    images += re.findall(r"^COPY\b[^\n]*?--from=(\S+)", dockerfile_text, flags)
    return [image for image in images if image not in stages]


def test_the_image_scan_finds_copy_from_after_other_flags_and_skips_stages():
    """Review of #862: the scan matched --from only right after COPY, so `COPY --chown=... --from=image` slipped by."""
    text = ("FROM node:24@sha256:" + "a" * 64 + " AS build\n"
            "copy --chown=1000:1000 --from=ghcr.io/astral-sh/uv:0.13.8 /uv /usr/local/bin/uv\n"
            "COPY --from=build /app/dist /srv\n")
    assert _pulled_images(text) == ["node:24@sha256:" + "a" * 64, "ghcr.io/astral-sh/uv:0.13.8"]


def test_every_image_a_dockerfile_pulls_is_pinned_by_digest():
    """
    Supply chain (standard section 10, task 51.10): the uv image was copied from by tag only, so a moved tag could swap
    the binary that installs every dependency. Every FROM and every COPY --from of a registry image names a digest; a
    COPY --from of an earlier stage of the same file needs none.
    """
    import re
    from pathlib import Path

    root = Path(__file__).resolve().parents[1]
    for dockerfile in (root / "Dockerfile", root / "frontend" / "Dockerfile"):
        pulled = _pulled_images(dockerfile.read_text(encoding="utf-8"))
        assert pulled, dockerfile
        assert all(re.search(r"@sha256:[0-9a-f]{64}$", image) for image in pulled), (dockerfile, pulled)


def test_the_image_refuses_a_stockfish_of_another_major():
    """Task 39.213: the Debian package was unpinned - a rebuild after a point release could change the engine, and with
    it every bot's calibrated strength, unnoticed. The build checks the engine's own banner against STOCKFISH_MAJOR."""
    from pathlib import Path

    text = (Path(__file__).resolve().parents[1] / "Dockerfile").read_text(encoding="utf-8")
    assert "ARG STOCKFISH_MAJOR=17" in text
    assert 'echo quit | /usr/games/stockfish | head -n 1 | grep -E "^Stockfish ${STOCKFISH_MAJOR}([. ]|$)"' in text


def test_every_api_location_sets_the_client_address_itself():
    """Task 39.213: the health location did not overwrite X-Forwarded-For, so a forged one reached the API. Every
    location that proxies to the API either includes api_proxy.inc or sets both address headers."""
    import re
    from pathlib import Path

    text = (Path(__file__).resolve().parents[1] / "frontend" / "nginx_locations.inc").read_text(encoding="utf-8")
    for block in re.findall(r"location [^{]+\{(.*?)\n\}", text, flags=re.S):
        if "proxy_pass http://regence_api" in block:
            assert "proxy_set_header X-Forwarded-For $remote_addr;" in block
            assert "proxy_set_header X-Real-IP $remote_addr;" in block
