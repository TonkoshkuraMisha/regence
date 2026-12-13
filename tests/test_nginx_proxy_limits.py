"""
The proxy's time limits and compression (task 45.20, cold review 08.12). The shipped nginx config used to give every
/api/ request the WebSocket's hour (`proxy_read_timeout 1h` in api_proxy.inc), so a stuck HTTP request held a
connection and an API worker slot for an hour, and nothing was compressed. This guard reads the shipped files:

- only the WebSocket location has the long timeouts; the shared API proxy has none (nginx's default 60 s);
- the WebSocket location covers the one WebSocket route the client opens (gameSocket.ts);
- the static files are compressed, the API answers are not (a JSON answer with a token next to reflected text is what
  a compression side channel needs).

- nginx closes an idle keep-alive connection to the API before uvicorn does (task 39.75): otherwise nginx sends a request
  on a connection uvicorn is closing, and a POST, which nginx never retries, gets a 502.

`nginx -t` on these files runs in CI's production stack job (the image is built from them).
"""

import re
from pathlib import Path

FRONTEND = Path(__file__).resolve().parent.parent / "frontend"
WS_PATH = "/api/v1/ws/matchmaking"


def _text(name: str) -> str:
    return (FRONTEND / name).read_text(encoding="utf-8")


def _prefix_locations() -> dict[str, str]:
    """Plain prefix locations of nginx_locations.inc: path -> body."""
    return dict(re.findall(r"^location (/\S*) \{([^}]*)\}", _text("nginx_locations.inc"), flags=re.M))


def test_the_shared_api_proxy_has_no_long_timeout():
    proxy = _text("api_proxy.inc")
    assert not re.search(r"^\s*proxy_(read|send)_timeout", proxy, flags=re.M)


def test_only_the_websocket_location_waits_an_hour():
    locations = _prefix_locations()
    long_waits = {path for path, body in locations.items() if re.search(r"proxy_read_timeout\s+1h;", body)}
    assert long_waits == {"/api/v1/ws/"}
    assert WS_PATH.startswith("/api/v1/ws/")
    assert WS_PATH in _text("src/services/gameSocket.ts")
    assert "api_proxy.inc" in locations["/api/v1/ws/"]


def test_static_files_are_compressed_and_api_answers_are_not():
    locations_file = _text("nginx_locations.inc")
    assert re.search(r"^gzip on;", locations_file, flags=re.M)
    types = re.search(r"^gzip_types ([^;]+);", locations_file, flags=re.M)
    assert types is not None
    assert {"application/javascript", "text/css", "image/svg+xml"} <= set(types.group(1).split())
    assert re.search(r"^gzip off;", _text("api_proxy.inc"), flags=re.M)


def _seconds(value: str) -> int:
    """An nginx time ("30s", "1m", "45") in seconds."""
    number, unit = re.fullmatch(r"(\d+)([smh]?)", value).groups()
    return int(number) * {"": 1, "s": 1, "m": 60, "h": 3600}[unit]


def test_nginx_closes_an_idle_api_connection_before_uvicorn():
    upstream = re.search(r"upstream regence_api \{([^}]*)\}", _text("nginx.conf")).group(1)
    assert re.search(r"^\s*keepalive \d+;", upstream, flags=re.M), "keep-alive to the API is what the timeouts are for"
    nginx_idle = _seconds(re.search(r"^\s*keepalive_timeout (\S+);", upstream, flags=re.M).group(1))
    dockerfile = (FRONTEND.parent / "Dockerfile").read_text(encoding="utf-8")
    uvicorn_idle = int(re.search(r'"--timeout-keep-alive", "(\d+)"', dockerfile).group(1))
    assert nginx_idle < uvicorn_idle
