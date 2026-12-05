"""
Soak test of live play (task 40.2, launch gate G-3): two players play game after game over the real WebSocket for an
hour, through access-token expiry and refresh, a reconnect every few minutes and a server restart made by the caller -
no lost move, no logout, every game recorded exactly.

    # the stack is up (docker-compose.prod.yml, RATE_LIMIT_REGISTER_PER_IP raised as in CI)
    python -m scripts.loadtest.soak --base-url http://localhost:8080 --minutes 60 &
    sleep 1500; docker compose -f docker-compose.prod.yml restart api   # the restart, mid-hour
    wait   # exit code 0: no failure

What a real tab does, this client does: it registers and signs in with a password (a 15-minute access token and the
refresh cookie), refreshes the access token before it expires (and once more on a 401), opens the socket with a
one-time ticket, and on any fault resends the same move command (scripts/loadtest/chaos.py: make_move, resign). Every
RECONNECT_EVERY_S one player's connection is dropped on purpose. A failed refresh is a logout - the run fails. Each
game is resigned after --plies plies and its record must hold exactly the acknowledged moves.
"""

import argparse
import asyncio
import random
import secrets
import sys
import time
from collections import Counter
from collections.abc import Callable

import chess
import httpx

from scripts.loadtest.chaos import RETRY_PAUSE_S, Client, make_move, recorded_moves, resign

# Refresh the access token this long before its 15-minute lifetime ends (the client of the site does the same).
REFRESH_EVERY_S = 10 * 60
# A deliberate network drop of one player this often.
RECONNECT_EVERY_S = 3 * 60
# How long a refresh may keep retrying through a server restart before it counts as a logout.
REFRESH_DEADLINE_S = 120.0
REFRESH_COOKIE = "regence_refresh"


class Session:
    """A signed-in player: the access token and the refresh cookie, refreshed like the site's client does it."""

    def __init__(self, base_url: str, username: str, password: str, retries: Counter):
        self.base_url, self.username, self.password, self.retries = base_url, username, password, retries
        self.token = ""
        self.cookie = ""
        self.refreshed_at = 0.0

    def _take_cookie(self, res: httpx.Response) -> None:
        # The cookie is Secure in production; over plain http it is carried by hand, like a browser on localhost.
        cookie = res.cookies.get(REFRESH_COOKIE)
        if cookie:
            self.cookie = cookie

    async def sign_up(self, http: httpx.AsyncClient) -> None:
        res = await http.post(f"{self.base_url}/api/v1/auth/register", json={
            "username": self.username, "password": self.password, "accept_terms": True})
        res.raise_for_status()
        res = await http.post(f"{self.base_url}/api/v1/auth/login",
                              data={"username": self.username, "password": self.password})
        res.raise_for_status()
        self.token = res.json()["access_token"]
        self._take_cookie(res)
        self.refreshed_at = time.monotonic()

    async def refresh(self, http: httpx.AsyncClient) -> None:
        """A new access token from the refresh cookie, retried through a restart; a refusal is a logout."""
        deadline = time.monotonic() + REFRESH_DEADLINE_S
        while True:
            try:
                res = await http.post(f"{self.base_url}/api/v1/auth/refresh",
                                      headers={"Cookie": f"{REFRESH_COOKIE}={self.cookie}"})
                if res.status_code == 401:
                    raise RuntimeError(f"{self.username} logged out: the refresh was refused")
                res.raise_for_status()
                self.token = res.json()["access_token"]
                self._take_cookie(res)
                self.refreshed_at = time.monotonic()
                self.retries["token refreshed"] += 1
                return
            except httpx.HTTPError as exc:
                self.retries[f"refresh: {type(exc).__name__}"] += 1
                if time.monotonic() > deadline:
                    raise
                await asyncio.sleep(RETRY_PAUSE_S)

    async def keep_fresh(self, http: httpx.AsyncClient) -> None:
        if time.monotonic() - self.refreshed_at > REFRESH_EVERY_S:
            await self.refresh(http)


class SessionClient(Client):
    """A chaos Client whose ticket request uses the session's current access token (refreshed on a 401)."""

    def __init__(self, session: Session, base_url: str, ws_url: str, retries: Counter):
        super().__init__({"token": session.token}, base_url, ws_url, retries)
        self.session = session

    async def connect(self, http: httpx.AsyncClient) -> None:
        await self.session.keep_fresh(http)
        self.info["token"] = self.session.token
        probe = await _ticket_status(http, self.base_url, self.session.token)
        if probe == 401:  # expired between refreshes (a long restart): refresh once, as the site's client does
            await self.session.refresh(http)
            self.info["token"] = self.session.token
        await super().connect(http)


async def _ticket_status(http: httpx.AsyncClient, base_url: str, token: str) -> int | None:
    try:
        res = await http.post(f"{base_url}/api/v1/auth/ws-ticket", headers={"Authorization": f"Bearer {token}"})
        return res.status_code
    except httpx.HTTPError:
        return None


async def one_game(white_c: SessionClient, black_c: SessionClient, http: httpx.AsyncClient, args: argparse.Namespace,
                   rng: random.Random, retries: Counter, drop_due: Callable[[], bool]) -> str | None:
    """One game: the invitation, --plies moves through faults, White resigns, the record is checked."""
    for client in (white_c, black_c):
        if not client.open:
            await client.connect(http)
    await white_c.send({"action": "create_invite", "base_time_ms": 3_600_000, "increment_ms": 0,
                        "color_pref": "white", "rated": False})
    invite = await white_c.wait_for(lambda e: e.get("event") == "invite_created", args.timeout)
    await black_c.send({"action": "accept_invite", "code": invite["code"]})
    start = await white_c.wait_for(lambda e: e.get("event") == "match_found", args.timeout)
    game_id = int(start["game_id"])
    board, version, acked = chess.Board(), int(start.get("state_version", 0)), []
    for _ in range(args.plies):
        if board.is_game_over():
            break
        mover = white_c if board.turn == chess.WHITE else black_c
        if drop_due():
            retries["deliberate drop"] += 1
            await rng.choice((white_c, black_c)).drop()
        for client in (white_c, black_c):
            await client.session.keep_fresh(http)
        await asyncio.sleep(rng.uniform(args.think_min, args.think_max))
        move = rng.choice(list(board.legal_moves))
        version = await make_move(mover, http, game_id, board, move, version, args.timeout)
        board.push(move)
        acked.append(move.uci())
    if not board.is_game_over():
        await resign(white_c, black_c, http, game_id, args.timeout)
    moves, result = await recorded_moves(http, args.base_url, game_id)
    if moves != acked:
        return f"game {game_id}: record has {len(moves)} moves, {len(acked)} were acknowledged"
    print(f"game {game_id}: {len(acked)} plies, result {result} - ok", flush=True)
    return None


async def run(args: argparse.Namespace) -> int:
    retries: Counter = Counter()
    rng = random.Random(args.seed)
    suffix = secrets.token_hex(3)
    password = secrets.token_urlsafe(12)
    failures: list[str] = []
    games = 0
    async with httpx.AsyncClient(timeout=args.timeout) as http:
        white_s = Session(args.base_url, f"soak_w_{suffix}", password, retries)
        black_s = Session(args.base_url, f"soak_b_{suffix}", password, retries)
        await white_s.sign_up(http)
        await black_s.sign_up(http)
        white_c = SessionClient(white_s, args.base_url, args.ws_url, retries)
        black_c = SessionClient(black_s, args.base_url, args.ws_url, retries)
        end = time.monotonic() + args.minutes * 60
        next_drop = [time.monotonic() + RECONNECT_EVERY_S]

        def drop_due() -> bool:
            if time.monotonic() < next_drop[0]:
                return False
            next_drop[0] = time.monotonic() + RECONNECT_EVERY_S
            return True

        try:
            while time.monotonic() < end:
                failure = await one_game(white_c, black_c, http, args, rng, retries, drop_due)
                games += 1
                if failure:
                    failures.append(failure)
                    break
        except Exception as exc:  # the report names it; the run fails
            failures.append(f"after {games} games: {type(exc).__name__}: {str(exc)[:200]}")
        finally:
            await white_c.close()
            await black_c.close()
    print(f"\n=== soak: {args.minutes} min via {args.base_url}: {games} games ===")
    for kind, count in retries.most_common():
        print(f"  {count:5d}  {kind}")
    for failure in failures:
        print(f"FAILED  {failure}")
    print("result: " + ("passed" if not failures and games else "failed"))
    return 0 if not failures and games else 1


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--base-url", default="http://localhost:8080")
    parser.add_argument("--ws-url", help="default - base-url with the ws/wss scheme")
    parser.add_argument("--minutes", type=float, default=60.0, help="how long to play")
    parser.add_argument("--plies", type=int, default=120, help="plies of each game before White resigns")
    parser.add_argument("--think-min", type=float, default=2.0, help="min. pause before a move, s")
    parser.add_argument("--think-max", type=float, default=6.0, help="max. pause before a move, s")
    parser.add_argument("--timeout", type=float, default=10.0, help="wait for one server answer, s")
    parser.add_argument("--seed", type=int, default=1)
    args = parser.parse_args()
    args.ws_url = args.ws_url or args.base_url.replace("https://", "wss://").replace("http://", "ws://")
    sys.exit(asyncio.run(run(args)))


if __name__ == "__main__":
    main()
