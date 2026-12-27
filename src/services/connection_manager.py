# --- FILE: src/services/connection_manager.py ---
"""
WebSocket connection manager, correct with several workers (processes) and tabs.

State that must be shared by all workers is kept in Redis:
- presence: each connection is an element of the sorted set `presence:user:{uid}` with the mark of the
  last heartbeat. A player is considered offline only when there are no live connections on any
  worker; entries of a crashed worker go stale after PRESENCE_STALE_MS;
- boards (task 45.13): every signed-in tab holds a socket (task 44.1), so "online" no longer means "at the game". A tab
  that shows a board where a game is played says so ("board" action, set_board); its connection is also in
  `presence:board:{uid}`. Leaving the last board of the player on any worker - the board tab closed, or the page left
  for another one - is what tells the opponent "left" (game_state.handle_player_disconnect), ends spectating and takes
  the lobby challenge down; closing the last socket of any kind does it too (a client that never says "board" keeps the
  old behaviour). A new client says so when it connects (boards=1 in the address): for it only a board - never a new
  plain tab - means "back" to the game. A board that goes is judged after BOARD_GRACE_S, so a reload or a remount of the
  board (which comes back at once) never shows the opponent "left". WS_MAX_SOCKETS_* bound all sockets; there is no
  separate board limit, so a board is never refused. One heartbeat per player, not per tab;
- game spectators: `game:{gid}:spectators` and the reverse index `user:{uid}:spectating` (released by compare and
  delete, redis.delete_if_equal: a game the player began watching meanwhile keeps its reference).

A closed socket leaves every local map at once (_forget_socket: sockets, boards, connections, the per-address count),
before any await, and then its presence marks in Redis. A socket that fails a send is dropped the same way at once
(task 51.6), ahead of the connection handler; a board it showed waits in _lost_boards until the handler's disconnect,
which still judges the leave of the last board.

Delivery: a message is always published to the channel `user:{uid}` with the id of the sending worker, then sent to the
user's local sockets - all of them at once, each send bounded by WS_SEND_TIMEOUT_S (audit 39.81: one after another, every
stuck tab added a timeout, and the publish waited for them). The other workers deliver it to their tabs of this user, the
sender skips its own message (no duplicates). The listener does not wait for those deliveries: each user's messages from
other workers go through that user's own chain (_queue_remote), in order, so a stuck tab of one player holds only that
player's messages; past REMOTE_BACKLOG_MAX waiting ones their tabs are closed to resync and the stale chain is dropped
(a new generation, task 39.205): a tab that reconnects at once gets the messages after its snapshot, not the old ones.
A message for everybody (the drain warning before a restart, task 35.10) goes through the channel BROADCAST_CHANNEL.

Spectators (task 39.40): a game takes at most MAX_SPECTATORS_PER_GAME; its events reach them in the background, in
order, SPECTATOR_SEND_CONCURRENCY at a time - the mover and the timeout leader never wait for a slow spectator.
"""

import asyncio
import functools
import json
import logging
import time
import uuid
from collections.abc import Iterable
from typing import Any

from fastapi import WebSocket

from src.core.config import settings
from src.core.instance import WORKER_ID
from src.db.redis import delete_if_equal, redis_client

logger = logging.getLogger(__name__)

# How often the process refreshes the presence marks of its connections in Redis.
PRESENCE_HEARTBEAT_S = 10
# A mark older than this (three missed heartbeats with a margin) means the connection is considered dead; the key itself
# presence:user:{uid} lives twice as long and is extended by every heartbeat.
PRESENCE_STALE_MS = 35_000

# The "tokens revoked" event and the WebSocket close code by which the client understands it must sign in again.
SESSION_REVOKED_EVENT = "session_revoked"
WS_CLOSE_SESSION_REVOKED = 1008
# The channel of messages for every connected player, on every worker (broadcast_all).
BROADCAST_CHANNEL = "broadcast:all"
# The close code of a server restart (RFC 6455 "service restart"): the client reconnects and gets its game snapshot.
WS_CLOSE_SERVICE_RESTART = 1012


def _is_session_revoked(raw: str) -> bool:
    """Whether the message text is a session_revoked event (coming from another worker)."""
    if SESSION_REVOKED_EVENT not in raw:  # cheap filter before JSON parsing
        return False
    try:
        return bool(json.loads(raw).get("event") == SESSION_REVOKED_EVENT)
    except (ValueError, AttributeError):
        return False


# Lifetime of spectator records (6 hours): insurance against stuck records if a spectator vanished without disconnecting.
SPECTATING_TTL_S = 6 * 60 * 60
# Spectators of one game at most (task 39.40): a popular game must not grow its fan-out without bound; the next one is
# refused with spectators_full.
MAX_SPECTATORS_PER_GAME = 500
# How many spectators of a game are sent an event at once (task 39.40): each send waits up to WS_SEND_TIMEOUT_S, so one
# by one a slow few held every later spectator, and the mover's next message, for seconds.
SPECTATOR_SEND_CONCURRENCY = 32
# While the Redis subscription keeps failing, one warning per this many failed passes (~10 s), not a silent debug line.
PUBSUB_WARN_EVERY = 20
# Messages from other workers waiting for one player's local tabs (audit 39.81). Each player's arrive in order in their own
# chain, so one player's stuck tab no longer holds every other player's messages on this worker; a player whose tabs fall
# this far behind has them closed (1013, like a timed-out send) - they reconnect and get their game snapshot.
REMOTE_BACKLOG_MAX = 64
# A message for everybody (the drain warning) is sent to this many players' tabs at a time, in the background.
BROADCAST_SEND_CONCURRENCY = 32


def _presence_key(uid: int) -> str:
    return f"presence:user:{uid}"


# How long a board that went away may take to come back before the game hears the player left (task 45.13): a reload of
# the board tab or a remount of the board component says "board" again within a second or two.
BOARD_GRACE_S = 2.0


def _board_key(uid: int) -> str:
    """The player's board connections on every worker (task 45.13), with the mark of the last heartbeat."""
    return f"presence:board:{uid}"


def _spectators_key(gid: int) -> str:
    return f"game:{gid}:spectators"


def _spectating_key(uid: int) -> str:
    return f"user:{uid}:spectating"


def _now_ms() -> int:
    return int(time.time() * 1000)


class ConnectionManager:
    """
    WebSocket connections of this process and the state shared by all processes in Redis: player presence, spectators,
    message delivery (details in the module description).
    """
    def __init__(self) -> None:
        self.worker_id = WORKER_ID
        # One (any open) connection of the player on this worker; all their tabs are in _user_sockets.
        self.active_connections: dict[int, WebSocket] = {}
        # Open sockets per client address and the address of each socket (the per-address limit, task 35.8).
        self._ip_sockets: dict[str, set[WebSocket]] = {}
        self._socket_ip: dict[WebSocket, str] = {}
        self._user_sockets: dict[int, set[WebSocket]] = {}
        # Sockets let past the caps but not registered yet (task 39.43): connect awaits accept() before it registers a
        # socket, and parallel handshakes all passed the check in that gap. A reservation counts at once.
        self._reserved: dict[WebSocket, tuple[int, str | None]] = {}
        # The sockets that show a board (task 45.13), per player.
        self._board_sockets: dict[int, set[WebSocket]] = {}
        # The deferred "left the last board" checks of a board turned off (set_board): kept so they are not collected.
        self._board_checks: set[asyncio.Task[None]] = set()
        # Board sockets a failed send already forgot (_drop_dead_socket) -> (user_id, connection_id): their disconnect
        # still counts a board as left and takes the entry.
        self._lost_boards: dict[WebSocket, tuple[int, str]] = {}
        # websocket -> (user_id, connection_id in the Redis presence)
        self._connections: dict[WebSocket, tuple[int, str]] = {}
        # Per player, the last task of the chain that delivers messages from other workers in order, and how many of the
        # chain's messages are still undelivered (_queue_remote, audit 39.81).
        self._remote_tails: dict[int, asyncio.Task[None]] = {}
        self._remote_backlog: dict[int, int] = {}
        # Fire-and-forget closes of a player too far behind and broadcasts, kept referenced until they end (_track). The
        # tabs being closed leave the player's sockets at once, so later messages never close them a second time.
        self._side_tasks: set[asyncio.Task[None]] = set()
        # The current generation of each player's chain (task 39.205): a resync starts a new one, and links of an older
        # generation deliver nothing - their messages predate the snapshot the reconnected tabs load.
        self._remote_generation: dict[int, int] = {}
        # Every live link of each player's chain, so a resync cancels the stale ones at once (a stuck send included).
        self._remote_links: dict[int, set[asyncio.Task[None]]] = {}
        self.redis = redis_client
        self.pubsub = self.redis.pubsub()
        self._listener_task: asyncio.Task[None] | None = None
        self._heartbeat_task: asyncio.Task[None] | None = None
        # The latest spectator fan-out of each game (task 39.40): the next one waits for it, so events keep their order.
        self._spectator_tails: dict[int, asyncio.Task[None]] = {}

    # ------------------------------------------------------------------ background tasks

    def _ensure_background_tasks(self) -> None:
        """
        Starts (or restarts, if they finished) the pub/sub listener and the presence heartbeat. Called on
        every new connection: the tasks are created lazily, when a running event loop already exists.
        """
        try:
            if self._listener_task is None or self._listener_task.done():
                self._listener_task = asyncio.create_task(self._listen_pubsub())
            if self._heartbeat_task is None or self._heartbeat_task.done():
                self._heartbeat_task = asyncio.create_task(self._heartbeat_loop())
        except RuntimeError:
            pass

    async def _heartbeat_loop(self) -> None:
        """Refreshes the presence marks of all local connections while they are open."""
        while True:
            try:
                await asyncio.sleep(PRESENCE_HEARTBEAT_S)
                await self._heartbeat_once()
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                logger.warning("Presence heartbeat failed: %s", exc)

    async def _heartbeat_once(self) -> None:
        """
        One pass: one write per player and key, however many tabs they hold (task 45.13, A-5 - the heartbeat used to
        grow with every open tab). The pass writes from a snapshot with awaits between players, so a socket may close
        (and disconnect remove its marks) before its write lands: after each write the marks of connections that are no
        longer local - or no longer a board - are taken back (audit 39.80), or the closed tab would look present for a
        whole stale period and "left the board" would never reach the game. A tab that turns its board off and on again
        inside one pass may lose its board mark on other workers until the next pass (the take-back and the new write
        can reach Redis in either order); this worker still sees the board locally.
        """
        now = _now_ms()
        marks: dict[int, dict[str, WebSocket]] = {}
        boards: dict[int, dict[str, WebSocket]] = {}
        for ws, (uid, conn_id) in list(self._connections.items()):
            marks.setdefault(uid, {})[conn_id] = ws
            if ws in self._board_sockets.get(uid, ()):
                boards.setdefault(uid, {})[conn_id] = ws
        for key_of, grouped, on_board in ((_presence_key, marks, False), (_board_key, boards, True)):
            for uid, conns in grouped.items():
                await self.redis.zadd(key_of(uid), dict.fromkeys(conns, now))
                await self.redis.expire(key_of(uid), PRESENCE_STALE_MS // 1000 * 2)
                gone = [conn_id for conn_id, ws in conns.items() if not self._still_marked(ws, uid, conn_id, on_board)]
                if gone:
                    await self.redis.zrem(key_of(uid), *gone)

    def _still_marked(self, ws: WebSocket, uid: int, conn_id: str, on_board: bool) -> bool:
        """Whether this socket is still this connection on this worker (on_board - and still shows a board)."""
        return (self._connections.get(ws) == (uid, conn_id)
                and (not on_board or ws in self._board_sockets.get(uid, ())))

    async def _listen_pubsub(self) -> None:
        """Delivers to local sockets messages published by other workers."""
        failures = 0
        while True:
            try:
                if not getattr(self.pubsub, "subscribed", False):
                    await asyncio.sleep(0.25)
                    continue

                message = await self.pubsub.get_message(ignore_subscribe_messages=True, timeout=1.0)
                failures = 0
                if not message or message.get("type") != "message":
                    continue
                channel = str(message.get("channel", ""))
                raw = self._unwrap_envelope(str(message.get("data", "")))
                if raw is None:
                    continue
                if channel == BROADCAST_CHANNEL:
                    # In the background like the per-user chains (review of #1016): a stuck tab must not stall the listener.
                    self._track(asyncio.create_task(self._deliver_to_everyone_local(raw)))
                elif channel.startswith("user:"):
                    self._queue_remote(int(channel.split(":")[1]), raw)
            except asyncio.CancelledError:
                raise
            except Exception as e:
                # Cross-worker delivery is down while this fails: said in the log, not hidden at debug (task 39.40).
                if failures % PUBSUB_WARN_EVERY == 0:
                    logger.warning("PubSub listener failing (%s in a row), messages from other workers wait: %s",
                                   failures + 1, e)
                failures += 1
                await asyncio.sleep(0.5)

    def _queue_remote(self, uid: int, raw: str) -> None:
        """
        Hands a message from another worker to the player's own delivery chain (audit 39.81): the listener no longer
        awaits the delivery, so a stuck tab of one player (up to WS_SEND_TIMEOUT_S per message) holds only that player's
        later messages, which keep their order. Past REMOTE_BACKLOG_MAX undelivered ones the player's tabs are closed and
        the message dropped: they resync from the snapshot on reconnect, as after a timed-out send. The stale chain goes
        with them (task 39.205, external review 27.12): a new generation starts with an empty backlog, the old links
        deliver nothing, so a tab that reconnects at once gets the messages after its snapshot - before, the old chain
        kept delivering stale messages to it while every fresh one was dropped until the chain drained.
        """
        backlog = self._remote_backlog.get(uid, 0)
        if backlog >= REMOTE_BACKLOG_MAX:
            logger.warning("User %s has %s undelivered messages from other workers; closing their tabs to resync",
                           uid, backlog)
            self._remote_generation[uid] = self._remote_generation.get(uid, 0) + 1
            self._remote_backlog.pop(uid, None)
            self._remote_tails.pop(uid, None)
            for stale in self._remote_links.pop(uid, set()):
                stale.cancel()                  # their messages predate the snapshot the reconnected tabs load
            behind = self._user_sockets.get(uid, set())
            for ws in list(behind):
                # Off the player's sockets at once, before any await: later messages go to the tabs that reconnect,
                # never to the ones being closed (which would pile up and close them again); the rest of the leave -
                # boards, presence, the handler's disconnect - goes as for a failed send (_drop_dead_socket, task 51.6).
                behind.discard(ws)
                self._track(asyncio.create_task(self._drop_behind_socket(uid, ws)))
            return
        generation = self._remote_generation.get(uid, 0)
        self._remote_backlog[uid] = backlog + 1
        task = asyncio.create_task(self._deliver_remote_after(self._remote_tails.get(uid), uid, raw, generation))
        self._remote_tails[uid] = task
        self._remote_links.setdefault(uid, set()).add(task)
        task.add_done_callback(functools.partial(self._remote_delivered, uid, generation))

    async def _drop_behind_socket(self, uid: int, ws: WebSocket) -> None:
        """A tab too far behind (task 39.205): forgotten like a socket that failed a send, then closed with 1013 so the
        client reconnects and loads a fresh snapshot."""
        await self._drop_dead_socket(uid, ws)
        await self._close_quietly(ws)

    async def _deliver_remote_after(self, previous: asyncio.Task[None] | None, uid: int, raw: str,
                                    generation: int) -> None:
        """One link of a player's chain: waits for the previous message (whatever became of it), then delivers this one -
        unless a resync started a newer generation meanwhile (the message predates the reconnected tabs' snapshot)."""
        if previous is not None:
            await asyncio.wait([previous])
        if self._remote_generation.get(uid, 0) != generation:
            return
        try:
            await self._on_remote_message(uid, raw)
        except Exception:
            logger.exception("Delivering a message from another worker to user %s failed", uid)

    def _remote_delivered(self, uid: int, generation: int, task: asyncio.Task[None]) -> None:
        """A link finished: count it off its generation's backlog and forget the chain once its last link is done. A link
        of a generation a resync dropped counts nothing: the new generation's backlog started from zero."""
        links = self._remote_links.get(uid)
        if links is not None:
            links.discard(task)
            if not links:
                del self._remote_links[uid]
        if self._remote_generation.get(uid, 0) != generation:
            return
        left = self._remote_backlog.get(uid, 1) - 1
        if left > 0:
            self._remote_backlog[uid] = left
        else:
            self._remote_backlog.pop(uid, None)
        if self._remote_tails.get(uid) is task:
            del self._remote_tails[uid]

    async def settle_remote_deliveries(self) -> None:
        """Waits for the messages from other workers still being delivered (a shutdown, tests)."""
        while self._remote_tails:
            await asyncio.wait(list(self._remote_tails.values()))

    def _track(self, task: asyncio.Task[None]) -> None:
        """Keeps a fire-and-forget task referenced until it ends (an unreferenced task may be collected mid-way)."""
        self._side_tasks.add(task)
        task.add_done_callback(self._side_tasks.discard)

    async def _on_remote_message(self, uid: int, raw: str) -> None:
        """A message for a user, published by another worker."""
        await self._deliver_local(uid, raw)
        if _is_session_revoked(raw):
            # Tokens revoked on another worker -- close the local tabs too.
            await self._close_local_sockets(uid)

    def _unwrap_envelope(self, data: str) -> str | None:
        """Returns the payload, or None if the message was published by this same worker."""
        try:
            envelope = json.loads(data)
        except ValueError:
            return data
        if isinstance(envelope, dict) and "origin" in envelope and "data" in envelope:
            if envelope["origin"] == self.worker_id:
                return None
            return str(envelope["data"])
        return data

    # ------------------------------------------------------------------ presence

    def _has_open_sockets(self, uid: int) -> bool:
        return bool(self._user_sockets.get(uid))

    async def _presence_add(self, uid: int, conn_id: str) -> None:
        try:
            await self.redis.zadd(_presence_key(uid), {conn_id: _now_ms()})
            await self.redis.expire(_presence_key(uid), PRESENCE_STALE_MS // 1000 * 2)
        except Exception as exc:
            logger.warning("Presence add failed for user %s: %s", uid, exc)

    async def _presence_remove(self, uid: int, conn_id: str) -> None:
        try:
            await self.redis.zrem(_presence_key(uid), conn_id)
        except Exception as exc:
            logger.warning("Presence remove failed for user %s: %s", uid, exc)

    async def is_at_board(self, user_id: int) -> bool:
        """
        Whether the player shows a board on any worker (task 45.13): local board sockets or a fresh mark in Redis (stale
        marks are removed along the way). On a Redis failure and with no local board -- False.
        """
        uid = int(user_id)
        if self._board_sockets.get(uid):
            return True
        try:
            key = _board_key(uid)
            await self.redis.zremrangebyscore(key, 0, _now_ms() - PRESENCE_STALE_MS)
            return int(await self.redis.zcard(key)) > 0
        except Exception as exc:
            logger.warning("Board presence check failed for user %s: %s", uid, exc)
            return False

    async def set_board(self, websocket: WebSocket, user_id: int, on: bool) -> None:
        """
        The socket shows a board (on) or left it (task 45.13). Coming to a board tells the game the player is back;
        leaving the last board anywhere is, after BOARD_GRACE_S, a disconnect for the game, spectating and the lobby -
        checked in the background, so this socket's next message does not wait for it.
        """
        uid = int(user_id)
        conn = self._connections.get(websocket)
        if conn is None:
            return
        boards = self._board_sockets.setdefault(uid, set())
        if on:
            if websocket in boards:
                return
            boards.add(websocket)
            try:
                await self.redis.zadd(_board_key(uid), {conn[1]: _now_ms()})
                await self.redis.expire(_board_key(uid), PRESENCE_STALE_MS // 1000 * 2)
            except Exception as exc:
                logger.warning("Board presence add failed for user %s: %s", uid, exc)
            from src.services.game_state import state_manager
            await state_manager.handle_player_reconnect(uid, self)
            return
        if websocket in boards:
            await self._drop_board(uid, websocket)
            check = asyncio.create_task(self._left_boards(uid))
            self._board_checks.add(check)
            check.add_done_callback(self._board_checks.discard)

    async def settle_boards(self) -> None:
        """Waits for the deferred board checks (tests, shutdown)."""
        while self._board_checks:
            await asyncio.gather(*list(self._board_checks), return_exceptions=True)

    async def _drop_board(self, uid: int, websocket: WebSocket) -> None:
        """Forgets that this socket shows a board (locally and in Redis)."""
        conn = self._connections.get(websocket)
        if self._unboard_local(uid, websocket) and conn is not None:
            await self._board_mark_remove(uid, conn[1])

    def _unboard_local(self, uid: int, websocket: WebSocket) -> bool:
        """Takes the socket off the player's local boards, without an await; returns whether it showed one."""
        boards = self._board_sockets.get(uid)
        if boards is None or websocket not in boards:
            return False
        boards.discard(websocket)
        if not boards:
            self._board_sockets.pop(uid, None)
        return True

    async def _board_mark_remove(self, uid: int, conn_id: str) -> None:
        """Removes a connection's board mark from Redis (idempotent)."""
        try:
            await self.redis.zrem(_board_key(uid), conn_id)
        except Exception as exc:
            logger.warning("Board presence remove failed for user %s: %s", uid, exc)

    async def _left_boards(self, uid: int, *, any_socket_is_back: bool = False) -> None:
        """
        The player left their last board on this worker: unless one is shown on another worker, they stop spectating,
        their lobby challenge goes and the game hears they left. Re-checked between awaits: a board may come back meanwhile.
        any_socket_is_back - the player's last socket closed and no board closed with it: then any new socket counts as
        back, as before task 45.13 (a client that never says "board", and connect() tells the game the player is back on
        every connection). When a board closed with the last socket only a board is back (task 39.205): the player who
        closed the board tab and opened another page within the grace has left it.
        """
        async def back() -> bool:
            return await self.is_at_board(uid) or (any_socket_is_back and await self.is_user_online(uid))

        try:
            await asyncio.sleep(BOARD_GRACE_S)   # a reload or a remount of the board comes back within it
            if await back():
                return
        except Exception as exc:
            logger.warning("Board check of user %s failed: %r", uid, exc)
            return
        await self.remove_user_from_all_spectating(uid)

        from src.services.matchmaker import matchmaker
        await matchmaker.leave_queue(uid)

        if await back():
            return

        from src.services.game_state import state_manager
        await state_manager.handle_player_disconnect(uid, self)

        if await back():
            await state_manager.handle_player_reconnect(uid, self)

    async def is_user_online(self, user_id: int) -> bool:
        """
        Whether the user has a live connection on any worker: local sockets or a fresh mark in Redis
        (stale marks are removed along the way). On a Redis failure and with no local sockets -- False.
        """
        uid = int(user_id)
        if self._has_open_sockets(uid):
            return True
        try:
            key = _presence_key(uid)
            await self.redis.zremrangebyscore(key, 0, _now_ms() - PRESENCE_STALE_MS)
            return int(await self.redis.zcard(key)) > 0
        except Exception as exc:
            logger.warning("Presence check failed for user %s: %s", uid, exc)
            return False

    async def online_among(self, user_ids: Iterable[int]) -> set[int]:
        """
        Which of these players have a live connection on any worker - is_user_online for a whole list in one Redis round
        trip (the status dots of a page, task 44.1). Stale marks are removed along the way, as there. On a Redis failure
        only the players with sockets on this worker count as online (logged).
        """
        uids = list(dict.fromkeys(int(uid) for uid in user_ids))
        online = {uid for uid in uids if self._has_open_sockets(uid)}
        remote = [uid for uid in uids if uid not in online]
        if not remote:
            return online
        cutoff = _now_ms() - PRESENCE_STALE_MS
        try:
            pipe = self.redis.pipeline(transaction=False)
            for uid in remote:
                pipe.zremrangebyscore(_presence_key(uid), 0, cutoff)
                pipe.zcard(_presence_key(uid))
            replies = await pipe.execute()
        except Exception as exc:
            logger.warning("Presence check failed for %d users: %s", len(remote), exc)
            return online
        counts = replies[1::2]
        return online | {uid for uid, count in zip(remote, counts, strict=True) if int(count) > 0}

    # ------------------------------------------------------------------ connections

    async def connect(self, websocket: WebSocket, user_id: int, announces_boards: bool = False) -> None:
        """
        A new player connection: accept, mark presence in Redis, subscribe to the channel of their messages and - for a
        client that does not announce its boards (task 45.13) - tell the ongoing game that the player is back. A client
        that announces them (announces_boards) is back only through a board (set_board): a new plain tab of the site
        must not clear a "left" mark while the player is at no board (review of #817).
        """
        uid = int(user_id)
        await websocket.accept()
        client = getattr(websocket, "client", None)
        ip = client.host if client else None
        if ip:
            self._ip_sockets.setdefault(ip, set()).add(websocket)
            self._socket_ip[websocket] = ip
        self._reserved.pop(websocket, None)   # counted by the registration from here on
        conn_id = uuid.uuid4().hex
        self._connections[websocket] = (uid, conn_id)
        self.active_connections[uid] = websocket
        self._user_sockets.setdefault(uid, set()).add(websocket)
        await self._presence_add(uid, conn_id)

        try:
            await self.pubsub.subscribe(f"user:{uid}", BROADCAST_CHANNEL)
        except Exception as exc:
            logger.warning("PubSub subscribe warning for user %s: %s", uid, exc)
        self._ensure_background_tasks()

        if not announces_boards:
            from src.services.game_state import state_manager
            await state_manager.handle_player_reconnect(uid, self)

        logger.info("User %s connected. Active users on worker: %s", uid, len(self.active_connections))

    def has_room_for(self, user_id: int, ip: str | None) -> bool:
        """
        Whether one more connection of this player and address fits on this process (task 35.8): at most
        WS_MAX_SOCKETS_PER_USER per player and WS_MAX_SOCKETS_PER_IP per address - a flood of sockets from one account or
        host cannot exhaust the server. A board is never refused (task 45.13): the bounds fit a player's idle tabs.
        The places held by handshakes still in accept() count too (reserve, task 39.43).
        """
        uid = int(user_id)
        mine = sum(1 for owner, _ in self._reserved.values() if owner == uid)
        if len(self._user_sockets.get(uid, ())) + mine >= settings.WS_MAX_SOCKETS_PER_USER:
            return False
        if not ip:
            return True
        from_ip = sum(1 for _, host in self._reserved.values() if host == ip)
        return len(self._ip_sockets.get(ip, ())) + from_ip < settings.WS_MAX_SOCKETS_PER_IP

    def reserve(self, websocket: WebSocket, user_id: int, ip: str | None) -> bool:
        """
        Checks the caps (has_room_for) and holds a place for this socket in the same step, with no await between (task
        39.43): N parallel handshakes of one player or address cannot all pass the check while each awaits its accept().
        False - no room. The place is released by connect (the socket is registered) or by disconnect (the handshake
        failed); the endpoint calls disconnect in its finally either way.
        """
        if not self.has_room_for(user_id, ip):
            return False
        self._reserved[websocket] = (int(user_id), ip)
        return True

    def _forget_ip(self, websocket: WebSocket) -> None:
        """Removes a closed socket from the per-address count."""
        ip = self._socket_ip.pop(websocket, None)
        if ip is not None:
            sockets = self._ip_sockets.get(ip)
            if sockets is not None:
                sockets.discard(websocket)
                if not sockets:
                    self._ip_sockets.pop(ip, None)

    @staticmethod
    async def _close_quietly(websocket: WebSocket, code: int = 1013) -> None:
        """Closes a socket (by default one that stopped taking messages, 1013 "try again later"); it may already be gone."""
        try:
            await asyncio.wait_for(websocket.close(code=code), timeout=settings.WS_SEND_TIMEOUT_S)
        except Exception as exc:  # the peer is gone or stuck - nothing more to do with this socket
            logger.debug("Closing a slow WebSocket failed: %s", exc)

    async def disconnect(self, user_id: int, websocket: WebSocket | None = None) -> None:
        """
        Closes one connection of the user. While at least one tab remains open on
        any worker, they are considered online: the queue, spectating and the game are not affected.
        websocket=None closes all the user's local connections.

        Between awaits the user may reconnect (page reload, including
        to another worker), so presence is re-checked. A new connection is first
        registered in Redis and only then calls handle_player_reconnect, so with
        any order of events the disconnect flag is either not set or is cleared.
        """
        uid = int(user_id)
        if websocket is not None:
            # A handshake that never reached its registration. With websocket=None the places of handshakes still in
            # accept() stay: each is freed by its own endpoint's finally, and the caps keep counting it meanwhile.
            self._reserved.pop(websocket, None)

        if websocket is None:   # every local socket, and the lost boards a failed send already forgot
            lost = [ws for ws, (owner, _) in self._lost_boards.items() if owner == uid]
            closing = list(self._user_sockets.pop(uid, set())) + lost
        else:
            closing = [websocket]
        closed_board = False
        for ws in closing:
            closed_board = await self._forget_socket(uid, ws) or closed_board

        if self._has_open_sockets(uid):
            self.active_connections[uid] = next(iter(self._user_sockets[uid]))
            if closed_board:
                await self._left_boards(uid)  # other tabs stay, but the last board is gone (task 45.13)
            return

        self._user_sockets.pop(uid, None)
        self.active_connections.pop(uid, None)

        try:
            await self.pubsub.unsubscribe(f"user:{uid}")
        except Exception as exc:  # the player is gone either way; a stale subscription only costs an ignored message
            logger.warning("Unsubscribe of user:%s failed: %r", uid, exc)

        if self._has_open_sockets(uid):
            # Reconnected on this worker during the unsubscribe -- restore the subscription.
            try:
                await self.pubsub.subscribe(f"user:{uid}")
            except Exception as exc:
                logger.warning("PubSub resubscribe warning for user %s: %s", uid, exc)
            return

        if await self.is_user_online(uid):
            if closed_board:
                await self._left_boards(uid)  # a tab is open on another worker, but maybe no board (task 45.13)
            return

        # No socket anywhere: the same as leaving the last board (also for a client that never says "board"). When a
        # board closed with it, only a board is back (task 39.205, external review 27.12: the board tab closed and the
        # profile opened within BOARD_GRACE_S counted as back, so the opponent never heard the player had gone); with
        # no board closing (a lobby tab reloaded, a client that never says "board") any new socket is back, as before.
        await self._left_boards(uid, any_socket_is_back=not closed_board)
        logger.info("User %s disconnected.", uid)

    async def _forget_socket(self, uid: int, ws: WebSocket, *, dead: bool = False) -> bool:
        """
        Removes one closed socket from every local map - the player's sockets, boards, connections (the heartbeat's
        source) and the per-address count - then its marks from the Redis presence. Returns whether it showed a board:
        now, or when a failed send already forgot it (_lost_boards), so disconnect still judges the last board's leave.
        The local part runs before any await (task 51.6): a disconnect of the same socket that runs while this one waits
        on Redis sees the board as lost, never as "no board". dead - a failed send forgets the socket ahead of the
        connection handler: a board it showed is recorded in _lost_boards for the handler's disconnect, which takes it.
        """
        lost = self._lost_boards.pop(ws, None)
        showed_board = self._unboard_local(uid, ws)
        sockets = self._user_sockets.get(uid)
        if sockets is not None:
            sockets.discard(ws)
        conn = self._connections.pop(ws, None) or lost
        self._forget_ip(ws)
        if dead and (showed_board or lost is not None) and conn is not None:
            # Also when a repeated drop of the same socket took the entry (two overlapping failed sends, review of #1016):
            # it stays for the handler's disconnect, which judges the board's leave once.
            self._lost_boards[ws] = conn
        if conn is not None:
            if showed_board or lost is not None:
                await self._board_mark_remove(uid, conn[1])   # idempotent: a lost board's disconnect repeats it
            await self._presence_remove(uid, conn[1])
        return showed_board or lost is not None

    async def _drop_dead_socket(self, uid: int, ws: WebSocket) -> None:
        """
        A socket that could not take a message leaves every map at once (task 51.6): it used to leave only the player's
        sockets, so until the connection handler noticed the close (up to ~20 s) is_at_board() still saw it and the
        heartbeat kept renewing a dead socket's presence. The leave itself (the game's "left", spectating, the lobby) is
        still judged by disconnect when the handler gets there: a board this socket showed is remembered for it.
        """
        await self._forget_socket(uid, ws, dead=True)
        sockets = self._user_sockets.get(uid)
        if sockets:
            if self.active_connections.get(uid) not in sockets:
                self.active_connections[uid] = next(iter(sockets))
        else:
            self._user_sockets.pop(uid, None)
            self.active_connections.pop(uid, None)

    # ------------------------------------------------------------------ delivery

    async def send_to_socket(self, websocket: WebSocket, message: dict[str, Any]) -> bool:
        """
        A message to one connection only (its greeting, its own game snapshot, its RTT ping - review 03.12.2026, C-15):
        a second tab opening must not disturb the first one. The same bounded send as the deliveries to a player; False -
        the socket could not take it in time and is closed.
        """
        try:
            await asyncio.wait_for(websocket.send_text(json.dumps(message)), timeout=settings.WS_SEND_TIMEOUT_S)
            return True
        except TimeoutError:
            # A client that cannot take a message in time is dropped and resyncs on reconnect (task 35.8).
            logger.warning("Dropping a slow WebSocket: a send took longer than %ss", settings.WS_SEND_TIMEOUT_S)
            await self._close_quietly(websocket)
            conn = self._connections.get(websocket)
            if conn is not None:
                await self._drop_dead_socket(conn[0], websocket)
            return False
        except Exception as exc:  # already closed: the connection handler sees the close and cleans up
            logger.info("A message to a closed socket was not delivered: %r", exc)
            return False

    async def _deliver_local(self, user_id: int, raw_text: str) -> bool:
        """
        Instantly sends JSON to all of the user's tabs open on this worker. Returns whether at least one
        got it; sockets that could not be sent to leave every map at once (_drop_dead_socket).
        """
        uid = int(user_id)
        sockets = list(self._user_sockets.get(uid, set()))

        dead_sockets: list[WebSocket] = []

        async def send(ws: WebSocket) -> bool:
            try:
                # A bounded send (task 35.8): a client that cannot take a message in WS_SEND_TIMEOUT_S is dropped and
                # resyncs on reconnect, instead of holding up the moves of the opponent and the spectators.
                await asyncio.wait_for(ws.send_text(raw_text), timeout=settings.WS_SEND_TIMEOUT_S)
                return True
            except TimeoutError:
                logger.warning("Dropping a WebSocket of user %s: a send took longer than %ss", uid,
                               settings.WS_SEND_TIMEOUT_S)
                dead_sockets.append(ws)
                await self._close_quietly(ws)
            except Exception:
                dead_sockets.append(ws)
            return False

        # All the player's tabs at once (audit 39.81): one after another, each stuck tab added its WS_SEND_TIMEOUT_S.
        delivered = any(await asyncio.gather(*(send(ws) for ws in sockets)))

        for dead_ws in dead_sockets:
            await self._drop_dead_socket(uid, dead_ws)

        return delivered

    async def revoke_sessions(self, user_id: int) -> None:
        """
        The user's tokens are revoked (password change, "sign out everywhere", account deletion): we tell all
        of their tabs and close their WebSocket -- at once on this worker, on the others when the
        event arrives via pub/sub. Otherwise an already open connection would keep working with the old
        token. The client understands code 1008 as "session invalid, sign in again".
        """
        await self.send_personal_message({"event": SESSION_REVOKED_EVENT}, user_id)
        await self._close_local_sockets(int(user_id))

    async def _close_local_sockets(self, uid: int) -> None:
        for ws in list(self._user_sockets.get(uid, set())):
            try:
                # Bounded like a send (task 39.40): a peer that never answers the close must not hold the caller.
                await asyncio.wait_for(ws.close(code=WS_CLOSE_SESSION_REVOKED), timeout=settings.WS_SEND_TIMEOUT_S)
            except Exception as exc:  # usually already closed; disconnect in the connection handler will remove it
                logger.debug("Closing a revoked socket of user %s failed: %r", uid, exc)

    async def send_personal_message(self, message: dict[str, Any], user_id: int) -> None:
        """
        Publishes a message for the other workers (a user may have tabs on several processes), then delivers it to the
        user's tabs on this worker. Publishing first (audit 39.81): a stuck local tab, held up to WS_SEND_TIMEOUT_S, used
        to delay the copy for the user's tabs elsewhere too.
        """
        uid = int(user_id)
        payload_str = json.dumps(message)
        envelope = json.dumps({"origin": self.worker_id, "data": payload_str})
        try:
            # Bounded like a send (review of #1016): a hung Redis must not hold the local tabs, which now come second.
            await asyncio.wait_for(self.redis.publish(f"user:{uid}", envelope), timeout=settings.WS_SEND_TIMEOUT_S)
        except Exception as exc:
            logger.error("Failed to publish message for user %s: %r", uid, exc)
        await self._deliver_local(uid, payload_str)

    async def broadcast_all(self, message: dict[str, Any]) -> None:
        """A message for every connected player: delivered to this worker's sockets and published for the others."""
        payload_str = json.dumps(message)
        await self._deliver_to_everyone_local(payload_str)
        try:
            await self.redis.publish(BROADCAST_CHANNEL, json.dumps({"origin": self.worker_id, "data": payload_str}))
        except Exception as exc:
            logger.error("Failed to publish a broadcast: %s", exc)

    async def _deliver_to_everyone_local(self, raw_text: str) -> None:
        """Every local player's tabs, BROADCAST_SEND_CONCURRENCY players at a time: one stuck player costs one timeout."""
        gate = asyncio.Semaphore(BROADCAST_SEND_CONCURRENCY)

        async def one(uid: int) -> None:
            async with gate:
                await self._deliver_local(uid, raw_text)

        await asyncio.gather(*(one(uid) for uid in list(self._user_sockets)))

    async def close_all_local(self, code: int = WS_CLOSE_SERVICE_RESTART) -> None:
        """
        Closes every socket of this worker at shutdown (task 35.10): the clients see a restart, reconnect to the new
        process and get their game snapshot, instead of waiting for a dead connection to time out.
        """
        for ws in list(self._connections):
            await self._close_quietly(ws, code)

    # ------------------------------------------------------------------ spectators

    async def add_spectator(self, game_id: int, user_id: int) -> bool:
        """
        Records the player as a game spectator. One game can be watched at a time: the previous record is removed. Both records
        (the game's spectator set and the player's back reference) live SPECTATING_TTL_S. False - the game already has
        MAX_SPECTATORS_PER_GAME spectators (task 39.40): the player is added, counted and taken out again when over (two at
        once may both be refused, and the set is over the cap only for that moment); a refused player keeps watching the
        game they watched before.
        """
        gid, uid = int(game_id), int(user_id)
        if str(gid) == await self.redis.get(_spectating_key(uid)):
            return True                                  # already watching this game
        await self._join_spectators(gid, uid)
        if int(await self.redis.scard(_spectators_key(gid))) > MAX_SPECTATORS_PER_GAME:
            # Refused before leaving the game the player watches now: that one keeps its events.
            await self.redis.srem(_spectators_key(gid), str(uid))
            return False
        await self.remove_user_from_all_spectating(uid)
        await self._join_spectators(gid, uid)     # the old game may have been this one's set too
        await self.redis.set(_spectating_key(uid), str(gid), ex=SPECTATING_TTL_S)
        return True

    async def _join_spectators(self, gid: int, uid: int) -> None:
        """
        Adds the player to the game's spectator set with the set's lifetime in one MULTI (task 39.216): a process gone
        between a plain SADD and its EXPIRE left the set without one.
        """
        async with self.redis.pipeline(transaction=True) as pipe:
            pipe.sadd(_spectators_key(gid), str(uid))
            pipe.expire(_spectators_key(gid), SPECTATING_TTL_S)
            await pipe.execute()

    async def remove_spectator(self, game_id: int, user_id: int) -> None:
        gid, uid = int(game_id), int(user_id)
        await self.redis.srem(_spectators_key(gid), str(uid))
        # Compare and delete in one transaction (task 51.6): a GET then a DELETE removed the back reference of a game the
        # player started watching between the two.
        await delete_if_equal(self.redis, _spectating_key(uid), str(gid))

    async def remove_user_from_all_spectating(self, user_id: int) -> None:
        """
        Removes the player from the spectators of the game they are watching (by the back reference user:{uid}:spectating).
        """
        uid = int(user_id)
        gid = await self.redis.get(_spectating_key(uid))
        if gid:
            await self.redis.srem(_spectators_key(int(gid)), str(uid))
            await delete_if_equal(self.redis, _spectating_key(uid), gid)   # not a game they began watching meanwhile

    async def get_spectator_ids(self, game_id: int) -> set[int]:
        members = await self.redis.smembers(_spectators_key(int(game_id)))
        return {int(m) for m in members}

    async def broadcast_to_spectators(
            self, game_id: int, message: dict[str, Any], receivers: set[int] | None = None,
    ) -> None:
        """
        Sends a message to all game spectators - to each as a personal one, to all their tabs on all workers - in the
        background (task 39.40): the caller (the mover's message loop, the timeout leader) returns at once, so spectators
        never delay a move or another game's flag. A game's events reach its spectators in the order they were sent
        (each fan-out waits for the game's previous one), at most SPECTATOR_SEND_CONCURRENCY at a time. receivers - these
        spectators only (the game chat leaves out kids); None - everyone watching when the fan-out runs.
        """
        gid = int(game_id)
        task = asyncio.create_task(self._fan_out(gid, message, receivers, self._spectator_tails.get(gid)))
        self._spectator_tails[gid] = task
        task.add_done_callback(functools.partial(self._forget_tail, gid))

    def _forget_tail(self, game_id: int, task: asyncio.Task[None]) -> None:
        """Drops a finished fan-out unless a later one of its game has replaced it."""
        if self._spectator_tails.get(game_id) is task:
            del self._spectator_tails[game_id]

    async def _fan_out(
            self, game_id: int, message: dict[str, Any], receivers: set[int] | None,
            previous: asyncio.Task[None] | None,
    ) -> None:
        """One fan-out: after the game's previous one, to every spectator, SPECTATOR_SEND_CONCURRENCY at a time."""
        if previous is not None:
            await asyncio.wait([previous])         # order; a failed or cancelled one does not stop this one
        try:
            gate = asyncio.Semaphore(SPECTATOR_SEND_CONCURRENCY)

            async def one(uid: int) -> None:
                async with gate:
                    await self.send_personal_message(message, uid)

            uids = receivers if receivers is not None else await self.get_spectator_ids(game_id)
            # Every send finishes before the next fan-out of the game starts, even if one of them fails.
            results = await asyncio.gather(*(one(uid) for uid in uids), return_exceptions=True)
            for failure in (r for r in results if isinstance(r, Exception)):
                logger.error("An event of game %s did not reach a spectator: %r", game_id, failure)
        except Exception:
            logger.exception("Sending an event of game %s to its spectators failed", game_id)

    async def settle_spectators(self) -> None:
        """Waits until every queued spectator fan-out has been sent (tests, an orderly shutdown)."""
        while self._spectator_tails:
            await asyncio.wait(list(self._spectator_tails.values()))


manager = ConnectionManager()
