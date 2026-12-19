"""
Guard (cold audit 17.12, task 39.93): every integer in a route's path or query has an upper bound. A number above
PostgreSQL's INTEGER reached asyncpg, which refused it with a DataError, and the player got a 500 instead of a refusal
(feed before_id, a club or post id...). The routes take src/api/route_params.RowId or a Query(le=...); this test reads the
app's OpenAPI schema, so a new route without a bound fails here. Plus the HTTP path: such a number is a 422.
"""

from src.core.public_ids import MAX_NUMERIC_ID
from src.main import app


def _integers(schema: dict) -> list[dict]:
    """The integer schemas of a parameter: itself, or the integer branch of an optional one (anyOf with null)."""
    found = [schema] if schema.get("type") == "integer" else []
    for branch in schema.get("anyOf", []):
        found += _integers(branch)
    return found


def test_every_integer_route_parameter_has_an_upper_bound():
    unbounded = []
    for path, operations in app.openapi()["paths"].items():
        for method, operation in operations.items():
            for parameter in operation.get("parameters", []):
                for schema in _integers(parameter.get("schema", {})):
                    if "maximum" not in schema and "exclusiveMaximum" not in schema:
                        unbounded.append(f"{method.upper()} {path} {parameter['in']}:{parameter['name']}")
    assert unbounded == []


def test_a_number_above_the_database_integer_is_refused_not_a_500(client, token_user_1):
    headers = {"Authorization": f"Bearer {token_user_1}"}
    too_big = MAX_NUMERIC_ID + 1
    for url in (f"/api/v1/feed?before_id={too_big}", f"/api/v1/clubs/{too_big}", f"/api/v1/feed/posts/{too_big}",
                f"/api/v1/messages/with/player1?before_id={too_big}"):
        assert client.get(url, headers=headers).status_code == 422, url
