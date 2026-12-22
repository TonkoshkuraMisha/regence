"""
scripts/ci/drain_watch.py, the CI probe of an update's drain (owner decision of 22.12.2026): it reads /health's
info.drain from the API, and anything that is not that answer - no connection, a body that is not JSON, a body without
the field - is "no answer" (an empty state the check ignores), never a state it would count.
"""

import importlib.util
from pathlib import Path

import httpx

SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "ci" / "drain_watch.py"
spec = importlib.util.spec_from_file_location("drain_watch", SCRIPT)
drain_watch = importlib.util.module_from_spec(spec)
spec.loader.exec_module(drain_watch)


def _client(handler) -> httpx.Client:
    return httpx.Client(base_url="http://api:8000", transport=httpx.MockTransport(handler))


def test_the_state_is_the_health_reports_drain_field():
    for reported in ("draining", "off", "unknown"):
        body = {"status": "healthy", "info": {"engine": "ok", "drain": reported}}
        with _client(lambda request, body=body: httpx.Response(200, json=body)) as http:
            assert drain_watch.state(http) == reported
    # A degraded API (503) still reports the drain it knows.
    with _client(lambda request: httpx.Response(503, json={"info": {"drain": "draining"}})) as http:
        assert drain_watch.state(http) == "draining"


def test_anything_but_that_answer_is_no_answer():
    def refused(request):
        raise httpx.ConnectError("the old API stopped", request=request)

    with _client(refused) as http:
        assert drain_watch.state(http) == ""
    with _client(lambda request: httpx.Response(429, text="<html>Too Many Requests</html>")) as http:
        assert drain_watch.state(http) == ""
    for body in ({"status": "alive"}, {"info": "none"}, [1, 2]):
        with _client(lambda request, body=body: httpx.Response(200, json=body)) as http:
            assert drain_watch.state(http) == ""
