"""
Every route that takes a player's name answers a stranger the same for a hidden child as for a name that does not exist
(task 44.12, the lessons of 08.12 into guards; the rule is task 44.5's: a child's account must not be discoverable). The
routes are found in the application's own OpenAPI description, so a new {username} route is checked without anyone
remembering to add it. For each: the same status code and, for an error, the same error code - as a stranger, and as a
guest for the reads. A route with another path parameter (a club) gets a missing id there, so it answers for that
first - such a route still has to be checked by its own test with a real club.
"""

import pytest

from src.main import app
from tests.test_kid_profile import auth, family  # noqa: F401 - the fixture is used by name

UNKNOWN = "nobody_zz"
CHILD = "kid_p"          # the child of the family fixture: follows only friend_p
# A valid body for the routes that read one before the name (an empty one would be refused before the lookup, the same
# for both names, and prove nothing). The others take {}.
BODIES: dict[str, dict] = {
    "/api/v1/social/challenge/{username}": {"code": "abcd1234"},
    "/api/v1/messages/with/{username}": {"body": "hi"},
}


def _name_routes() -> list[tuple[str, str]]:
    """(method, path) of every route with a {username} parameter, other path parameters filled with a missing id."""
    found = []
    for path, operations in app.openapi()["paths"].items():
        if "{username}" not in path:
            continue
        concrete = path
        for part in path.split("/"):
            if part.startswith("{") and part != "{username}":
                concrete = concrete.replace(part, "999999")
        found.extend((method.upper(), concrete) for method in operations)
    return sorted(found)


ROUTES = _name_routes()


def _answer(client, method: str, path: str, name: str, viewer) -> tuple[int, object]:
    response = client.request(method, path.replace("{username}", name), headers=auth(viewer), json=BODIES.get(path, {}))
    body = response.json() if response.headers.get("content-type", "").startswith("application/json") else None
    code = body.get("detail", {}).get("code") if isinstance(body, dict) and isinstance(body.get("detail"), dict) else None
    return response.status_code, code


def test_the_routes_are_found():
    assert len(ROUTES) >= 20 and ("GET", "/api/v1/profile/{username}") in ROUTES


@pytest.mark.parametrize(("method", "path"), ROUTES)
async def test_a_hidden_child_answers_like_an_unknown_name(client, family, method, path):  # noqa: F811
    _kid, _adult, stranger, _friend, _game = family
    viewers = (stranger, None) if method == "GET" else (stranger,)
    for viewer in viewers:
        assert _answer(client, method, path, CHILD, viewer) == _answer(client, method, path, UNKNOWN, viewer), viewer
