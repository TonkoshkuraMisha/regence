"""
Guard (cold audit 17.12, tasks 39.93 and 39.95): every integer in a route's path, query or request body has an upper
bound. A number above PostgreSQL's INTEGER reached asyncpg, which refused it with a DataError, and the player got a 500
instead of a refusal (feed before_id, a club or post id...). The routes take src/api/route_params.RowId or a
Query(le=...), request models BodyInt / BodyCount or a Field(le=...); this test reads the app's OpenAPI schema (request
bodies through their $refs, nested models and lists included), so a new route or field without a bound fails here. Plus
the HTTP path: such a number is a 422.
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


def _unbounded_body_integers(schema: dict, where: str, components: dict, seen: frozenset[str]) -> list[str]:
    """Where a request body schema holds an integer without an upper bound: model.field, [] marks a list's item."""
    if "$ref" in schema:
        name = schema["$ref"].rsplit("/", 1)[-1]
        if name in seen:
            return []
        return _unbounded_body_integers(components[name], name, components, seen | {name})
    found = []
    if schema.get("type") == "integer" and "maximum" not in schema and "exclusiveMaximum" not in schema:
        found.append(where)
    for key in ("anyOf", "oneOf", "allOf"):
        for branch in schema.get(key, []):
            found += _unbounded_body_integers(branch, where, components, seen)
    if isinstance(schema.get("items"), dict):
        found += _unbounded_body_integers(schema["items"], f"{where}[]", components, seen)
    if isinstance(schema.get("additionalProperties"), dict):
        found += _unbounded_body_integers(schema["additionalProperties"], f"{where}{{}}", components, seen)
    model = where.split(".", 1)[0]
    for name, field in schema.get("properties", {}).items():
        found += _unbounded_body_integers(field, f"{model}.{name}", components, seen)
    return found


def test_every_integer_in_a_request_body_has_an_upper_bound():
    spec = app.openapi()
    components = spec.get("components", {}).get("schemas", {})
    unbounded: set[str] = set()
    for path, operations in spec["paths"].items():
        for method, operation in operations.items():
            for content in operation.get("requestBody", {}).get("content", {}).values():
                found = _unbounded_body_integers(content.get("schema", {}), f"{method.upper()} {path}", components,
                                                 frozenset())
                unbounded.update(found)
    assert sorted(unbounded) == []


def test_a_number_above_the_database_integer_is_refused_not_a_500(client, token_user_1):
    headers = {"Authorization": f"Bearer {token_user_1}"}
    too_big = MAX_NUMERIC_ID + 1
    for url in (f"/api/v1/feed?before_id={too_big}", f"/api/v1/clubs/{too_big}", f"/api/v1/feed/posts/{too_big}",
                f"/api/v1/messages/with/player1?before_id={too_big}"):
        assert client.get(url, headers=headers).status_code == 422, url


def test_a_body_number_above_the_database_integer_is_refused_not_a_500(client, token_user_1):
    headers = {"Authorization": f"Bearer {token_user_1}"}
    too_big = MAX_NUMERIC_ID + 1
    bodies = (
        ("/api/v1/moderation/reports", {"target": "player2", "reason": "cheating", "game_id": too_big}),
        ("/api/v1/moderation/decision-appeal", {"report_id": too_big}),
        ("/api/v1/social/notifications/read", {"ids": [too_big]}),
        ("/api/v1/client-errors", {"kind": "error", "message": "m", "url": "/", "game_id": too_big}),
    )
    for url, body in bodies:
        assert client.post(url, json=body, headers=headers).status_code == 422, url
