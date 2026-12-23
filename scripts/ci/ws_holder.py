"""
A player's WebSocket held open through nginx for scripts/ci/redeploy_gap.sh (task 39.113): an open WebSocket is what
keeps an nginx worker alive on a graceful stop, so an update measured without one hides the wait for it. It registers a
throwaway player at BASE_URL (the stack's web service), then keeps the matchmaking socket open, reconnecting with a new
ticket whenever the server closes it - the old API stopping, then the old web. Every open is printed as a line "open",
which the check reads to know a socket was held. Every reopen after a close is printed as "gap <ms> <code>" (task 39.131):
how long that close left the player without a socket, from the close to the next open, and the close's code - 1012 from
the API's own stop, "none" when the connection dropped without a close frame (nginx stopping). After 1012 it waits as
long as the site's client waits at the latest (frontend/src/services/gameSocket.ts RESTART_RECONNECT_TO_MS), so the rest
of the gap is the new API's.
Runs in a container of the backend image (httpx and websockets).
"""

import asyncio
import secrets
import sys
import time

import httpx
import websockets

BASE_URL = sys.argv[1] if len(sys.argv) > 1 else "http://web"
RECONNECT_PAUSE_S = 0.5
# The API's close at its stop (src/services/connection_manager.py WS_CLOSE_SERVICE_RESTART) and the client's longest
# pause after it (frontend/src/services/gameSocket.ts RESTART_RECONNECT_TO_MS).
RESTART_CLOSE = 1012
RESTART_RECONNECT_S = 0.6


async def token(http: httpx.AsyncClient) -> str:
    """A new player's access token."""
    name, password = f"hold_{secrets.token_hex(4)}", secrets.token_urlsafe(12)
    registered = await http.post("/api/v1/auth/register",
                                 json={"username": name, "password": password, "accept_terms": True})
    registered.raise_for_status()
    login = await http.post("/api/v1/auth/login", data={"username": name, "password": password})
    login.raise_for_status()
    return str(login.json()["access_token"])


async def hold() -> None:
    """Keeps one socket open for ever, reconnecting after every close or failed attempt, and prints each close's gap."""
    ws_base = BASE_URL.replace("http", "ws", 1)
    closed_at: float | None = None      # when the last open socket closed (monotonic, s); None before the first open
    code: int | None = None             # that close's code; None - no close frame came
    async with httpx.AsyncClient(base_url=BASE_URL, timeout=10) as http:
        access = await token(http)
        while True:
            pause = RECONNECT_PAUSE_S
            try:
                ticket = await http.post("/api/v1/auth/ws-ticket", headers={"Authorization": f"Bearer {access}"})
                ticket.raise_for_status()
                async with websockets.connect(f"{ws_base}/api/v1/ws/matchmaking?ticket={ticket.json()['ticket']}",
                                              open_timeout=10) as socket:
                    if closed_at is not None:
                        print(f"gap {round((time.monotonic() - closed_at) * 1000)} {code or 'none'}", flush=True)
                    print("open", flush=True)
                    try:
                        async for _ in socket:
                            pass
                        code = socket.close_code
                    except websockets.ConnectionClosedError as exc:
                        code = exc.rcvd.code if exc.rcvd else None
                    closed_at = time.monotonic()
                    pause = RESTART_RECONNECT_S if code == RESTART_CLOSE else RECONNECT_PAUSE_S
            except (OSError, httpx.HTTPError, websockets.WebSocketException) as exc:
                print(f"closed: {exc!r}", flush=True)
            await asyncio.sleep(pause)


if __name__ == "__main__":
    asyncio.run(hold())
