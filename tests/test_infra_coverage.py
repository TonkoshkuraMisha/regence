"""
Infrastructure modules: Celery signals and schedule (src/worker/celery_app.py), task dispatch
(src/services/task_dispatch.py), mail sending (src/services/mailer.py), the rate limiter
(src/api/rate_limit.py) and the application lifecycle (src/main.py). Broker, SMTP and Redis are stubbed;
time is fixed by stubbing the clock.
"""

import asyncio
import logging
import smtplib
from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from starlette.requests import Request

from src import main as main_module
from src.api import rate_limit
from src.core.config import settings
from src.core.security import create_user_token
from src.services import mailer, task_dispatch
from src.worker import celery_app as celery_module

# ---------------------------------------------------------------- celery_app


def test_task_signals_open_and_close_log_context(caplog):
    with caplog.at_level(logging.INFO, logger="regence.task"):
        celery_module._bind_task_context(task_id="t1", task=SimpleNamespace(name="analyze_game"), args=(7,))
        assert "t1" in celery_module._task_log_tokens
        celery_module._release_task_context(task_id="t1", state="SUCCESS")
    assert "t1" not in celery_module._task_log_tokens
    assert "task_started" in caplog.text and "task_finished" in caplog.text


def test_task_context_without_numeric_arg_and_unknown_task():
    celery_module._bind_task_context(task_id="t2", task=None, args=("x",))
    celery_module._release_task_context(task_id="t2", state="SUCCESS")
    celery_module._release_task_context(task_id="never-started", state="SUCCESS")  # no token: does not fail
    assert "t2" not in celery_module._task_log_tokens


def test_task_failure_is_logged_with_stack(caplog):
    error = RuntimeError("boom")
    with caplog.at_level(logging.ERROR, logger="regence.task"):
        celery_module._log_task_failure(task_id="t3", exception=error, einfo=SimpleNamespace(tb=None))
        celery_module._log_task_failure(task_id="t4", exception=None)
    assert caplog.text.count("task_failed") == 2


def test_logging_and_metrics_signals(monkeypatch):
    configured: list[str] = []
    monkeypatch.setattr(celery_module, "configure_logging", configured.append)
    celery_module._configure_worker_logging()
    assert configured == ["worker"]

    ports: list[int] = []
    monkeypatch.setattr(celery_module, "start_worker_metrics_server", ports.append)
    celery_module._serve_worker_metrics()
    assert ports == [settings.WORKER_METRICS_PORT]

    forgotten: list[int] = []
    monkeypatch.setattr(celery_module, "forget_worker_process", forgotten.append)
    celery_module._forget_worker_process(pid=123)
    celery_module._forget_worker_process(pid=None)  # without a pid nothing is forgotten
    assert forgotten == [123]


def test_every_beat_task_is_routed_or_default():
    conf = celery_module.celery_app.conf
    for entry in conf.beat_schedule.values():
        assert entry["task"] in conf.task_routes or conf.task_default_queue == celery_module.ANALYSIS_QUEUE


# ------------------------------------------------------------- task_dispatch


@pytest.fixture
def cooldown_reset():
    task_dispatch.reset_broker_cooldown()
    yield
    task_dispatch.reset_broker_cooldown()


def test_publish_helpers_call_apply_async_without_retry(monkeypatch):
    monkeypatch.undo()  # the conftest autouse fixture replaced _publish_* itself; the real ones are needed
    sent: list[tuple] = []
    for attr, name in (
        ("analyze_game_task", "analyze_game"), ("simulate_tournament_game_task", "simulate_tournament_game"),
        ("analyze_imported_game_task", "analyze_imported_game"),
    ):
        fake = SimpleNamespace(apply_async=lambda args=None, retry=None, _n=name: sent.append((_n, args, retry)))
        monkeypatch.setattr(task_dispatch, attr, fake)
    task_dispatch._publish_analysis(1)
    task_dispatch._publish_simulation(2)
    task_dispatch._publish_imported_analysis(3)
    assert sent == [("analyze_game", (1,), False), ("simulate_tournament_game", (2,), False),
                    ("analyze_imported_game", (3,), False)]


async def test_analysis_cooldown_skips_publish(monkeypatch, cooldown_reset):
    def broken(_id):
        raise ConnectionError("broker down")

    monkeypatch.setattr(task_dispatch, "_publish_analysis", broken)
    assert await task_dispatch.schedule_game_analysis(1) is False  # the failure triggered the pause
    monkeypatch.setattr(task_dispatch, "_publish_analysis", lambda _id: None)
    assert await task_dispatch.schedule_game_analysis(1) is False  # pause: nothing is published
    task_dispatch.reset_broker_cooldown()
    assert await task_dispatch.schedule_game_analysis(1) is True


@pytest.mark.parametrize(
    ("schedule", "publisher"),
    [
        (task_dispatch.schedule_tournament_simulations, "_publish_simulation"),
        (task_dispatch.schedule_imported_analyses, "_publish_imported_analysis"),
    ],
)
async def test_batch_schedulers_publish_and_cool_down(monkeypatch, cooldown_reset, schedule, publisher):
    published: list[int] = []
    monkeypatch.setattr(task_dispatch, publisher, published.append)
    assert await schedule([1, 2, 3]) == 3
    assert published == [1, 2, 3]

    def broken(_id):
        raise ConnectionError("down")

    monkeypatch.setattr(task_dispatch, publisher, broken)
    assert await schedule([4, 5]) == 0  # the first error triggers the pause
    assert await schedule([6]) == 0  # pause: nothing is published


@pytest.mark.parametrize(
    "background",
    [task_dispatch.schedule_tournament_simulations_in_background, task_dispatch.schedule_imported_analyses_in_background],
)
async def test_background_schedulers(monkeypatch, cooldown_reset, background):
    monkeypatch.setattr(task_dispatch, "_publish_simulation", lambda _id: None)
    monkeypatch.setattr(task_dispatch, "_publish_imported_analysis", lambda _id: None)
    assert background([]) is None
    task = background([1])
    assert task in task_dispatch._background_tasks
    assert await task == 1
    await asyncio.sleep(0)
    assert task not in task_dispatch._background_tasks


# -------------------------------------------------------------------- mailer


def test_render_falls_back_to_english_and_fills_params():
    subject, body = mailer.render("verify", "de", username="Ann", link="http://x", hours=24)
    assert subject == mailer.TEMPLATES["verify"]["en"][0]
    assert "Ann" in body and "http://x" in body and "24" in body
    assert mailer.render("reset", "uk", username="A", link="L", hours=1)[0] == mailer.TEMPLATES["reset"]["uk"][0]


async def test_send_without_smtp_host_only_logs(monkeypatch, caplog):
    monkeypatch.setattr(settings, "SMTP_HOST", "")
    called: list[object] = []
    monkeypatch.setattr(mailer, "_send_smtp", called.append)
    with caplog.at_level(logging.INFO):
        await mailer.send("a@b.c", "Subject", "Body")
    assert called == [] and "not sent" in caplog.text


async def _broker_down(*args):
    return False  # the letter goes directly (task 41.1): these tests check the direct SMTP path


async def test_send_builds_message_and_uses_smtp(monkeypatch):
    from src.services import task_dispatch

    monkeypatch.setattr(task_dispatch, "schedule_mail", _broker_down)
    monkeypatch.setattr(settings, "SMTP_HOST", "smtp.test")
    monkeypatch.setattr(settings, "MAIL_FROM", "noreply@test")
    sent: list = []
    monkeypatch.setattr(mailer, "_send_smtp", sent.append)
    await mailer.send("a@b.c", "Subj", "Body")
    assert sent[0]["To"] == "a@b.c" and sent[0]["From"] == "noreply@test" and sent[0]["Subject"] == "Subj"


@pytest.mark.parametrize("error", [OSError("net"), smtplib.SMTPException("smtp")])
async def test_send_swallows_transport_errors(monkeypatch, caplog, error):
    from src.services import task_dispatch

    monkeypatch.setattr(task_dispatch, "schedule_mail", _broker_down)
    monkeypatch.setattr(settings, "SMTP_HOST", "smtp.test")

    def fail(_message):
        raise error

    monkeypatch.setattr(mailer, "_send_smtp", fail)
    with caplog.at_level(logging.ERROR):
        await mailer.send("a@b.c", "S", "B")
    assert "failed" in caplog.text


class _FakeSMTP:
    instances: list[_FakeSMTP] = []

    def __init__(self, host, port, timeout):
        self.log: list[tuple] = [("connect", host, port, timeout)]
        _FakeSMTP.instances.append(self)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def starttls(self):
        self.log.append(("starttls",))

    def login(self, user, password):
        self.log.append(("login", user, password))

    def send_message(self, message):
        self.log.append(("send", message["To"]))


@pytest.mark.parametrize(("starttls", "user"), [(True, "u"), (False, "")])
def test_send_smtp_session_steps(monkeypatch, starttls, user):
    from email.message import EmailMessage

    _FakeSMTP.instances.clear()
    monkeypatch.setattr(mailer.smtplib, "SMTP", _FakeSMTP)
    monkeypatch.setattr(settings, "SMTP_HOST", "smtp.test")
    monkeypatch.setattr(settings, "SMTP_STARTTLS", starttls)
    monkeypatch.setattr(settings, "SMTP_USER", user)
    monkeypatch.setattr(settings, "SMTP_PASSWORD", "pw")
    message = EmailMessage()
    message["To"] = "a@b.c"
    mailer._send_smtp(message)
    steps = [entry[0] for entry in _FakeSMTP.instances[0].log]
    assert steps == ["connect", *(["starttls"] if starttls else []), *(["login"] if user else []), "send"]


# ---------------------------------------------------------------- rate_limit


def _request(headers: dict[str, str] | None = None, client: tuple[str, int] | None = ("1.2.3.4", 5)) -> Request:
    raw = [(k.lower().encode(), v.encode()) for k, v in (headers or {}).items()]
    return Request({"type": "http", "headers": raw, "client": client, "method": "GET", "path": "/"})


def test_identity_by_token_or_ip():
    token = create_user_token(SimpleNamespace(id=42, token_version=0))
    assert rate_limit.client_identity(_request({"Authorization": f"Bearer {token}"})) == "user:42"
    assert rate_limit.client_identity(_request({"Authorization": "Bearer broken"})) == "ip:1.2.3.4"
    assert rate_limit.client_identity(_request()) == "ip:1.2.3.4"
    assert rate_limit.client_ip(_request(client=None)) == "unknown"


class _BrokenRedis:
    def pipeline(self, transaction=True):
        from tests.test_password_argon2_and_guards import _DownPipeline

        return _DownPipeline()

    async def incr(self, *a, **k):
        raise ConnectionError("down")

    async def get(self, *a, **k):
        raise ConnectionError("down")

    async def expire(self, *a, **k):
        raise ConnectionError("down")


async def test_a_window_counter_always_carries_its_expiry():
    """Task 39.212: SET NX EX then INCR - a key expiring between the two calls was made again by the INCR with no
    expiry, a counter left in Redis for good. INCR and EXPIRE NX go in one MULTI: a counter without an expiry gets
    one, and later attempts never push the window's expiry out. On fakeredis, which runs the real commands."""
    import fakeredis.aioredis

    client = fakeredis.aioredis.FakeRedis(decode_responses=True)
    await client.set("ratelimit:s:ip:9:1", 3)                         # a counter that lost its expiry
    assert await rate_limit._count_in_window(client, "ratelimit:s:ip:9:1", 60) == 4
    assert 0 < await client.ttl("ratelimit:s:ip:9:1") <= 61
    await client.expire("ratelimit:s:ip:9:1", 30)
    await rate_limit._count_in_window(client, "ratelimit:s:ip:9:1", 60)
    assert await client.ttl("ratelimit:s:ip:9:1") <= 30                 # NX: the window's first expiry stays


async def test_a_give_back_after_the_window_expired_leaves_a_key_with_an_expiry(monkeypatch, freeze_rate_limit_window):
    """Review of task 39.212: _give_back did SET NX EX then DECR - the same race; a key expiring between the two was
    made again by the DECR at -1 with no expiry. It now steps the counter in the same MULTI as _count_in_window."""
    import fakeredis.aioredis

    class ExpiresRightAfterASet(fakeredis.aioredis.FakeRedis):
        async def set(self, name, *args, **kwargs):
            done = await super().set(name, *args, **kwargs)
            await self.delete(name)                                     # the window ends between two calls
            return done

    client = ExpiresRightAfterASet(decode_responses=True)
    monkeypatch.setattr(rate_limit.redis_module, "redis_client", client)
    async with rate_limit.FailedAttemptGuard("login_failures", "account:gb", 5, 900, "account_login_locked"):
        await client.flushall()                                         # the window's key expires meanwhile
    (key,) = await client.keys("ratelimit:*")
    assert await client.get(key) == "-1" and 0 < await client.ttl(key) <= 901


async def test_try_consume_counts_and_unlimited(freeze_rate_limit_window):
    assert await rate_limit.try_consume("s", "ip:1", 0, 60) is True  # limit<=0 means unlimited
    assert [await rate_limit.try_consume("s", "ip:1", 2, 60) for _ in range(3)] == [True, True, False]


async def test_rate_limiter_fails_open_when_redis_down(monkeypatch, freeze_rate_limit_window):
    monkeypatch.setattr(rate_limit.redis_module, "redis_client", _BrokenRedis())
    assert await rate_limit.try_consume("s", "ip:1", 1, 60) is True
    await rate_limit.record_attempt("s", "ip:1", 60)
    quota = rate_limit.DailyQuota("x", "RATE_LIMIT_WINDOW_S")
    monkeypatch.setattr(settings, "FREE_TIER_LIMITS", True)
    await quota.check(_request())


async def test_enforce_rate_limit_raises_429_with_retry_after(freeze_rate_limit_window):
    await rate_limit.enforce_rate_limit("e", "ip:1", 1, 60, "rate_limited")
    with pytest.raises(HTTPException) as caught:
        await rate_limit.enforce_rate_limit("e", "ip:1", 1, 60, "rate_limited")
    assert caught.value.status_code == 429 and "Retry-After" in caught.value.headers


async def test_account_attempt_guard_uses_the_failed_login_settings(freeze_rate_limit_window):
    guard = rate_limit.account_attempt_guard("account:someone", "too_many_password_attempts")
    assert (guard._scope, guard._limit, guard._window_s, guard._code) == (
        "login_failures", settings.RATE_LIMIT_LOGIN_FAILURES_PER_ACCOUNT, settings.RATE_LIMIT_LOGIN_FAILURES_WINDOW_S,
        "too_many_password_attempts")


async def test_daily_quota_off_then_on(monkeypatch, freeze_rate_limit_window):
    quota = rate_limit.DailyQuota("analysis", "RATE_LIMIT_WINDOW_S")
    request = _request()
    monkeypatch.setattr(settings, "FREE_TIER_LIMITS", False)
    assert quota.limit() == 0
    await quota.record(request)
    await quota.check(request)  # disabled: counts and forbids nothing

    monkeypatch.setattr(settings, "FREE_TIER_LIMITS", True)
    monkeypatch.setattr(settings, "RATE_LIMIT_WINDOW_S", 2)
    assert quota.limit() == 2
    await quota.check(request)
    await quota.record(request)
    await quota.record(request)
    with pytest.raises(HTTPException) as caught:
        await quota.check(request)
    assert caught.value.status_code == 429


async def test_rate_limit_dependency_uses_guest_limit_for_ip(monkeypatch, freeze_rate_limit_window):
    monkeypatch.setattr(settings, "RATE_LIMIT_WINDOW_S", 60)
    monkeypatch.setattr(settings, "FREE_TIER_LIMITS", False)
    dependency = rate_limit.rate_limit("dep", "RATE_LIMIT_POSITION_ANALYSIS", "RATE_LIMIT_POSITION_ANALYSIS_GUEST")
    guest_limit = int(settings.RATE_LIMIT_POSITION_ANALYSIS_GUEST)
    for _ in range(guest_limit):
        await dependency(_request())
    with pytest.raises(HTTPException):
        await dependency(_request())


# ---------------------------------------------------------------------- main


async def test_lifespan_starts_loop_and_closes_resources(monkeypatch):
    started = asyncio.Event()

    async def fake_loop(_manager):
        started.set()
        await asyncio.sleep(3600)

    closed: list[str] = []

    class FakeRedis:
        async def aclose(self):
            closed.append("redis")

    monkeypatch.setattr(main_module.state_manager, "check_timeouts_loop", fake_loop)
    monkeypatch.setattr(main_module.state_manager, "heartbeat_loop", lambda notifier=None: asyncio.sleep(3600))
    monkeypatch.setattr(main_module, "close_all_engine_pools", lambda: closed.append("engines"))
    monkeypatch.setattr(main_module.redis_module, "redis_client", FakeRedis())
    async with main_module.lifespan(main_module.app):
        await asyncio.wait_for(started.wait(), 1)
    assert closed == ["engines", "redis"]


@pytest.mark.parametrize(("environment", "owner", "warned"), [("production", True, True), ("production", False, False),
                                                              ("development", True, False)])
async def test_a_production_api_running_as_the_schema_owner_says_so_at_start(monkeypatch, caplog, environment, owner,
                                                                             warned):
    """Review 27.12 (39.204): nothing told the owner that the API ran with the right to alter and drop tables."""
    class FakeRedis:
        async def aclose(self):
            return None

    async def as_owner(bind=None):
        return owner

    monkeypatch.setattr(main_module.settings, "ENVIRONMENT", environment)
    monkeypatch.setattr(main_module, "connects_as_schema_owner", as_owner)
    monkeypatch.setattr(main_module.state_manager, "check_timeouts_loop", lambda _manager: asyncio.sleep(3600))
    monkeypatch.setattr(main_module.state_manager, "heartbeat_loop", lambda notifier=None: asyncio.sleep(3600))
    monkeypatch.setattr(main_module, "close_all_engine_pools", lambda: None)
    monkeypatch.setattr(main_module.redis_module, "redis_client", FakeRedis())
    async with main_module.lifespan(main_module.app):
        pass
    assert any("owner of the tables" in r.getMessage() for r in caplog.records) is warned


async def test_the_role_check_does_not_hold_the_start_when_the_database_hangs(monkeypatch):
    """Review of 39.204: a database that takes the connection but never answers held the start for asyncpg's minute."""
    import contextlib

    from src.db import session as session_module

    class Hanging:
        @contextlib.asynccontextmanager
        async def connect(self):
            await asyncio.sleep(3600)
            yield None

    monkeypatch.setattr(session_module, "OWNER_CHECK_TIMEOUT_S", 0.05)
    assert await asyncio.wait_for(session_module.connects_as_schema_owner(Hanging()), 2) is None


async def test_the_role_check_answers_none_when_the_database_cannot_tell():
    from sqlalchemy.ext.asyncio import create_async_engine

    from src.db.session import connects_as_schema_owner

    sqlite = create_async_engine("sqlite+aiosqlite://")       # no pg_tables: the start goes on without an answer
    assert await connects_as_schema_owner(sqlite) is None
    await sqlite.dispose()


async def test_lifespan_stops_the_timeout_loop_before_it_settles_the_follow_ups(monkeypatch):
    """
    Review of 39.105: the timeout pass starts game_over sends and rounds in the background, so it must stop before the
    follow-ups are awaited - a pass after the settle would start work nobody awaits before Redis closes.
    """
    started, steps = asyncio.Event(), []

    async def fake_loop(_manager):
        started.set()
        try:
            await asyncio.sleep(3600)
        finally:
            steps.append("loop stopped")

    async def settle():
        steps.append("follow-ups settled")

    class FakeRedis:
        async def aclose(self):
            return None

    monkeypatch.setattr(main_module.state_manager, "check_timeouts_loop", fake_loop)
    monkeypatch.setattr(main_module.state_manager, "heartbeat_loop", lambda notifier=None: asyncio.sleep(3600))
    monkeypatch.setattr(main_module.state_manager, "settle_followups", settle)
    monkeypatch.setattr(main_module, "close_all_engine_pools", lambda: None)
    monkeypatch.setattr(main_module.redis_module, "redis_client", FakeRedis())
    async with main_module.lifespan(main_module.app):
        await asyncio.wait_for(started.wait(), 1)
    assert steps == ["loop stopped", "follow-ups settled"]


async def test_game_analysis_background_task_is_tracked(cooldown_reset):
    task = task_dispatch.schedule_game_analysis_in_background(1)
    assert task in task_dispatch._background_tasks
    assert await task is True  # publishing is stubbed by the conftest fixture
    await asyncio.sleep(0)
    assert task not in task_dispatch._background_tasks


async def test_a_rate_limit_key_is_created_with_its_expiry_before_it_is_counted(monkeypatch, freeze_rate_limit_window):
    """Review 2, C-12: INCR then a separate EXPIRE left an eternal key when the connection dropped in between. Since
    task 39.212 both go in one MULTI: every key try_consume and record_attempt count carries the window's expiry (on
    fakeredis, which runs the real commands)."""
    import fakeredis.aioredis

    client = fakeredis.aioredis.FakeRedis(decode_responses=True)
    monkeypatch.setattr(rate_limit.redis_module, "redis_client", client)
    assert await rate_limit.try_consume("s", "ip:9", 5, 60) is True
    await rate_limit.record_attempt("s", "ip:9", 60)
    keys = await client.keys("ratelimit:*")
    ttls = [await client.ttl(key) for key in keys]
    assert ttls and all(0 < ttl <= 61 for ttl in ttls)


def test_the_local_fallback_keeps_its_memory_bounded_and_never_evicts_a_live_counter(monkeypatch):
    """Review 2, C-12, and its independent review: memory stays bounded under many identities, but no live counter is
    dropped (that would give a guessed account a fresh allowance) - a new identity is refused instead."""
    monkeypatch.setattr(rate_limit, "LOCAL_COUNTERS_PURGE_AT", 100)
    counters = rate_limit._LocalCounters()
    for _ in range(3):
        counters.incr("login_failures:victim", 600)  # the attacked account, counted first
    for n in range(1000):
        counters.incr(f"k{n}", 600)
    assert len(counters._counts) <= 100
    assert counters.get("login_failures:victim") == 3  # still counted
    assert counters.incr("new-identity", 600) > 10**6  # refused while full


def test_the_websocket_limits_count_in_the_process_per_scope_and_player_and_window(monkeypatch):
    """Task 40.7 (owner decision 02.01.2027): the WebSocket message limits never make a Redis round trip."""
    clock = [1_700_000_000.0]
    monkeypatch.setattr(rate_limit, "window_clock", lambda: clock[0])

    class NoRedis:
        def __getattr__(self, name):
            raise AssertionError(f"the WebSocket limit touched Redis: {name}")

    monkeypatch.setattr(rate_limit.redis_module, "redis_client", NoRedis())
    rate_limit._process.clear()
    assert [rate_limit.consume_in_process("ws:chat", "user:1", 2, 10) for _ in range(3)] == [True, True, False]
    assert rate_limit.consume_in_process("ws:chat", "user:2", 2, 10)        # another player has their own count
    assert rate_limit.consume_in_process("ws:moves", "user:1", 2, 10)       # another group too
    assert rate_limit.consume_in_process("ws:chat", "user:1", 0, 10)        # no limit
    clock[0] += 10                                                           # the next window
    assert rate_limit.consume_in_process("ws:chat", "user:1", 2, 10)


def test_the_websocket_counters_let_a_new_player_through_when_full_while_the_account_guard_refuses(monkeypatch):
    """The in-process WebSocket counters stay bounded, and a full process paces nobody new (the limit only paces honest
    players); the account-guard fallback keeps refusing (the test above)."""
    counters = rate_limit._LocalCounters(purge_at=50, when_full=1)
    for n in range(500):
        counters.incr(f"ratelimit:ws:moves:user:{n}:1", 600)
    assert len(counters._counts) <= 50
    assert counters.incr("ratelimit:ws:moves:user:new:1", 600) == 1


def test_a_full_counter_store_does_not_walk_every_key_again_before_one_expires(monkeypatch):
    """Review of task 40.7: while full of live counters, each new key's message re-ran the purge over every key."""
    now = [1_000.0]
    monkeypatch.setattr(rate_limit.time, "time", lambda: now[0])
    counters = rate_limit._LocalCounters(purge_at=50, when_full=1)
    for n in range(50):
        counters.incr(f"k{n}", 600)
    assert counters.incr("new-1", 600) == 1          # full of live counters: purged once, nothing freed
    kept = counters._counts
    assert counters.incr("new-2", 600) == 1
    assert counters._counts is kept                  # no second walk before the earliest counter expires
    now[0] += 602                                    # every counter has expired
    assert counters.incr("new-3", 600) == 1
    assert list(counters._counts) == ["new-3"]       # the purge ran and the new key is counted
