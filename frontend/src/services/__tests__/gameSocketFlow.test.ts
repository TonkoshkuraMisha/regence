// The WebSocket connection (gameSocket.ts), branches beyond gameSocketTicket.test.ts: subscriptions and event broadcast ('*'),
// the message queue before connecting, sending to an open socket, reconnecting after a drop and after a 429/500
// on ticket issue, no reconnect on a normal close (1000), a JSON parsing failure; the connection state the game shows
// (task 36.7: online, reconnecting after a drop, offline when the device has no network, an immediate reconnect when it
// is back). A socket left connecting past WS_OPEN_TIMEOUT_MS is given up (task 39.186): a test that waits long models the
// network coming back (connectionBack), and a new socket a test keeps opens at once, as a working server's does.

import {afterEach, beforeEach, describe, expect, it, vi} from 'vitest';
import {
    gameSocket, HALF_OPEN_MS, LOBBY_ACTION_MAX_AGE_MS, MAX_PENDING_MESSAGES, PENDING_MAX_AGE_MS, WS_OPEN_TIMEOUT_MS,
} from '../gameSocket';
import {ACTION_EXPIRED_EVENT, CONNECTION_STATE_EVENT} from '../connectionState';
import {clearToken, setToken} from '../authToken';
import {PROTOCOL_VERSION} from '../wsProtocol';

class FakeWebSocket {
    static OPEN = 1;
    static CONNECTING = 0;
    static instances: FakeWebSocket[] = [];
    readyState = FakeWebSocket.CONNECTING;
    onopen: (() => void) | null = null;
    onmessage: ((e: {data: string}) => void) | null = null;
    onclose: ((e: {code: number}) => void) | null = null;
    onerror: ((e: unknown) => void) | null = null;
    sent: string[] = [];

    constructor(public url: string) {
        FakeWebSocket.instances.push(this);
    }

    send(msg: string) {
        this.sent.push(msg);
    }

    close() {
    }

    open() {
        this.readyState = FakeWebSocket.OPEN;
        this.onopen?.();
    }
}

const ticketOk = () => ({ok: true, status: 200, json: async () => ({ticket: 't'})});
const flush = async () => {
    await vi.advanceTimersByTimeAsync(0);
};

describe('gameSocket: events, the queue and reconnecting', () => {
    beforeEach(() => {
        vi.useFakeTimers();
        FakeWebSocket.instances = [];
        setToken('jwt');
        vi.stubGlobal('WebSocket', FakeWebSocket);
        vi.spyOn(console, 'warn').mockImplementation(() => undefined);
        vi.spyOn(console, 'error').mockImplementation(() => undefined);
        vi.spyOn(Math, 'random').mockReturnValue(1);  // the reconnect spread at its top: the pause is exactly the grown delay
    });

    afterEach(() => {
        gameSocket.disconnect();
        vi.useRealTimers();
        vi.restoreAllMocks();
        vi.unstubAllGlobals();
    });

    it('a board says so on the open socket, once per change, and first thing after every reconnection (task 45.13)', async () => {
        vi.stubGlobal('fetch', vi.fn().mockResolvedValue(ticketOk()));
        gameSocket.connect('jwt');
        await flush();
        const first = FakeWebSocket.instances[0];
        first.open();
        gameSocket.setBoard(true);
        gameSocket.setBoard(true);                          // a second board component: no second message
        const boards = (socket: FakeWebSocket) => socket.sent.map((m) => JSON.parse(m)).filter((m) => m.action === 'board');
        expect(boards(first)).toEqual([{action: 'board', v: PROTOCOL_VERSION, on: true}]);

        first.onclose?.({code: 1006});
        gameSocket.send('join_queue', {base_time_ms: 180000, increment_ms: 0, rated: true});    // queued while offline
        await vi.advanceTimersByTimeAsync(5_000);
        const second = FakeWebSocket.instances[FakeWebSocket.instances.length - 1];
        second.open();
        expect(JSON.parse(second.sent[0])).toEqual({action: 'board', v: PROTOCOL_VERSION, on: true});   // before the join
        expect(JSON.parse(second.sent[1]).action).toBe('join_queue');

        gameSocket.setBoard(false);
        expect(boards(second)).toHaveLength(1);              // one board component still shown
        gameSocket.setBoard(false);
        expect(boards(second)[1]).toEqual({action: 'board', v: PROTOCOL_VERSION, on: false});
        second.onclose?.({code: 1006});                     // leave the shared socket as the next test expects it
    });

    it('a socket silent during a live game is replaced; pings keep it (task 43.13, P2-09)', async () => {
        vi.stubGlobal('fetch', vi.fn().mockResolvedValue(ticketOk()));
        gameSocket.connect('jwt');
        await flush();
        const first = FakeWebSocket.instances[0];
        first.open();
        gameSocket.setLiveGame(true);
        for (let i = 0; i < 6; i += 1) {                    // half a minute of pings every 5 s: the socket stays
            await vi.advanceTimersByTimeAsync(5_000);
            first.onmessage?.({data: JSON.stringify({event: 'ping', n: `p${i}`})});
        }
        expect(FakeWebSocket.instances).toHaveLength(1);
        await vi.advanceTimersByTimeAsync(HALF_OPEN_MS + 4_000);   // then silence: half-open
        await vi.advanceTimersByTimeAsync(10_000);                // the reconnect pause
        expect(FakeWebSocket.instances.length).toBeGreaterThan(1);
        FakeWebSocket.instances[FakeWebSocket.instances.length - 1].onclose?.({code: 1006});
    });

    it('a live game the server does not ping stops the watchdog after two replacements (review of #828)', async () => {
        vi.stubGlobal('fetch', vi.fn().mockResolvedValue(ticketOk()));
        gameSocket.connect('jwt');
        await flush();
        FakeWebSocket.instances[0].open();
        gameSocket.setLiveGame(true);
        for (let round = 0; round < 5; round += 1) {          // silence, a replacement, the new socket opens - again
            const before = FakeWebSocket.instances.length;
            await vi.advanceTimersByTimeAsync(HALF_OPEN_MS + 4_000);
            // The reconnect pause: the new socket opens as soon as it is there.
            for (let waited = 0; waited < 10_000 && FakeWebSocket.instances.length === before; waited += 500) {
                await vi.advanceTimersByTimeAsync(500);
            }
            FakeWebSocket.instances[FakeWebSocket.instances.length - 1].open();
        }
        expect(FakeWebSocket.instances).toHaveLength(3);      // the first and two replacements, then it gives up
        FakeWebSocket.instances[2].onclose?.({code: 1006});
    });

    it('the connection state: online when open, reconnecting after a drop, offline without network, at once back', async () => {
        vi.stubGlobal('fetch', vi.fn().mockResolvedValue(ticketOk()));
        const states: string[] = [];
        const onState = (data: { state: string }) => states.push(data.state);
        gameSocket.on(CONNECTION_STATE_EVENT, onState);
        gameSocket.connect('jwt');
        await flush();
        FakeWebSocket.instances[0].open();
        FakeWebSocket.instances[0].onclose?.({code: 1006});
        window.dispatchEvent(new Event('offline'));
        window.dispatchEvent(new Event('online'));          // back online: no waiting for the reconnect pause
        await flush();
        FakeWebSocket.instances[FakeWebSocket.instances.length - 1].open();
        expect(states).toEqual(['online', 'reconnecting', 'offline', 'reconnecting', 'online']);
        // A short loss that left the socket open: back online at once, no reconnect.
        window.dispatchEvent(new Event('offline'));
        window.dispatchEvent(new Event('online'));
        expect(states.slice(-2)).toEqual(['offline', 'online']);
        gameSocket.off(CONNECTION_STATE_EVENT, onState);
    });

    it('a hung handshake shows the connection lost until the next socket opens (task 39.186)', async () => {
        vi.stubGlobal('fetch', vi.fn().mockResolvedValue(ticketOk()));
        gameSocket.connect('jwt');
        await flush();
        FakeWebSocket.instances[0].open();                   // online
        gameSocket.disconnect();                             // signed out and in again: the new handshake hangs
        const states: string[] = [];
        const onState = (data: {state: string}) => states.push(data.state);
        gameSocket.on(CONNECTION_STATE_EVENT, onState);
        gameSocket.connect('jwt');
        await flush();
        await vi.advanceTimersByTimeAsync(WS_OPEN_TIMEOUT_MS);
        expect(states).toEqual(['reconnecting']);
        await vi.advanceTimersByTimeAsync(1_500);            // the reconnect pause (Math.random is 1)
        FakeWebSocket.instances[FakeWebSocket.instances.length - 1].open();
        expect(states).toEqual(['reconnecting', 'online']);
        gameSocket.off(CONNECTION_STATE_EVENT, onState);
    });

    it('handshakes that hang in a row are replaced after a growing pause, as refused attempts are (task 39.186)', async () => {
        vi.stubGlobal('fetch', vi.fn().mockResolvedValue(ticketOk()));
        gameSocket.connect('jwt');
        await flush();
        FakeWebSocket.instances[0].close = () => {
            throw new Error('a handshake this stuck refuses even the close');
        };
        window.dispatchEvent(new Event('online'));           // the browser is back: connect() leaves a connecting socket
        await flush();
        expect(FakeWebSocket.instances).toHaveLength(1);
        // Math.random is 1: each pause is exactly 1.5 s, doubled for every failure in a row.
        await vi.advanceTimersByTimeAsync(WS_OPEN_TIMEOUT_MS + 1_499);
        expect(FakeWebSocket.instances).toHaveLength(1);
        await vi.advanceTimersByTimeAsync(1);
        expect(FakeWebSocket.instances).toHaveLength(2);
        await vi.advanceTimersByTimeAsync(WS_OPEN_TIMEOUT_MS + 2_999);
        expect(FakeWebSocket.instances).toHaveLength(2);
        await vi.advanceTimersByTimeAsync(1);
        expect(FakeWebSocket.instances).toHaveLength(3);
        FakeWebSocket.instances[2].open();
    });

    it('a message goes to subscribers by event name and to the "*" subscriber; after off — it does not arrive', async () => {
        vi.stubGlobal('fetch', vi.fn().mockResolvedValue(ticketOk()));
        const named = vi.fn();
        const all = vi.fn();
        gameSocket.on('move_made', named);
        gameSocket.on('*', all);
        gameSocket.connect('jwt');
        await flush();
        const ws = FakeWebSocket.instances[0];
        ws.open();
        ws.onmessage?.({data: JSON.stringify({event: 'move_made', san: 'e4'})});
        ws.onmessage?.({data: JSON.stringify({event: 'clock_update'})});
        expect(named).toHaveBeenCalledTimes(1);
        expect(all).toHaveBeenCalledTimes(2);
        gameSocket.off('move_made', named);
        gameSocket.off('*', all);
        gameSocket.off('unknown_event', named);
        ws.onmessage?.({data: JSON.stringify({event: 'move_made'})});
        expect(named).toHaveBeenCalledTimes(1);
    });

    it('a server ping is answered with pong at once and reaches no listener (task 35.9a)', async () => {
        vi.stubGlobal('fetch', vi.fn().mockResolvedValue(ticketOk()));
        const all = vi.fn();
        gameSocket.on('*', all);
        gameSocket.connect('jwt');
        await flush();
        const ws = FakeWebSocket.instances[0];
        ws.open();
        ws.onmessage?.({data: JSON.stringify({event: 'ping', n: 'abc123'})});
        expect(JSON.parse(ws.sent[ws.sent.length - 1])).toEqual({action: 'pong', v: PROTOCOL_VERSION, n: 'abc123'});
        expect(all).not.toHaveBeenCalled();
        gameSocket.off('*', all);
    });

    it('a listener that throws does not keep the event from the others, and the log names the event (task 39.30)', async () => {
        vi.stubGlobal('fetch', vi.fn().mockResolvedValue(ticketOk()));
        const broken = vi.fn(() => {
            throw new Error('a bug in one panel');
        });
        const after = vi.fn();
        const all = vi.fn();
        gameSocket.on('move_made', broken);
        gameSocket.on('move_made', after);
        gameSocket.on('*', all);
        gameSocket.connect('jwt');
        await flush();
        const ws = FakeWebSocket.instances[0];
        ws.open();
        ws.onmessage?.({data: JSON.stringify({event: 'move_made', san: 'e4'})});
        expect(after).toHaveBeenCalledOnce();
        expect(all).toHaveBeenCalledOnce();
        expect(console.error).toHaveBeenCalledWith('WebSocket listener failed for event', 'move_made', expect.any(Error));
        gameSocket.off('move_made', broken);
        gameSocket.off('move_made', after);
        gameSocket.off('*', all);
    });

    async function connectingSocket() {
        vi.stubGlobal('fetch', vi.fn().mockResolvedValue(ticketOk()));
        gameSocket.connect('jwt');
        await flush();
        return FakeWebSocket.instances[0];   // still connecting: actions wait in the queue
    }
    const sentActions = (ws: FakeWebSocket) => ws.sent.map((m: string) => JSON.parse(m));
    /**
     * The network is back after a long wait. A handshake that hangs is given up after WS_OPEN_TIMEOUT_MS and the next
     * attempt follows a growing pause (task 39.186), so the socket that opens is the one the client holds by then: the
     * browser's 'online' starts an attempt at once when none is under way, and that socket opens.
     */
    async function connectionBack() {
        await flush();
        window.dispatchEvent(new Event('online'));
        await flush();
        const socket = FakeWebSocket.instances[FakeWebSocket.instances.length - 1];
        socket.open();
        return socket;
    }

    it('a chat line that waited too long is not sent on reconnect; a fresh one is (task 39.31)', async () => {
        await connectingSocket();
        gameSocket.send('chat', {text: 'old'});
        await vi.advanceTimersByTimeAsync(PENDING_MAX_AGE_MS + 1);
        gameSocket.send('chat', {text: 'fresh'});
        const back = await connectionBack();
        expect(sentActions(back).map((m) => m.text)).toEqual(['fresh']);
    });

    it('a seek or a challenge queued long ago is not sent and is reported; a fresh one and in-game actions are (task 39.71)', async () => {
        await connectingSocket();
        const expired: unknown[] = [];
        const listener = (data: {action?: unknown}) => expired.push(data.action);
        gameSocket.on(ACTION_EXPIRED_EVENT, listener);
        gameSocket.send('join_queue', {time_control: '3+2'});
        gameSocket.send('accept_challenge', {target_user_id: 7});
        gameSocket.send('make_move', {game_id: 5, move: 'e2e4'});
        await vi.advanceTimersByTimeAsync(LOBBY_ACTION_MAX_AGE_MS + 1);
        gameSocket.send('spectate_game', {game_id: 9});
        const back = await connectionBack();
        gameSocket.off(ACTION_EXPIRED_EVENT, listener);
        expect(sentActions(back).map((m) => m.action)).toEqual(['make_move', 'spectate_game']);
        expect(expired).toEqual(['join_queue', 'accept_challenge']);
    });

    it('a second seek while offline replaces the waiting one: nothing expires, one seek goes out (task 39.71)', async () => {
        await connectingSocket();
        const expired: unknown[] = [];
        const listener = (data: {action?: unknown}) => expired.push(data.action);
        gameSocket.on(ACTION_EXPIRED_EVENT, listener);
        gameSocket.send('join_queue', {time_control: '3+2'});
        gameSocket.send('leave_queue');
        await vi.advanceTimersByTimeAsync(LOBBY_ACTION_MAX_AGE_MS + 1);
        gameSocket.send('join_queue', {time_control: '5+0'});
        const back = await connectionBack();
        gameSocket.off(ACTION_EXPIRED_EVENT, listener);
        expect(expired).toEqual([]);
        expect(sentActions(back).map((m) => [m.action, m.time_control])).toEqual([['leave_queue', undefined], ['join_queue', '5+0']]);
    });

    it('a lobby action survives a short drop (task 39.71)', async () => {
        await connectingSocket();
        gameSocket.send('join_queue', {time_control: '3+2'});
        await vi.advanceTimersByTimeAsync(LOBBY_ACTION_MAX_AGE_MS - 1);
        const back = await connectionBack();
        expect(sentActions(back).map((m) => m.action)).toEqual(['join_queue']);
    });

    it('a move, a resignation and a draw answer are never dropped, however long the wait (task 39.31)', async () => {
        await connectingSocket();
        gameSocket.send('make_move', {game_id: 5, move: 'e2e4'});
        gameSocket.send('resign', {game_id: 5});
        gameSocket.send('accept_draw', {game_id: 5});
        await vi.advanceTimersByTimeAsync(PENDING_MAX_AGE_MS * 3);
        for (let i = 0; i < MAX_PENDING_MESSAGES + 5; i += 1) gameSocket.send('chat', {text: `line ${i}`});
        const back = await connectionBack();
        const actions = sentActions(back).map((m) => m.action);
        expect(actions.slice(0, 3)).toEqual(['make_move', 'resign', 'accept_draw']);
    });

    it('at most MAX_PENDING_MESSAGES chat lines wait: a newer one pushes the oldest out (task 39.31)', async () => {
        const ws = await connectingSocket();
        for (let i = 0; i < MAX_PENDING_MESSAGES + 5; i += 1) gameSocket.send('chat', {text: `line ${i}`});
        ws.open();
        const texts = sentActions(ws).map((m) => m.text);
        expect(texts).toHaveLength(MAX_PENDING_MESSAGES);
        expect(texts[0]).toBe('line 5');
        expect(texts[texts.length - 1]).toBe(`line ${MAX_PENDING_MESSAGES + 4}`);
    });

    it('invalid JSON does not break receiving and is written to the console', async () => {
        vi.stubGlobal('fetch', vi.fn().mockResolvedValue(ticketOk()));
        gameSocket.connect('jwt');
        await flush();
        const ws = FakeWebSocket.instances[0];
        ws.open();
        ws.onmessage?.({data: '{not json'});
        ws.onerror?.(new Event('error'));
        expect(console.error).toHaveBeenCalled();
    });

    it('a frame that is not an object reaches no listener; the next one does (task 48.16)', async () => {
        vi.stubGlobal('fetch', vi.fn().mockResolvedValue(ticketOk()));
        gameSocket.connect('jwt');
        await flush();
        const ws = FakeWebSocket.instances[0];
        ws.open();
        const all = vi.fn();
        gameSocket.on('*', all);
        ws.onmessage?.({data: 'null'});
        ws.onmessage?.({data: '"move_made"'});
        expect(all).not.toHaveBeenCalled();
        expect(console.error).toHaveBeenCalledWith('WebSocket frame is not an object');
        ws.onmessage?.({data: JSON.stringify({event: 'move_made', san: 'e4'})});
        expect(all).toHaveBeenCalledWith({event: 'move_made', san: 'e4'});
        gameSocket.off('*', all);
    });

    it('messages without a connection wait in the queue and go out after opening; into an open socket — at once', async () => {
        vi.stubGlobal('fetch', vi.fn().mockResolvedValue(ticketOk()));
        gameSocket.connect('jwt');
        gameSocket.send('join_queue', {base: 3});
        await flush();
        const ws = FakeWebSocket.instances[0];
        expect(ws.sent).toEqual([]);
        ws.open();
        // Every message carries the protocol version (task 35.9).
        expect(ws.sent).toEqual([JSON.stringify({action: 'join_queue', v: PROTOCOL_VERSION, base: 3})]);
        gameSocket.send('leave_queue');
        expect(ws.sent).toHaveLength(2);
    });

    it('a repeated connect on an open or connecting socket does not open a second one', async () => {
        vi.stubGlobal('fetch', vi.fn().mockResolvedValue(ticketOk()));
        gameSocket.connect('jwt');
        gameSocket.connect('jwt');  // the ticket request is in progress
        await flush();
        gameSocket.connect('jwt');  // the socket is in the CONNECTING state
        gameSocket.connect('');     // an empty token is ignored
        expect(FakeWebSocket.instances).toHaveLength(1);
    });

    it('without login send sends nothing and writes an error', () => {
        clearToken();
        gameSocket.send('ping');
        expect(console.error).toHaveBeenCalled();
        expect(FakeWebSocket.instances).toHaveLength(0);
    });

    it('a connection drop: reconnecting after 1.5 s; a normal close 1000 — without it', async () => {
        vi.stubGlobal('fetch', vi.fn().mockResolvedValue(ticketOk()));
        gameSocket.connect('jwt');
        await flush();
        FakeWebSocket.instances[0].onclose?.({code: 1006});
        await vi.advanceTimersByTimeAsync(1500);
        expect(FakeWebSocket.instances).toHaveLength(2);
        FakeWebSocket.instances[1].onclose?.({code: 1000});
        await vi.advanceTimersByTimeAsync(5000);
        expect(FakeWebSocket.instances).toHaveLength(2);
    });

    it('the server restart close 1012: a reconnect from 100 ms on, failures retried from 250 ms on for 3 s, then the usual pause', async () => {
        // Task 39.131: an update's old API closes its sockets with 1012 once the new one serves, and a player to move
        // loses every second the client waits. Task 39.137: an attempt that fails meanwhile is retried within half a
        // second for QUICK_WINDOW_MS; past it the usual pause comes back, doubled once for the whole window (1.5 s at the
        // bottom of its spread), not once for every quick attempt.
        const fetchMock = vi.fn()
            .mockResolvedValueOnce(ticketOk())
            .mockResolvedValue({ok: false, status: 502});
        vi.stubGlobal('fetch', fetchMock);
        vi.spyOn(Math, 'random').mockReturnValue(0);           // the bottom of every spread
        gameSocket.connect('jwt');
        await flush();
        answerThenClose(FakeWebSocket.instances[0], 1012);
        await vi.advanceTimersByTimeAsync(99);
        expect(fetchMock).toHaveBeenCalledTimes(1);
        await vi.advanceTimersByTimeAsync(1);
        expect(fetchMock).toHaveBeenCalledTimes(2);            // 100 ms after the close
        await vi.advanceTimersByTimeAsync(249);
        expect(fetchMock).toHaveBeenCalledTimes(2);
        await vi.advanceTimersByTimeAsync(1);
        expect(fetchMock).toHaveBeenCalledTimes(3);            // 250 ms after the failure
        await vi.advanceTimersByTimeAsync(2_750);              // 3.1 s after the close: attempts every 250 ms up to here
        expect(fetchMock).toHaveBeenCalledTimes(14);
        await vi.advanceTimersByTimeAsync(1_499);
        expect(fetchMock).toHaveBeenCalledTimes(14);
        await vi.advanceTimersByTimeAsync(1);
        expect(fetchMock).toHaveBeenCalledTimes(15);           // the window is over: 1.5 s
        expect(FakeWebSocket.instances).toHaveLength(1);
    });

    it('a restart close: the reconnect by 600 ms at the latest, and once a minute - a second one waits the usual pause', async () => {
        // Task 39.131 (review): the sockets of a whole API spread over half a second, and a server or proxy that closes
        // with 1012 after every answer is not asked again every half second without end.
        vi.stubGlobal('fetch', vi.fn().mockResolvedValue(ticketOk()));     // Math.random is 1: the top of every spread
        const answerThenRestart = (socket: FakeWebSocket) => {
            if (socket.readyState !== FakeWebSocket.OPEN) socket.open();
            socket.onmessage?.({data: JSON.stringify({event: 'noop'})});    // the server answered: the backoff starts over
            socket.onclose?.({code: 1012});
        };
        gameSocket.connect('jwt');
        await flush();
        answerThenRestart(FakeWebSocket.instances[0]);
        await vi.advanceTimersByTimeAsync(599);
        expect(FakeWebSocket.instances).toHaveLength(1);
        await vi.advanceTimersByTimeAsync(1);
        expect(FakeWebSocket.instances).toHaveLength(2);

        answerThenRestart(FakeWebSocket.instances[1]);                     // again at once: a loop, not an update
        await vi.advanceTimersByTimeAsync(1499);
        expect(FakeWebSocket.instances).toHaveLength(2);
        await vi.advanceTimersByTimeAsync(1);
        expect(FakeWebSocket.instances).toHaveLength(3);

        FakeWebSocket.instances[2].open();                                 // the new socket opens at once
        await vi.advanceTimersByTimeAsync(60_000);                         // a minute on, a restart close is quick again
        answerThenRestart(FakeWebSocket.instances[2]);
        await vi.advanceTimersByTimeAsync(600);
        expect(FakeWebSocket.instances).toHaveLength(4);
    });

    /** A socket that opened and heard the server - the backoff and an open quick window end - and then closes. */
    const answerThenClose = (socket: FakeWebSocket, code: number) => {
        if (socket.readyState !== FakeWebSocket.OPEN) socket.open();
        socket.onmessage?.({data: JSON.stringify({event: 'noop'})});
        socket.onclose?.({code});
    };

    it('a drop outside a live game waits the usual pause; during one it is back from 100 ms on while nginx restarts', async () => {
        // Task 39.137: an update's new nginx replaces the old one, which drops every socket without a close frame, and
        // listens again within a second or so: the first attempt may be refused, and a player to move pays the wait.
        const fetchMock = vi.fn()
            .mockResolvedValueOnce(ticketOk())
            .mockResolvedValueOnce(ticketOk())
            .mockRejectedValueOnce(new TypeError('Failed to fetch'))     // nothing listens yet
            .mockRejectedValueOnce(new TypeError('Failed to fetch'))
            .mockResolvedValue(ticketOk());
        vi.stubGlobal('fetch', fetchMock);
        vi.spyOn(Math, 'random').mockReturnValue(0);
        gameSocket.connect('jwt');
        await flush();
        answerThenClose(FakeWebSocket.instances[0], 1006);     // no game on the board: nothing to hurry for
        await vi.advanceTimersByTimeAsync(749);
        expect(FakeWebSocket.instances).toHaveLength(1);
        await vi.advanceTimersByTimeAsync(1);
        expect(FakeWebSocket.instances).toHaveLength(2);       // 0.75 s, the usual pause at the bottom of its spread

        gameSocket.setLiveGame(true);
        answerThenClose(FakeWebSocket.instances[1], 1006);
        await vi.advanceTimersByTimeAsync(99);
        expect(fetchMock).toHaveBeenCalledTimes(2);
        await vi.advanceTimersByTimeAsync(1);
        expect(fetchMock).toHaveBeenCalledTimes(3);            // 100 ms: refused
        await vi.advanceTimersByTimeAsync(250);
        expect(fetchMock).toHaveBeenCalledTimes(4);            // 350 ms: refused
        await vi.advanceTimersByTimeAsync(249);
        expect(FakeWebSocket.instances).toHaveLength(2);
        await vi.advanceTimersByTimeAsync(1);
        expect(FakeWebSocket.instances).toHaveLength(3);       // 600 ms: back
    });

    it('an update closes a live game socket twice, the API then nginx: both quick, a third drop in the minute is not', async () => {
        // Task 39.137: each cause opens its window at most once a minute - the API's 1012 and nginx's drop come seconds
        // apart in one update (scripts/deploy/update.sh), while a connection that keeps dropping is not hurried again.
        vi.stubGlobal('fetch', vi.fn().mockResolvedValue(ticketOk()));
        vi.spyOn(Math, 'random').mockReturnValue(0);
        gameSocket.connect('jwt');
        await flush();
        gameSocket.setLiveGame(true);
        answerThenClose(FakeWebSocket.instances[0], 1012);     // the old API stops
        await vi.advanceTimersByTimeAsync(100);
        expect(FakeWebSocket.instances).toHaveLength(2);
        const second = FakeWebSocket.instances[1];
        second.open();                                          // the new API takes the socket at once and pings the game
        for (let i = 0; i < 4; i += 1) {
            await vi.advanceTimersByTimeAsync(5_000);
            second.onmessage?.({data: JSON.stringify({event: 'ping', n: `p${i}`})});
        }
        answerThenClose(second, 1006);                          // the old nginx stops
        await vi.advanceTimersByTimeAsync(100);
        expect(FakeWebSocket.instances).toHaveLength(3);
        answerThenClose(FakeWebSocket.instances[2], 1006);     // and again: not an update
        await vi.advanceTimersByTimeAsync(749);
        expect(FakeWebSocket.instances).toHaveLength(3);
        await vi.advanceTimersByTimeAsync(1);
        expect(FakeWebSocket.instances).toHaveLength(4);
    });

    it('a socket refused after its ticket ends the window and opens none: the usual pause, and both causes stay free', async () => {
        // Review of 39.137: every such attempt spends a ticket of the limit all of the player's tabs share
        // (RATE_LIMIT_WS_TICKETS), and hurrying cannot help a server that issues tickets but refuses the socket.
        const fetchMock = vi.fn()
            .mockResolvedValueOnce(ticketOk())
            .mockResolvedValueOnce(ticketOk())
            .mockResolvedValueOnce({ok: false, status: 502})
            .mockResolvedValue(ticketOk());
        vi.stubGlobal('fetch', fetchMock);
        vi.spyOn(Math, 'random').mockReturnValue(0);
        gameSocket.connect('jwt');
        await flush();
        gameSocket.setLiveGame(true);
        answerThenClose(FakeWebSocket.instances[0], 1012);     // the window opens: until 3 s
        await vi.advanceTimersByTimeAsync(100);
        FakeWebSocket.instances[1].onclose?.({code: 1006});    // refused before the server speaks: the window ends
        await vi.advanceTimersByTimeAsync(1_499);
        expect(fetchMock).toHaveBeenCalledTimes(2);
        await vi.advanceTimersByTimeAsync(1);
        expect(fetchMock).toHaveBeenCalledTimes(3);            // 1.6 s: the usual pause (doubled for the window); 502
        await vi.advanceTimersByTimeAsync(2_999);              // inside the old 3 s, yet no quick retry
        expect(fetchMock).toHaveBeenCalledTimes(3);
        await vi.advanceTimersByTimeAsync(1);
        expect(FakeWebSocket.instances).toHaveLength(3);       // doubled again: 3 s
        await vi.advanceTimersByTimeAsync(20_000);
        answerThenClose(FakeWebSocket.instances[2], 1006);     // nginx's drop: its own window is still free
        await vi.advanceTimersByTimeAsync(100);
        expect(FakeWebSocket.instances).toHaveLength(4);
    });

    it('a drop during a live game: at the top of the spreads the attempt comes by 600 ms and a failed one is retried by 500 ms', async () => {
        const fetchMock = vi.fn()
            .mockResolvedValueOnce(ticketOk())
            .mockRejectedValueOnce(new TypeError('Failed to fetch'))
            .mockResolvedValue(ticketOk());
        vi.stubGlobal('fetch', fetchMock);                     // Math.random is 1: the top of every spread
        gameSocket.connect('jwt');
        await flush();
        gameSocket.setLiveGame(true);
        answerThenClose(FakeWebSocket.instances[0], 1006);
        await vi.advanceTimersByTimeAsync(599);
        expect(fetchMock).toHaveBeenCalledTimes(1);
        await vi.advanceTimersByTimeAsync(1);
        expect(fetchMock).toHaveBeenCalledTimes(2);            // 600 ms: refused
        await vi.advanceTimersByTimeAsync(499);
        expect(fetchMock).toHaveBeenCalledTimes(2);
        await vi.advanceTimersByTimeAsync(1);
        expect(FakeWebSocket.instances).toHaveLength(2);       // 500 ms later: back
    });

    it('a forced sign-out frees both causes for whoever signs in next', async () => {
        let tickets = 0;
        vi.stubGlobal('fetch', vi.fn(async (url: string) => {
            if (String(url).endsWith('/auth/refresh')) return {ok: false, status: 401};   // the session is gone
            tickets += 1;
            return tickets === 2 ? {ok: false, status: 401} : ticketOk();
        }));
        vi.spyOn(Math, 'random').mockReturnValue(0);
        gameSocket.connect('jwt');
        await flush();
        gameSocket.setLiveGame(true);
        answerThenClose(FakeWebSocket.instances[0], 1006);     // spends the drop cause
        await vi.advanceTimersByTimeAsync(100);                // the ticket answers 401, the refresh fails: signed out
        await flush();
        setToken('jwt-b');
        gameSocket.connect('jwt-b');
        await flush();
        answerThenClose(FakeWebSocket.instances[1], 1006);
        await vi.advanceTimersByTimeAsync(100);
        expect(FakeWebSocket.instances).toHaveLength(3);       // quick: the cause is free again
    });

    it('a 429 inside a quick window is not hurried: the limit pause, then the usual one', async () => {
        const fetchMock = vi.fn()
            .mockResolvedValueOnce(ticketOk())
            .mockResolvedValueOnce({ok: false, status: 429})
            .mockResolvedValueOnce({ok: false, status: 502})
            .mockResolvedValue(ticketOk());
        vi.stubGlobal('fetch', fetchMock);
        vi.spyOn(Math, 'random').mockReturnValue(0);
        gameSocket.connect('jwt');
        await flush();
        gameSocket.setLiveGame(true);
        answerThenClose(FakeWebSocket.instances[0], 1006);
        await vi.advanceTimersByTimeAsync(100);
        expect(fetchMock).toHaveBeenCalledTimes(2);            // 429
        await vi.advanceTimersByTimeAsync(14_999);
        expect(fetchMock).toHaveBeenCalledTimes(2);
        await vi.advanceTimersByTimeAsync(1);
        expect(fetchMock).toHaveBeenCalledTimes(3);            // 15 s later: 502, long past the window
        await vi.advanceTimersByTimeAsync(2_999);
        expect(fetchMock).toHaveBeenCalledTimes(3);
        await vi.advanceTimersByTimeAsync(1);
        expect(fetchMock).toHaveBeenCalledTimes(4);            // the usual pause, doubled twice: 3 s at the bottom
    });

    it('a 429 on ticket issue — a retry after 15 s, another failure in a row — after 1.5 s doubled to 3 s', async () => {
        const fetchMock = vi.fn()
            .mockResolvedValueOnce({ok: false, status: 429})
            .mockResolvedValueOnce({ok: false, status: 500})
            .mockResolvedValue(ticketOk());
        vi.stubGlobal('fetch', fetchMock);
        gameSocket.connect('jwt');
        await flush();
        expect(fetchMock).toHaveBeenCalledTimes(1);
        await vi.advanceTimersByTimeAsync(1500);
        expect(fetchMock).toHaveBeenCalledTimes(1);
        await vi.advanceTimersByTimeAsync(13500);
        expect(fetchMock).toHaveBeenCalledTimes(2);
        await vi.advanceTimersByTimeAsync(1500);
        expect(fetchMock).toHaveBeenCalledTimes(2);  // the second failure in a row waits twice as long
        await vi.advanceTimersByTimeAsync(1500);
        expect(fetchMock).toHaveBeenCalledTimes(3);
        expect(FakeWebSocket.instances).toHaveLength(1);
    });

    it('a message sent during the 429 pause waits in the queue and asks for no ticket (audit 39.256)', async () => {
        const fetchMock = vi.fn()
            .mockResolvedValueOnce({ok: false, status: 429})
            .mockResolvedValue(ticketOk());
        vi.stubGlobal('fetch', fetchMock);
        gameSocket.connect('jwt');
        await flush();
        expect(fetchMock).toHaveBeenCalledTimes(1);
        gameSocket.send('chat_message', {game_id: 5, text: 'one'});     // clicks during the pause
        await vi.advanceTimersByTimeAsync(5000);
        gameSocket.send('chat_message', {game_id: 5, text: 'two'});
        await flush();
        expect(fetchMock).toHaveBeenCalledTimes(1);                     // no new ticket request extends the block
        await vi.advanceTimersByTimeAsync(10000);                       // the pause ends: one request, the socket opens
        expect(fetchMock).toHaveBeenCalledTimes(2);
        expect(FakeWebSocket.instances).toHaveLength(1);
        // After the pause a send connects again as usual (another 429 aside): the pause is over.
        FakeWebSocket.instances[0].onclose?.({code: 1006});
        gameSocket.send('chat_message', {game_id: 5, text: 'three'});
        await flush();
        expect(FakeWebSocket.instances).toHaveLength(2);
    });

    it('a connect that cuts the 429 pause short ends it: a later send connects (audit 39.256, review)', async () => {
        const fetchMock = vi.fn()
            .mockResolvedValueOnce({ok: false, status: 429})
            .mockResolvedValue(ticketOk());
        vi.stubGlobal('fetch', fetchMock);
        gameSocket.connect('jwt');
        await flush();
        gameSocket.connect('jwt');                                      // the app connects again within the pause
        await flush();
        expect(FakeWebSocket.instances).toHaveLength(1);
        FakeWebSocket.instances[0].onclose?.({code: 1000});             // a close that schedules no reconnect
        gameSocket.send('chat_message', {game_id: 5, text: 'hi'});
        await flush();
        expect(FakeWebSocket.instances).toHaveLength(2);
    });

    it('a new connect cancels the scheduled reconnect', async () => {
        const fetchMock = vi.fn().mockResolvedValue(ticketOk());
        vi.stubGlobal('fetch', fetchMock);
        gameSocket.connect('jwt');
        await flush();
        FakeWebSocket.instances[0].onclose?.({code: 1006});
        gameSocket.connect('jwt');
        await flush();
        expect(FakeWebSocket.instances).toHaveLength(2);
        await vi.advanceTimersByTimeAsync(3000);
        expect(FakeWebSocket.instances).toHaveLength(2);
    });
});
