"""
Every route has a request limit (task 43.12, cold review 08.12, R-13, R-14): the guard walks the application's routes and
fails on one without a rate_limit dependency unless it is named below with the reason; the default limit of a section is
put on its router (rate_limit.section_limit), so a new route is limited without anyone remembering it. Also: creating
tournaments against bots has its own limit (each queues simulations), and a guest's view of an arena page does not
rebuild the table on every request.
"""

from collections.abc import Iterator
from typing import Any

from fastapi.routing import APIRoute

from src.core.config import settings
from src.main import app
from src.services import arena as arena_service

# Routes without the dependency, each with the reason it is not needed or is limited otherwise.
UNLIMITED = {
    "/health": "readiness for Docker and the uptime monitor; nginx limits it per address (zone health)",
    "/health/ready": "the same as /health",
    "/health/live": "answers without touching anything",
    "/metrics": "not published through nginx, only inside the compose network",
    "/api/v1/client-errors": "its own limit in the body (RATE_LIMIT_CLIENT_ERRORS) and a size cap",
    "/api/v1/csp-report": "its own limit in the body (RATE_LIMIT_CLIENT_ERRORS) and a size cap",
    "/api/v1/mail/brevo": "the mail provider's webhook: a shared secret, bursts of events from one address",
}


def _calls(dependant: Any) -> Iterator[Any]:
    for sub in dependant.dependencies:
        yield sub.call
        yield from _calls(sub)


Route = tuple[str, APIRoute, tuple[Any, ...]]


def _routes(routes: list[Any], prefix: str = "", outer: tuple[Any, ...] = ()) -> Iterator[Route]:
    """Every APIRoute with its full path and the dependencies of the routers it is included through."""
    for route in routes:
        if isinstance(route, APIRoute):
            yield prefix + route.path, route, outer
        elif hasattr(route, "original_router"):        # an included router, resolved lazily by FastAPI
            context = route.include_context
            inherited = tuple(d.dependency for d in (*context.dependencies, *route.original_router.dependencies))
            yield from _routes(route.original_router.routes, prefix + context.prefix, outer + inherited)


def test_every_route_has_a_limit_or_a_named_reason():
    missing = []
    seen = set()
    for path, route, outer in _routes(app.routes):
        seen.add(path)
        limited = any(getattr(call, "rate_limit_scope", None) for call in (*_calls(route.dependant), *outer))
        if not limited and path not in UNLIMITED:
            missing.append(f"{','.join(sorted(route.methods))} {path}")
    assert not missing, f"routes without a request limit (put section_limit on the router): {missing}"
    assert not set(UNLIMITED) - seen, "a named exception no longer exists - drop it"


def test_a_section_limit_refuses_past_its_count(client, monkeypatch, freeze_rate_limit_window):
    monkeypatch.setattr(settings, "RATE_LIMIT_SECTION_GUEST", 2)
    codes = [client.get("/api/v1/themes").status_code for _ in range(3)]
    assert codes == [200, 200, 429]


def test_creating_tournaments_has_its_own_limit(client, monkeypatch, token_user_1, freeze_rate_limit_window):
    headers = {"Authorization": f"Bearer {token_user_1}"}
    assert client.post("/api/v1/tournaments", json={}, headers=headers).status_code == 422   # within the limit
    monkeypatch.setattr(settings, "RATE_LIMIT_TOURNAMENT_CREATE", 1)
    refused = client.post("/api/v1/tournaments", json={}, headers=headers)
    assert (refused.status_code, refused.json()["detail"]["code"]) == (429, "rate_limited")


async def test_a_guest_table_is_rebuilt_only_when_older_than_its_ttl(db_session, monkeypatch):
    builds = []

    async def results(db, arena_id, *, with_summary):
        builds.append(arena_id)
        return [{"build": len(builds)}], None

    monkeypatch.setattr(arena_service, "results", results)
    monkeypatch.setattr(arena_service, "_guest_tables", {})
    now = [100.0]
    first = await arena_service.guest_results(db_session, 7, with_summary=False, clock=lambda: now[0])
    now[0] += arena_service.GUEST_TABLE_TTL_S / 2
    assert await arena_service.guest_results(db_session, 7, with_summary=False, clock=lambda: now[0]) == first
    now[0] += arena_service.GUEST_TABLE_TTL_S
    assert (await arena_service.guest_results(db_session, 7, with_summary=False, clock=lambda: now[0]))[0] == [{"build": 2}]
    assert builds == [7, 7]


def test_every_test_counts_in_one_limiter_window():
    # The guard for the class the webhook test fell into on merge train 101: the limiter's window clock is pinned for
    # every test (tests/conftest.py), so a test's requests never straddle a window's end.
    # (conftest is not imported here: a second import of it would rebuild the test database under the app.)
    from src.api import rate_limit

    pinned = rate_limit.window_clock()
    assert pinned % 86_400 == 0                 # the start of a day: every minute, hour and day window starts there
    assert rate_limit._window(60) == (int(pinned) // 60, 60)
