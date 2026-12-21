"""
A player's WebSocket held open through nginx for scripts/ci/redeploy_gap.sh (task 39.113): an open WebSocket is what
keeps an nginx worker alive on a graceful stop, so an update measured without one hides the wait for it. It registers a
throwaway player at BASE_URL (the stack's web service), then keeps the matchmaking socket open, reconnecting with a new
ticket whenever the server closes it - the old API stopping, then the old web. Every open is printed as a line "open",
which the check reads to know a socket was held. Runs in a container of the backend image (httpx and websockets).
"""

import asyncio
import secrets
import sys

import httpx
import websockets

BASE_URL = sys.argv[1] if len(sys.argv) > 1 else "http://web"
RECONNECT_PAUSE_S = 0.5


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
    """Keeps one socket open for ever, reconnecting after every close or failed attempt."""
    ws_base = BASE_URL.replace("http", "ws", 1)
    async with httpx.AsyncClient(base_url=BASE_URL, timeout=10) as http:
        access = await token(http)
        while True:
            try:
                ticket = await http.post("/api/v1/auth/ws-ticket", headers={"Authorization": f"Bearer {access}"})
                ticket.raise_for_status()
                async with websockets.connect(f"{ws_base}/api/v1/ws/matchmaking?ticket={ticket.json()['ticket']}",
                                              open_timeout=10) as socket:
                    print("open", flush=True)
                    async for _ in socket:
                        pass
            except (OSError, httpx.HTTPError, websockets.WebSocketException) as exc:
                print(f"closed: {exc!r}", flush=True)
            await asyncio.sleep(RECONNECT_PAUSE_S)


if __name__ == "__main__":
    asyncio.run(hold())
