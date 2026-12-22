"""
Guard for task 48.25: nginx answers an address the site does not have with 404 (the app's own page, which says "not
found"), so a search engine does not index a copy of the home page under every made-up address. nginx learns which
addresses the app has from the map $spa_route in frontend/nginx.conf: the first part of every path frontend/src/App.tsx
routes, in any letter case, as the client's router matches them. A route added to App.tsx and not to the map, or a link
the server sends players to (an e-mail, the return from Google) outside it, would answer 404 to a crawler (a visitor
still sees the page) - these tests fail instead.
"""

import ast
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FRONTEND = ROOT / "frontend"
# Functions of src/ that take a client path to send a player to: the guardian letters and the return from Google.
LINK_BUILDERS = {"_guardian_letter", "site_url"}


def _client_first_parts() -> set[str]:
    paths = re.findall(r'path="([^"]*)"', (FRONTEND / "src" / "App.tsx").read_text(encoding="utf-8"))
    return {path.split("/")[1] for path in paths if path.startswith("/") and path != "/"}


def _nginx_map() -> str:
    config = (FRONTEND / "nginx.conf").read_text(encoding="utf-8")
    block = re.search(r"map \$uri \$spa_route \{(.*?)\n\}", config, re.S)
    assert block, "map $spa_route was not found in nginx.conf"
    return block.group(1)


def _map_entries() -> list[str]:
    return re.findall(r"~\*\^/([\w-]+)\(/\|\$\)\s+1;", _nginx_map())


def test_nginx_knows_every_client_route_and_nothing_else():
    entries = _map_entries()
    assert len(entries) == len(set(entries)), "a route is listed twice"
    assert set(entries) == _client_first_parts()
    # Every entry is case-insensitive (~*): the client's router opens /Puzzles as /puzzles.
    assert len(re.findall(r"^\s*~", _nginx_map(), re.M)) == len(entries)


def _server_links() -> set[str]:
    """Client paths the server sends players to: e-mail links (PUBLIC_BASE_URL + a path) and the link builders' paths."""
    paths: set[str] = set()
    for file in (ROOT / "src").rglob("*.py"):
        for node in ast.walk(ast.parse(file.read_text(encoding="utf-8"))):
            if isinstance(node, ast.JoinedStr):
                for before, after in zip(node.values, node.values[1:], strict=False):
                    if (isinstance(before, ast.FormattedValue) and "PUBLIC_BASE_URL" in ast.unparse(before.value)
                            and isinstance(after, ast.Constant) and str(after.value).startswith("/")):
                        paths.add(re.split(r"[?#]", after.value)[0])
            elif isinstance(node, ast.Call) and getattr(node.func, "attr", getattr(node.func, "id", None)) in LINK_BUILDERS:
                paths |= {arg.value for arg in node.args
                          if isinstance(arg, ast.Constant) and isinstance(arg.value, str) and arg.value.startswith("/")}
    return paths


def test_every_link_the_server_sends_is_a_client_route():
    links = _server_links()
    # The scan still finds the links it was written for (a rename of the builders must not empty it).
    assert {"/", "/verify-email", "/reset-password", "/guardian-code", "/clubs/guardian", "/clubs/table-consent"} <= links
    routes = set(_map_entries())
    assert not [link for link in links if link != "/" and link.split("/")[1].lower() not in routes]


def test_the_home_page_is_a_route_and_the_rest_is_404():
    block = _nginx_map()
    assert re.search(r"^\s*default\s+0;", block, re.M)
    assert re.search(r"^\s*/\s+1;", block, re.M)
    locations = (FRONTEND / "nginx_locations.inc").read_text(encoding="utf-8")
    app = re.search(r"location @app \{(.*?)\n\}", locations, re.S)
    assert app and "error_page 404 /index.html;" in app.group(1) and "return 404;" in app.group(1)
    assert re.search(r"location / \{[^}]*try_files \$uri \$uri/ @app;", locations)
