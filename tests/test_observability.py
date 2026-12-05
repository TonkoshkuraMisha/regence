"""
Observability: Prometheus metrics (HTTP, WS actions, DB pool) and Sentry connection only when a DSN is set.
"""

import pytest
from prometheus_client import REGISTRY
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine
from sqlalchemy.pool import AsyncAdaptedQueuePool

from src.api import websockets as ws_module
from src.core import observability as obs
from src.core.config import settings
from src.models.user import User
from src.services.matchmaker import MatchmakingError


def _sample(name: str, **labels) -> float:
    return REGISTRY.get_sample_value(name, labels) or 0.0


class _NoDbSession:
    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False

    def in_transaction(self):
        return False


@pytest.fixture
def silent_send(monkeypatch):
    sent: list[dict] = []

    async def fake_send(payload, user_id):
        sent.append(payload)

    monkeypatch.setattr(ws_module.manager, "send_personal_message", fake_send)
    return sent


# --- /metrics and HTTP ------------------------------------------------------------------------

def test_metrics_endpoint_exposes_application_metrics(client):
    res = client.get("/metrics")
    assert res.status_code == 200
    assert res.headers["content-type"].startswith("text/plain")
    for name in ("regence_ws_connections", "regence_ws_actions_total", "regence_db_pool_checked_out",
                 "regence_games_finished_total", "regence_http_requests_total"):
        assert name in res.text


def test_http_requests_are_counted_by_route_template(client):
    route = "/api/v1/profile/{username}"
    before = _sample("regence_http_requests_total", method="GET", route=route, status="404")
    client.get("/api/v1/profile/nobody_with_this_name")
    client.get("/api/v1/profile/another_missing_name")
    # The label is the route template, not the path: two different names give one time series.
    assert _sample("regence_http_requests_total", method="GET", route=route, status="404") == before + 2


def test_metrics_scrapes_are_not_counted(client):
    before = _sample("regence_http_requests_total", method="GET", route="/metrics", status="200")
    client.get("/metrics")
    assert _sample("regence_http_requests_total", method="GET", route="/metrics", status="200") == before


# --- WebSocket actions --------------------------------------------------------------------------

@pytest.mark.parametrize("raised, outcome", [
    (None, obs.OUTCOME_OK),
    (ws_module._Ignore(), obs.OUTCOME_IGNORED),
    (MatchmakingError("opponent_in_game"), obs.OUTCOME_REJECTED),
    (RuntimeError("boom"), obs.OUTCOME_ERROR),
])
async def test_ws_action_outcome_and_duration_are_recorded(silent_send, raised, outcome):
    async def handler(ctx, data):
        if raised is not None:
            raise raised

    user = User(id=901, username="metrics_user")
    count_before = _sample("regence_ws_actions_total", action="make_move", outcome=outcome)
    observed_before = _sample("regence_ws_action_seconds_count", action="make_move")

    await ws_module._dispatch_action(lambda: _NoDbSession(), user, "make_move", handler, {})

    assert _sample("regence_ws_actions_total", action="make_move", outcome=outcome) == count_before + 1
    assert _sample("regence_ws_action_seconds_count", action="make_move") == observed_before + 1


async def test_rate_limited_ws_action_is_counted(silent_send, monkeypatch):
    async def over_limit(user_id, action_name):
        return False

    monkeypatch.setattr(ws_module, "_within_rate_limit", over_limit)
    before = _sample("regence_ws_actions_total", action="chat_message", outcome=obs.OUTCOME_RATE_LIMITED)

    accepted = await ws_module._handle_message(
        lambda: _NoDbSession(), User(id=902, username="spammer"), '{"action": "chat_message", "game_id": 5, "text": "hi"}',
    )

    assert accepted is False
    assert _sample("regence_ws_actions_total", action="chat_message", outcome=obs.OUTCOME_RATE_LIMITED) == before + 1


# --- DB pool and labels -------------------------------------------------------------------------

async def test_pool_gauge_follows_checkout_and_checkin(tmp_path):
    engine = create_async_engine(
        f"sqlite+aiosqlite:///{(tmp_path / 'gauge.db').as_posix()}", poolclass=AsyncAdaptedQueuePool,
    )
    obs.instrument_engine(engine)
    base = _sample("regence_db_pool_checked_out")
    try:
        async with engine.connect() as conn:
            await conn.execute(text("SELECT 1"))
            assert _sample("regence_db_pool_checked_out") == base + 1
        assert _sample("regence_db_pool_checked_out") == base
    finally:
        await engine.dispose()


@pytest.mark.parametrize("raw, label", [
    ("checkmate", "checkmate"),
    ("FIVEFOLD_REPETITION", "fivefold_repetition"),
    ("", "other"),
    (None, "other"),
    ("user-controlled; DROP", "other"),
    ("x" * 41, "other"),
])
def test_bounded_label_keeps_label_set_finite(raw, label):
    assert obs.bounded_label(raw) == label


# --- Sentry -------------------------------------------------------------------------------------

def test_sentry_is_off_without_dsn(monkeypatch):
    monkeypatch.setattr(settings, "SENTRY_DSN", "")
    assert obs.init_sentry("api") is False


def test_sentry_init_does_not_send_personal_data(monkeypatch):
    import sentry_sdk

    calls: list[dict] = []
    tags: list[tuple[str, str]] = []
    monkeypatch.setattr(sentry_sdk, "init", lambda **kwargs: calls.append(kwargs))
    monkeypatch.setattr(sentry_sdk, "set_tag", lambda key, value: tags.append((key, value)))
    monkeypatch.setattr(settings, "SENTRY_DSN", "https://key@sentry.example/1")

    assert obs.init_sentry("worker") is True
    assert calls[0]["send_default_pii"] is False
    assert calls[0]["release"] == f"regence@{settings.VERSION}"
    assert calls[0]["traces_sample_rate"] == settings.SENTRY_TRACES_SAMPLE_RATE
    assert tags == [("component", "worker")]


class _Route:
    def __init__(self, path_format: str):
        self.path_format = path_format


@pytest.mark.parametrize("path, template, label", [
    ("/api/v1/profile/alice", "/profile/{username}", "/api/v1/profile/{username}"),  # router prefix not in the template
    ("/api/v1/profile/alice", "/api/v1/profile/{username}", "/api/v1/profile/{username}"),  # already a full template
    ("/api/v1/bots/list", "/list", "/api/v1/bots/list"),
    ("/health", "/health", "/health"),
    ("/files/a/b/c", "/files/{rest:path}", "/files/{rest:path}"),
])
def test_route_template_restores_router_prefix(path, template, label):
    assert obs.route_template({"path": path, "route": _Route(template)}) == label


def test_route_template_for_unmatched_request():
    assert obs.route_template({"path": "/nowhere"}) == "unmatched"


# --- Game metrics (task 35.17) -------------------------------------------------------------------

async def test_rejected_moves_are_counted_by_reason_and_accepted_moves_record_the_lag_refund():
    from src.services.game_state import state_manager

    await state_manager.initialize_game(game_id=9701, white_id=71, black_id=72, base_time_ms=60000, increment_ms=0)
    rejected = _sample("regence_moves_rejected_total", reason="not_your_turn")
    refunds = _sample("regence_lag_refund_ms_count")

    assert (await state_manager.process_atomic_move(9701, 72, "m1", "e7e5"))["reason"] == "not_your_turn"
    assert (await state_manager.process_atomic_move(9701, 71, "m2", "e2e4", client_elapsed_ms=0))["status"] == "success"

    assert _sample("regence_moves_rejected_total", reason="not_your_turn") == rejected + 1
    assert _sample("regence_lag_refund_ms_count") == refunds + 1


async def test_a_failed_result_record_is_counted_and_re_raised(monkeypatch):
    from sqlalchemy.exc import IntegrityError

    from src.services.game_state import state_manager

    async def refused(*args, **kwargs):
        raise IntegrityError("insert", {}, Exception("duplicate key"))

    monkeypatch.setattr(state_manager, "_record_finish", refused)
    before = _sample("regence_game_record_failures_total", kind="constraint")
    with pytest.raises(IntegrityError):
        await state_manager.finish_game(None, 1, "1-0", "resignation")  # type: ignore[arg-type]
    assert _sample("regence_game_record_failures_total", kind="constraint") == before + 1


async def test_active_games_gauge_reads_the_redis_set():
    from src.db import redis as redis_module

    await redis_module.redis_client.sadd("active_games", "1", "2", "3")
    await obs.refresh_active_games()
    assert _sample("regence_active_games") == 3


async def test_event_loop_lag_is_sampled(monkeypatch):
    import asyncio

    before = _sample("regence_event_loop_lag_seconds_count")
    task = asyncio.create_task(obs.watch_event_loop_lag(0.01))
    await asyncio.sleep(0.05)
    task.cancel()
    await asyncio.gather(task, return_exceptions=True)
    assert _sample("regence_event_loop_lag_seconds_count") > before
