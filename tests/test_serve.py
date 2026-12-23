"""
The API launcher (src/serve.py, task 39.138): its supervisor lets go of the listening socket the moment it is told to
stop, so an API that is shutting down refuses new connections at once - nginx then sends them to the other API - instead
of leaving them queued and unanswered until its last process has exited. The second test runs a real uvicorn with two
processes and a shutdown that takes seconds, as the API's does.
"""

import os
import signal
import socket
import subprocess
import sys
import time
from pathlib import Path

import pytest
import uvicorn
from uvicorn.config import STARTUP_FAILURE
from uvicorn.supervisors.multiprocess import SIGNALS

from src import serve as serve_module
from src.serve import APP, UVICORN_SETTINGS, ReleasingSupervisor

ROOT = Path(__file__).resolve().parents[1]

# How long the test app's shutdown takes, s: the API's own takes two to three (the graceful wait and the lifespan's
# settles), and a connection must be refused well within it, while the old process still runs.
SLOW_SHUTDOWN_S = 3
# An ASGI app with that shutdown, the smallest that uvicorn serves.
SLOW_SHUTDOWN_APP = f'''
import asyncio


async def app(scope, receive, send):
    if scope["type"] == "lifespan":
        while True:
            message = await receive()
            if message["type"] == "lifespan.startup":
                await send({{"type": "lifespan.startup.complete"}})
            elif message["type"] == "lifespan.shutdown":
                await asyncio.sleep({SLOW_SHUTDOWN_S})
                await send({{"type": "lifespan.shutdown.complete"}})
                return
    else:
        await send({{"type": "http.response.start", "status": 200, "headers": []}})
        await send({{"type": "http.response.body", "body": b"ok"}})
'''
# A connection that is accepted but gets no answer within this long, s, is the defect: it waits for the process to end.
ANSWER_WAIT_S = 1.0


@pytest.mark.parametrize("handler", ["handle_term", "handle_int"])
def test_the_supervisor_lets_go_of_its_socket_when_told_to_stop(handler):
    saved = {sig: signal.getsignal(sig) for sig in SIGNALS}
    listener = socket.socket()
    try:
        supervisor = ReleasingSupervisor(uvicorn.Config(APP, workers=2, log_config=None), sockets=[listener])
        getattr(supervisor, handler)()
        assert listener.fileno() == -1, "the supervisor still holds the listening socket"
        assert supervisor.should_exit.is_set()
    finally:
        listener.close()
        for sig, previous in saved.items():
            signal.signal(sig, previous)


def test_the_launcher_keeps_the_settings_the_image_served_with():
    # The values the uvicorn command of the Dockerfile carried until task 39.138 (the reasons are in src/serve.py).
    assert UVICORN_SETTINGS == {
        "host": "0.0.0.0", "port": 8000, "proxy_headers": True, "ws_max_size": 16384, "ws_ping_interval": 15.0,
        "ws_ping_timeout": 20.0, "timeout_graceful_shutdown": 10, "timeout_keep_alive": 75,
    }


class _FakeServer:
    """uvicorn.Server for the launcher's one-process path: records the run, and how it ends."""
    runs: list[int] = []
    started = False
    interrupt = False

    def __init__(self, config):
        self.config = config

    def run(self):
        _FakeServer.runs.append(self.config.workers)
        if _FakeServer.interrupt:
            raise KeyboardInterrupt


@pytest.fixture
def fake_server(monkeypatch):
    monkeypatch.setattr(_FakeServer, "runs", [])
    monkeypatch.setattr(serve_module.uvicorn, "Server", _FakeServer)
    monkeypatch.setattr(serve_module.uvicorn.Config, "load_app", lambda self: None)
    return _FakeServer


@pytest.fixture
def supervised(monkeypatch):
    """What the launcher's several-process path did: the supervisor's worker count and sockets, then its run."""
    calls: list = []
    monkeypatch.setattr(serve_module.uvicorn.Config, "bind_socket", lambda self: "the socket")
    monkeypatch.setattr(ReleasingSupervisor, "__init__",
                        lambda self, config, sockets: calls.append((config.workers, sockets)))
    monkeypatch.setattr(ReleasingSupervisor, "run", lambda self: calls.append("run"))
    return calls


def test_one_process_is_served_as_uvicorn_would_and_a_failed_start_exits_with_its_code(fake_server):
    with pytest.raises(SystemExit) as stop:
        serve_module.serve(workers=1, log_config=None)
    assert stop.value.code == STARTUP_FAILURE and fake_server.runs == [1]


def test_ctrl_c_ends_one_process_quietly_as_the_cli_does(fake_server, monkeypatch):
    monkeypatch.setattr(_FakeServer, "interrupt", True)
    monkeypatch.setattr(_FakeServer, "started", True)
    serve_module.serve(workers=1, log_config=None)
    assert fake_server.runs == [1]


def test_several_processes_run_under_the_releasing_supervisor(supervised):
    serve_module.serve(workers=2, log_config=None)
    assert supervised == [(2, ["the socket"]), "run"]


def test_the_number_of_processes_comes_from_web_concurrency(supervised, fake_server, monkeypatch):
    """The image sets no worker count: the server's WEB_CONCURRENCY decides, as it did for the uvicorn command."""
    monkeypatch.setenv("WEB_CONCURRENCY", "2")
    serve_module.serve(log_config=None)
    assert supervised == [(2, ["the socket"]), "run"] and fake_server.runs == []
    monkeypatch.delenv("WEB_CONCURRENCY")
    with pytest.raises(SystemExit):
        serve_module.serve(log_config=None)
    assert fake_server.runs == [1]


def _free_port() -> int:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


def _ask(port: int) -> str:
    """
    One request to the server: "answered", "refused", "reset" (dropped within ANSWER_WAIT_S - the moment the last
    listener closes drops what the kernel had just queued), or "hung" (accepted and left without an answer).
    """
    try:
        conn = socket.create_connection(("127.0.0.1", port), timeout=ANSWER_WAIT_S)
    except ConnectionRefusedError:
        return "refused"
    with conn:
        try:
            conn.sendall(b"GET / HTTP/1.1\r\nHost: test\r\n\r\n")
            return "answered" if conn.recv(16).startswith(b"HTTP/1.1 200") else "hung"
        except ConnectionResetError:
            return "reset"
        except TimeoutError:
            return "hung"


@pytest.mark.serial  # it measures how soon a refusal comes: beside parallel workers a slow runner would blur that
@pytest.mark.skipif(sys.platform == "win32", reason="SIGTERM ends a process at once on Windows")
def test_a_stopping_api_refuses_new_connections_instead_of_leaving_them_hanging(tmp_path):
    (tmp_path / "slow_shutdown_app.py").write_text(SLOW_SHUTDOWN_APP, encoding="utf-8")
    port = _free_port()
    launch = (f"from src.serve import serve; "
              f"serve('slow_shutdown_app:app', host='127.0.0.1', port={port}, workers=2, log_config=None)")
    env = {**os.environ, "PYTHONPATH": os.pathsep.join([str(tmp_path), str(ROOT)])}
    log = tmp_path / "server.log"
    with log.open("wb") as output:
        server = subprocess.Popen([sys.executable, "-c", launch], cwd=ROOT, env=env,
                                  stdout=output, stderr=subprocess.STDOUT)
    try:
        deadline = time.monotonic() + 30
        while _ask(port) != "answered":
            assert time.monotonic() < deadline and server.poll() is None, f"the server did not start: {log.read_text()}"
            time.sleep(0.1)

        server.send_signal(signal.SIGTERM)
        stopped_at = time.monotonic()
        outcomes = []
        while server.poll() is None and (not outcomes or outcomes[-1] != "refused"):
            outcomes.append(_ask(port))
            time.sleep(0.05)
        assert "hung" not in outcomes, f"a connection waited for the stopping server: {outcomes}"
        assert outcomes and outcomes[-1] == "refused", f"no connection was refused before the server ended: {outcomes}"
        assert time.monotonic() - stopped_at < SLOW_SHUTDOWN_S, "refused only once the shutdown was over"
    finally:
        server.kill()
        server.wait()
