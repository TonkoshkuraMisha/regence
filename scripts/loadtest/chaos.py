"""
Chaos test of live games (task 40.3, launch gate G-4): games keep going, or end correctly, through a Redis crash, a
PostgreSQL restart and dropped client connections - and no acknowledged move is lost.

    # the stack is up (docker-compose.prod.yml); players and tokens as for the load test
    docker compose -f docker-compose.prod.yml exec -T api python -m scripts.loadtest.seed_users --count 12 > tokens.json
    python scripts/loadtest/chaos.py --base-url http://localhost:8080 --tokens tokens.json --games 6 &
    sleep 20; docker compose -f docker-compose.prod.yml kill redis; docker compose -f docker-compose.prod.yml start redis
    sleep 20; docker compose -f docker-compose.prod.yml restart db
    wait   # exit code 0: every game finished and its record holds exactly the acknowledged moves

The faults are made by the caller (the nightly workflow), this script plays through them like a patient client:
- every move carries a command_id; on an error, a timeout or a closed socket the client reconnects (a new ticket) and
  sends the SAME command again - the server applies a command once (a repeat gets move_ack), so a retry never makes a
  second move;
- a refusal with the position (version_mismatch, ply_mismatch) whose position already has our move counts as applied;
- each game drops one player's connection on purpose mid-game (a network drop) and goes on after reconnecting;
- after the plies White resigns, and the game record (GET /profile/games/{id}/pgn, written by finish_game, retried
  while the reconciliation catches up after a database restart) must hold exactly the moves the server acknowledged,
  with the result 0-1.
Exit code 0 only if every game passed; the report lists each game's outcome and every retry by reason.
"""

import argparse
import asyncio
import io
import json
import random
import sys
import time
import uuid
from collections import Counter

import chess
import chess.pgn
import httpx
import websockets

# How long one action (a move, a resignation, a reconnect) may keep retrying through a fault before the game fails.
ACTION_DEADLINE_S = 120.0
# Pause between retries of one action while the server is recovering.
RETRY_PAUSE_S = 1.0
# How long a game's record may take to appear after the resignation (the reconciliation retries a failed finish).
RECORD_DEADLINE_S = 180.0
# Refusals that carry the authoritative position: our move may already be in it.
POSITION_REFUSALS = {"version_mismatch", "ply_mismatch", "not_your_turn"}


class Client:
    """One player's WebSocket connection that reconnects on demand; events go to a local queue."""

    def __init__(self, info: dict, base_url: str, ws_url: str, retries: Counter):
        self.info, self.base_url, self.ws_url, self.retries = info, base_url, ws_url, retries
        self.ws: websockets.ClientConnection | None = None
        self.inbox: asyncio.Queue[dict] = asyncio.Queue()
        self._reader: asyncio.Task | None = None

    @property
    def open(self) -> bool:
        return self.ws is not None and self.ws.state is websockets.protocol.State.OPEN

    async def connect(self, http: httpx.AsyncClient) -> None:
        """Connects (or reconnects) with a fresh one-time ticket, retrying while the server recovers."""
        deadline = time.monotonic() + ACTION_DEADLINE_S
        while True:
            try:
                res = await http.post(f"{self.base_url}/api/v1/auth/ws-ticket",
                                      headers={"Authorization": f"Bearer {self.info['token']}"})
                res.raise_for_status()
                self.ws = await websockets.connect(
                    f"{self.ws_url}/api/v1/ws/matchmaking?ticket={res.json()['ticket']}", open_timeout=20)
                self._reader = asyncio.create_task(self._read())
                return
            except (httpx.HTTPError, OSError, websockets.WebSocketException) as exc:
                self.retries[f"connect: {type(exc).__name__}"] += 1
                if time.monotonic() > deadline:
                    raise
                await asyncio.sleep(RETRY_PAUSE_S)

    async def _read(self) -> None:
        assert self.ws is not None
        try:
            async for raw in self.ws:
                await self.inbox.put(json.loads(raw))
        except websockets.ConnectionClosed:
            pass

    async def drop(self) -> None:
        """A network drop: the TCP connection goes away without a closing handshake."""
        if self.ws is not None:
            self.ws.transport.abort()
        if self._reader is not None:
            await asyncio.gather(self._reader, return_exceptions=True)

    async def send(self, payload: dict) -> None:
        """Sends one action after dropping events left from earlier attempts (a late answer must not be misread)."""
        assert self.ws is not None
        while not self.inbox.empty():
            self.inbox.get_nowait()
        await self.ws.send(json.dumps(payload))

    async def wait_for(self, predicate, within_s: float) -> dict:
        async with asyncio.timeout(within_s):
            while True:
                event = await self.inbox.get()
                if predicate(event):
                    return event

    async def close(self) -> None:
        if self.ws is not None:
            await self.ws.close()
        if self._reader is not None:
            await asyncio.gather(self._reader, return_exceptions=True)


async def make_move(mover: Client, http: httpx.AsyncClient, game_id: int, board: chess.Board, move: chess.Move,
                    version: int, answer_s: float) -> int:
    """Plays one move through faults: the same command until the server confirms it; returns the new state version."""
    command_id = uuid.uuid4().hex
    after = board.copy()
    after.push(move)
    deadline = time.monotonic() + ACTION_DEADLINE_S
    while True:
        try:
            if not mover.open:
                await mover.connect(http)
            await mover.send({"action": "make_move", "game_id": game_id, "move": move.uci(), "command_id": command_id,
                              "state_version": version, "time_taken_ms": 500})
            answer = await mover.wait_for(
                lambda e: e.get("command_id") == command_id and e.get("event") in ("move_made", "move_ack")
                or e.get("event") == "error", answer_s)
            if answer.get("event") in ("move_made", "move_ack"):
                return int(answer["state_version"])
            reason = answer.get("reason") or answer.get("code")
            if reason in POSITION_REFUSALS and answer.get("fen") == after.fen():
                return int(answer["state_version"])  # applied before a reconnect: the server's position has it
            if reason in POSITION_REFUSALS or reason == "illegal_move":
                raise RuntimeError(f"move {move.uci()} refused: {reason}, server fen {answer.get('fen')}")
            mover.retries[f"move error: {reason}"] += 1
        except (TimeoutError, websockets.ConnectionClosed, OSError) as exc:
            mover.retries[f"move: {type(exc).__name__}"] += 1
            await mover.drop()
        if time.monotonic() > deadline:
            raise TimeoutError(f"move {move.uci()} not confirmed in {ACTION_DEADLINE_S} s")
        await asyncio.sleep(RETRY_PAUSE_S)


async def resign(white: Client, black: Client, http: httpx.AsyncClient, game_id: int, answer_s: float) -> None:
    """White resigns, retrying through faults until a game_over reaches either side or the game is no longer live."""
    deadline = time.monotonic() + ACTION_DEADLINE_S
    while True:
        try:
            for client in (white, black):
                if not client.open:
                    await client.connect(http)
            await white.send({"action": "resign", "game_id": game_id})
            answer = await white.wait_for(lambda e: e.get("event") in ("game_over", "error"), answer_s)
            if answer.get("event") == "game_over" or answer.get("code") in ("game_not_in_progress", "not_a_player"):
                return
            white.retries[f"resign error: {answer.get('code') or answer.get('reason')}"] += 1
        except (TimeoutError, websockets.ConnectionClosed, OSError) as exc:
            white.retries[f"resign: {type(exc).__name__}"] += 1
            await white.drop()
        if time.monotonic() > deadline:
            raise TimeoutError("resignation not confirmed")
        await asyncio.sleep(RETRY_PAUSE_S)


async def recorded_moves(http: httpx.AsyncClient, base_url: str, game_id: int) -> tuple[list[str], str]:
    """The game's record once finish_game has written it: its moves (UCI) and result."""
    deadline = time.monotonic() + RECORD_DEADLINE_S
    while True:
        try:
            res = await http.get(f"{base_url}/api/v1/profile/games/{game_id}/pgn")
            if res.status_code == 200:
                game = chess.pgn.read_game(io.StringIO(res.text))
                if game is not None and game.headers.get("Result", "*") != "*":
                    return [m.uci() for m in game.mainline_moves()], game.headers["Result"]
        except httpx.HTTPError:
            pass
        if time.monotonic() > deadline:
            raise TimeoutError("the game record did not appear")
        await asyncio.sleep(2.0)


async def play(index: int, white_info: dict, black_info: dict, args: argparse.Namespace, http: httpx.AsyncClient,
               retries: Counter) -> str | None:
    """One game through the faults; None if it passed, otherwise what went wrong."""
    rng = random.Random(args.seed + index)
    creator = Client(white_info, args.base_url, args.ws_url, retries)
    acceptor = Client(black_info, args.base_url, args.ws_url, retries)
    stage = "start"
    try:
        await creator.connect(http)
        await acceptor.connect(http)
        await creator.send({"action": "create_invite", "base_time_ms": 1_800_000, "increment_ms": 0,
                            "color_pref": "white", "rated": False})
        invite = await creator.wait_for(lambda e: e.get("event") == "invite_created", args.timeout)
        await acceptor.send({"action": "accept_invite", "code": invite["code"]})
        start = await creator.wait_for(lambda e: e.get("event") == "match_found", args.timeout)
        game_id = int(start["game_id"])
        white, black = (creator, acceptor) if start["color"] == "white" else (acceptor, creator)
        board, version, acked = chess.Board(), int(start.get("state_version", 0)), []
        drop_at = rng.randrange(4, max(5, args.moves - 4))  # this game's network drop

        stage = "moves"
        for ply in range(args.moves):
            if board.is_game_over():
                break
            mover = white if board.turn == chess.WHITE else black
            if ply == drop_at:
                retries["deliberate drop"] += 1
                await mover.drop()
            await asyncio.sleep(rng.uniform(args.think_min, args.think_max))
            move = rng.choice(list(board.legal_moves))
            version = await make_move(mover, http, game_id, board, move, version, args.timeout)
            board.push(move)
            acked.append(move.uci())

        stage = "resign"
        if not board.is_game_over():
            await resign(white, black, http, game_id, args.timeout)

        stage = "record"
        moves, result = await recorded_moves(http, args.base_url, game_id)
        if moves != acked:
            return f"game {game_id}: record has {len(moves)} moves, {len(acked)} were acknowledged"
        if not board.is_game_over() and result != "0-1":
            return f"game {game_id}: result {result} after White resigned"
        print(f"game {game_id}: {len(acked)} plies, result {result} - ok", flush=True)
        return None
    except Exception as exc:  # the report names the failed stage; the run fails
        return f"pair {index} at {stage}: {type(exc).__name__}: {str(exc)[:160]}"
    finally:
        await creator.close()
        await acceptor.close()


async def run(args: argparse.Namespace, players: list[dict]) -> int:
    if len(players) < 2 * args.games:
        print(f"need {2 * args.games} players in {args.tokens}, got {len(players)}", file=sys.stderr)
        return 2
    retries: Counter = Counter()
    async with httpx.AsyncClient(timeout=args.timeout) as http:
        failures = await asyncio.gather(*[
            play(i, players[2 * i], players[2 * i + 1], args, http, retries) for i in range(args.games)])
    failed = [f for f in failures if f]
    print(f"\n=== chaos: {args.games} games x {args.moves} plies via {args.base_url} ===")
    print("retries through faults:" if retries else "retries through faults: none")
    for kind, count in retries.most_common():
        print(f"  {count:5d}  {kind}")
    for failure in failed:
        print(f"FAILED  {failure}")
    print("result: " + ("all games passed" if not failed else f"{len(failed)} of {args.games} games failed"))
    return 1 if failed else 0


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--base-url", default="http://localhost:8080")
    parser.add_argument("--ws-url", help="default - base-url with the ws/wss scheme")
    parser.add_argument("--tokens", required=True, help="JSON from seed_users.py")
    parser.add_argument("--games", type=int, default=6, help="simultaneous games")
    parser.add_argument("--moves", type=int, default=80, help="plies in each game")
    parser.add_argument("--think-min", type=float, default=0.3, help="min. pause before a move, s")
    parser.add_argument("--think-max", type=float, default=0.9, help="max. pause before a move, s")
    parser.add_argument("--timeout", type=float, default=10.0, help="wait for one server answer, s")
    parser.add_argument("--seed", type=int, default=1)
    args = parser.parse_args()
    args.ws_url = args.ws_url or args.base_url.replace("https://", "wss://").replace("http://", "ws://")
    with open(args.tokens, encoding="utf-8") as fh:
        players = json.load(fh)
    sys.exit(asyncio.run(run(args, players)))


if __name__ == "__main__":
    main()
