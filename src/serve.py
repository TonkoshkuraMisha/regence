"""
The API process launcher, the image's command (Dockerfile CMD, task 39.138): uvicorn with the settings of
UVICORN_SETTINGS and WEB_CONCURRENCY processes (uvicorn reads the variable itself), whose supervisor lets go of the
listening socket the moment it is told to stop.

Why its own supervisor. uvicorn's keeps its copy of the socket until its last process has exited: the graceful shutdown
(open requests, then the lifespan's settles in src/main.py) takes two to three seconds. Meanwhile the kernel still
completes every new connection to the port and queues it, and no process accepts it. During an update nginx's requests to
the old API therefore hung until that API ended and were then reset: a game socket coming back after the old API's close
1012 lost those seconds from a player's clock, and a ticket POST, which nginx does not send twice, failed with 502 (CI's
production stack check, scripts/ci/redeploy_gap.sh, measured 2.1 s for one socket). This supervisor releases the socket
when it takes the SIGTERM - it reads its signals twice a second and stops its processes in the same moment, so nothing in
flight is cut - and from then on a connection is refused at once: nginx passes the request to the new API
(proxy_next_upstream error) and leaves the old one out (max_fails). One process needs none of this: its server closes its
only listener first thing on SIGTERM.

The uvicorn CLI's UVICORN_* environment variables do not apply here (none is set in compose or .env): a setting goes into
UVICORN_SETTINGS. Development runs `uvicorn --reload` (WORKFLOW.md), not this launcher.
"""

from typing import Any

import uvicorn
from uvicorn.config import STARTUP_FAILURE
from uvicorn.supervisors.multiprocess import Multiprocess

# The ASGI application the image serves.
APP = "src.main:app"

# The settings the image serves the API with.
# * proxy_headers: the client's address comes from nginx's X-Forwarded-For (otherwise per-IP limits would be shared by all
#   users).
# * ws_max_size: a WebSocket frame larger than 16 KB is dropped before it reaches the app.
# * ws_ping_interval / ws_ping_timeout: a protocol ping every 15 s, no pong within 20 s closes the socket, so a half-open
#   connection (a laptop lid closed, a dropped Wi-Fi) is noticed and the abandonment timer starts (task 35.8).
# * timeout_graceful_shutdown: on SIGTERM open requests get 10 s to finish; then the sockets close with 1012 and the
#   clients reconnect to the new process (task 35.10). The compose stop_grace_period is longer than this.
# * timeout_keep_alive: an idle keep-alive connection from nginx stays open 75 s, longer than nginx keeps it (upstream
#   keepalive_timeout 30s in frontend/nginx.conf). The side that closes an idle connection must be nginx: with uvicorn's
#   default 5 s nginx reused connections uvicorn was closing, and a POST got a 502 (task 39.75).
UVICORN_SETTINGS: dict[str, Any] = {
    "host": "0.0.0.0",
    "port": 8000,
    "proxy_headers": True,
    "ws_max_size": 16384,
    "ws_ping_interval": 15.0,
    "ws_ping_timeout": 20.0,
    "timeout_graceful_shutdown": 10,
    "timeout_keep_alive": 75,
}


class ReleasingSupervisor(Multiprocess):
    """uvicorn's process supervisor that closes its copy of the listening socket as soon as it is told to stop."""

    def release_sockets(self) -> None:
        """Closes the supervisor's copies of the listening sockets: once the processes close theirs, the port refuses."""
        for sock in self.sockets:
            sock.close()

    def handle_term(self) -> None:
        """SIGTERM (docker stop): release the socket first, then stop the processes as uvicorn does."""
        self.release_sockets()
        super().handle_term()

    def handle_int(self) -> None:
        """SIGINT (Ctrl+C in a terminal): the same as SIGTERM."""
        self.release_sockets()
        super().handle_int()


def serve(app: str = APP, **overrides: Any) -> None:
    """
    Runs the API the way the image does: more than one process under ReleasingSupervisor, one process as `uvicorn` would
    (a server that never started exits with uvicorn's STARTUP_FAILURE code). overrides replace UVICORN_SETTINGS entries.
    """
    config = uvicorn.Config(app, **{**UVICORN_SETTINGS, **overrides})
    if config.workers > 1:
        ReleasingSupervisor(config, sockets=[config.bind_socket()]).run()
        return
    config.load_app()
    server = uvicorn.Server(config)
    try:
        server.run()
    except KeyboardInterrupt:
        pass  # Ctrl+C: uvicorn raises the signal again after its shutdown, and the CLI ends quietly then, as this does
    if not server.started:
        raise SystemExit(STARTUP_FAILURE)


if __name__ == "__main__":
    serve()
