// A move without an answer is never lost (task 39.67, cold audit 12.12): a make_move written to a socket that died
// (closed, or half-open - still reading OPEN) goes out again, once, on the next socket; the server applies a command_id
// once (websockets._make_move, move_ack). Answered moves - by move_made, move_ack or a refusal with their command_id
// (a refusal of another tab's move is not this one's), a newer position, game_over - are not sent again; a move queued
// while offline goes out once; a move waiting for its answer makes a silent socket count as dead sooner; logout forgets
// them; the list is bounded; a jump of the system clock changes no silence (task 39.73). A refusal that answers one of
// this tab's waiting moves is remembered by its command id before any listener runs (wasRefused, task 39.185). A
// socket whose handshake hangs is given up after WS_OPEN_TIMEOUT_MS, and the queued move goes out on the next one
// (task 39.186). Game actions are kept the same way (task 39.188): a standing one goes out again at once, a draw action
// after the snapshot of the same position; only the action's own acknowledgement or refusal (by its command id) answers
// it, never a frame that crossed it (task 39.195).

import {afterEach, beforeEach, describe, expect, it, vi} from 'vitest';
import {gameSocket, HALF_OPEN_MS, MAX_UNANSWERED_MOVES, MOVE_ANSWER_SILENCE_MS, WS_OPEN_TIMEOUT_MS} from '../gameSocket';
import {setToken} from '../authToken';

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
    /** The code close() was called with (1005 without one), null while it was not called. */
    closedWith: number | null = null;

    constructor(public url: string) {
        FakeWebSocket.instances.push(this);
    }

    send(msg: string) {
        this.sent.push(msg);
    }

    close(code?: number) {
        this.closedWith = code ?? 1005;
    }

    open() {
        this.readyState = FakeWebSocket.OPEN;
        this.onopen?.();
    }

    receive(data: object) {
        this.onmessage?.({data: JSON.stringify(data)});
    }
}

const ticketOk = () => ({ok: true, status: 200, json: async () => ({ticket: 't'})});
const latest = () => FakeWebSocket.instances[FakeWebSocket.instances.length - 1];
const moves = (socket: FakeWebSocket) => socket.sent.map((m) => JSON.parse(m)).filter((m) => m.action === 'make_move');
const move = (commandId: string, gameId = 7, version = 4) => ({
    game_id: gameId, move: 'e2e4', command_id: commandId, state_version: version, ply: 0,
});

async function openSocket(): Promise<FakeWebSocket> {
    await vi.advanceTimersByTimeAsync(0);
    const socket = latest();
    socket.open();
    return socket;
}

/**
 * The clock runs until there are more than `count` sockets, at most `limitMs`. A socket a test opens comes up at once -
 * one left connecting past WS_OPEN_TIMEOUT_MS would be given up (task 39.186).
 */
async function untilSocketAfter(count: number, limitMs: number) {
    for (let waited = 0; waited < limitMs && FakeWebSocket.instances.length <= count; waited += 500) {
        await vi.advanceTimersByTimeAsync(500);
    }
}

/** The current socket drops (1006) and the next one opens after the reconnect pause. */
async function reconnect(): Promise<FakeWebSocket> {
    const before = FakeWebSocket.instances.length;
    latest().onclose?.({code: 1006});
    await vi.advanceTimersByTimeAsync(5_000);
    expect(FakeWebSocket.instances.length).toBeGreaterThan(before);
    return openSocket();
}

describe('gameSocket: a move without an answer is sent again (task 39.67)', () => {
    beforeEach(() => {
        vi.useFakeTimers();
        FakeWebSocket.instances = [];
        setToken('jwt');
        vi.stubGlobal('WebSocket', FakeWebSocket);
        vi.stubGlobal('fetch', vi.fn().mockResolvedValue(ticketOk()));
        vi.spyOn(console, 'warn').mockImplementation(() => undefined);
        vi.spyOn(console, 'error').mockImplementation(() => undefined);
        vi.spyOn(Math, 'random').mockReturnValue(1);
        gameSocket.connect('jwt');
    });

    afterEach(() => {
        gameSocket.disconnect();
        vi.useRealTimers();
        vi.restoreAllMocks();
        vi.unstubAllGlobals();
    });

    it('a move written to a half-open socket goes out again, once, on the replacement', async () => {
        const first = await openSocket();
        gameSocket.setLiveGame(true);
        gameSocket.send('make_move', move('c1'));
        expect(moves(first)).toHaveLength(1);                // written - and lost in the dead connection
        await untilSocketAfter(1, HALF_OPEN_MS + 14_000);    // silence, the watchdog replaces it, the reconnect pause
        const second = await openSocket();
        expect(moves(second)).toEqual([expect.objectContaining({command_id: 'c1', move: 'e2e4', state_version: 4})]);
        const third = await reconnect();                     // still unanswered: again, and still once per socket
        expect(moves(third).map((m) => m.command_id)).toEqual(['c1']);
    });

    it('a move whose socket closed before the answer goes out again before anything queued since', async () => {
        await openSocket();
        gameSocket.send('make_move', move('c1'));
        latest().onclose?.({code: 1006});
        gameSocket.send('offer_draw', {game_id: 7});         // queued while offline
        await vi.advanceTimersByTimeAsync(5_000);
        const second = await openSocket();
        const actions = second.sent.map((m) => JSON.parse(m).action);
        expect(actions).toEqual(['make_move', 'offer_draw']);
    });

    it('an answered move is not sent again: its move_made, a move_ack, a refusal, a newer position, game_over', async () => {
        const first = await openSocket();
        gameSocket.send('make_move', move('made'));
        first.receive({event: 'move_made', game_id: 7, command_id: 'made', state_version: 5});
        gameSocket.send('make_move', move('acked', 8));
        first.receive({event: 'move_ack', game_id: 8, command_id: 'acked', state_version: 5});
        gameSocket.send('make_move', move('refused', 9));
        first.receive({event: 'error', game_id: 9, reason: 'illegal_move', message: 'illegal_move'});
        gameSocket.send('make_move', move('passed', 10));
        first.receive({event: 'move_made', game_id: 10, command_id: 'other', state_version: 6});   // the game moved on
        gameSocket.send('make_move', move('ended', 11));
        first.receive({event: 'game_over', game_id: 11, result: '1-0'});
        gameSocket.send('make_move', move('limited', 12));
        first.receive({event: 'error', action: 'make_move', game_id: 12, code: 'rate_limited'});
        const second = await reconnect();
        expect(moves(second)).toEqual([]);
    });

    it('a move of another game or a refusal of another action leaves the waiting move alone', async () => {
        const first = await openSocket();
        gameSocket.send('make_move', move('c1'));
        first.receive({event: 'move_made', game_id: 8, command_id: 'x', state_version: 9});
        first.receive({event: 'error', action: 'offer_draw', game_id: 7, code: 'draw_offer_limit'});
        first.receive({event: 'move_made', game_id: 7, command_id: 'y', state_version: 4});   // not newer than sent
        const second = await reconnect();
        expect(moves(second).map((m) => m.command_id)).toEqual(['c1']);
    });

    it('a refusal names its move by command_id: another tab\'s refusal leaves this move waiting', async () => {
        const first = await openSocket();
        gameSocket.send('make_move', move('mine'));
        // A refusal of a move of another tab of the same player reaches every tab; its command id is not this one.
        first.receive({event: 'error', game_id: 7, command_id: 'other-tab', reason: 'version_mismatch'});
        first.receive({event: 'error', action: 'make_move', game_id: 7, command_id: 'other-tab', code: 'rate_limited'});
        expect(gameSocket.hasUnansweredMove(7)).toBe(true);
        // A failure of the handler (internal_error, db_busy) has neither action nor reason, only the command id.
        first.receive({event: 'error', game_id: 7, command_id: 'mine', code: 'internal_error'});
        expect(gameSocket.hasUnansweredMove(7)).toBe(false);
        const second = await reconnect();
        expect(moves(second)).toEqual([]);
    });

    it('a socket whose handshake hangs is given up after WS_OPEN_TIMEOUT_MS; the queued move goes out on the next one (task 39.186)', async () => {
        await vi.advanceTimersByTimeAsync(0);
        const hung = latest();                  // CONNECTING: the network switched right after the ticket
        gameSocket.send('make_move', move('queued'));
        expect(hung.sent).toEqual([]);
        await vi.advanceTimersByTimeAsync(WS_OPEN_TIMEOUT_MS - 1);
        expect(hung.closedWith).toBeNull();
        expect(FakeWebSocket.instances).toHaveLength(1);
        await vi.advanceTimersByTimeAsync(1);
        expect(hung.closedWith).not.toBeNull();
        // A failed attempt: the usual pause (RECONNECT_DELAY_MS, doubled once), then a new ticket and socket.
        await vi.advanceTimersByTimeAsync(3_000);
        expect(FakeWebSocket.instances).toHaveLength(2);
        const next = latest();
        next.open();
        expect(moves(next).map((m) => m.command_id)).toEqual(['queued']);
        // The given-up socket opening late changes nothing: it is no longer the socket.
        hung.open();
        expect(moves(hung)).toEqual([]);
        expect(gameSocket.hasUnansweredMove(7)).toBe(true);           // waits for its answer on the new socket
    });

    it('a socket the browser opened at the deadline, its open event still on the way, is kept (task 39.186)', async () => {
        await vi.advanceTimersByTimeAsync(0);
        const socket = latest();
        await vi.advanceTimersByTimeAsync(WS_OPEN_TIMEOUT_MS - 1);
        socket.readyState = FakeWebSocket.OPEN;              // open already; the open event is queued as a task
        await vi.advanceTimersByTimeAsync(1);
        expect(socket.closedWith).toBeNull();
        socket.open();
        gameSocket.send('make_move', move('m1'));
        expect(moves(socket).map((m) => m.command_id)).toEqual(['m1']);
        expect(FakeWebSocket.instances).toHaveLength(1);
    });

    it('signing out and in before a socket opens: the old deadline leaves the new socket alone (task 39.186)', async () => {
        await vi.advanceTimersByTimeAsync(0);
        const old = latest();
        await vi.advanceTimersByTimeAsync(3_000);
        gameSocket.disconnect();                             // the old socket is closed, its close event never comes
        gameSocket.connect('jwt');
        await vi.advanceTimersByTimeAsync(0);
        const current = latest();
        expect(current).not.toBe(old);
        await vi.advanceTimersByTimeAsync(WS_OPEN_TIMEOUT_MS - 3_000);   // the old socket's deadline passes
        expect(current.closedWith).toBeNull();
        current.open();
        gameSocket.send('make_move', move('m1'));
        expect(moves(current).map((m) => m.command_id)).toEqual(['m1']);
        expect(FakeWebSocket.instances).toHaveLength(2);
    });

    it('a socket that opens in time is never given up (task 39.186)', async () => {
        const socket = await openSocket();
        await vi.advanceTimersByTimeAsync(WS_OPEN_TIMEOUT_MS * 3);
        expect(socket.closedWith).toBeNull();
        expect(FakeWebSocket.instances).toHaveLength(1);
    });

    it("a refusal of this tab's own waiting move is known by its command id when the listeners run (task 39.185)", async () => {
        const first = await openSocket();
        const seen: [boolean, boolean][] = [];
        const listener = (data: Record<string, unknown>) => {
            seen.push([gameSocket.hasUnansweredMove(7), gameSocket.wasRefused(data.command_id)]);
        };
        gameSocket.on('error', listener);
        gameSocket.send('make_move', move('mine'));
        // Another tab's refused move reaches this tab too: not this tab's, and its own move still waits.
        first.receive({event: 'error', game_id: 7, command_id: 'other-tab', code: 'internal_error'});
        first.receive({event: 'error', game_id: 7, command_id: 'mine', code: 'internal_error'});
        // A move answered by move_made first: a late refusal of a copy of it is not a refusal of a waiting move.
        gameSocket.send('make_move', move('late', 7, 5));
        first.receive({event: 'move_made', game_id: 7, command_id: 'late', state_version: 6});
        first.receive({event: 'error', game_id: 7, command_id: 'late', code: 'db_busy'});
        gameSocket.off('error', listener);
        expect(seen).toEqual([[true, false], [false, true], [false, false]]);
        expect(gameSocket.wasRefused(undefined)).toBe(false);
        // Logout forgets them with the waiting moves.
        gameSocket.disconnect();
        expect(gameSocket.wasRefused('mine')).toBe(false);
    });

    it('another player signing in on this device forgets the waiting moves and the queued actions', async () => {
        await openSocket();
        gameSocket.send('make_move', move('c1'));
        latest().onclose?.({code: 1006});
        gameSocket.send('offer_draw', {game_id: 7});          // queued while offline
        gameSocket.connect('another-jwt');
        expect(gameSocket.hasUnansweredMove(7)).toBe(false);
        await vi.advanceTimersByTimeAsync(5_000);
        const next = await openSocket();
        expect(next.sent.map((m) => JSON.parse(m).action)).not.toContain('make_move');
        expect(next.sent.map((m) => JSON.parse(m).action)).not.toContain('offer_draw');
    });

    it('a move queued while offline goes out once when the socket opens', async () => {
        gameSocket.send('make_move', move('c1'));             // the socket is still connecting
        const first = await openSocket();
        expect(moves(first).map((m) => m.command_id)).toEqual(['c1']);
    });

    it('a waiting move makes a silent socket count as dead well before HALF_OPEN_MS', async () => {
        await openSocket();
        gameSocket.setLiveGame(true);
        gameSocket.send('make_move', move('c1'));
        await vi.advanceTimersByTimeAsync(MOVE_ANSWER_SILENCE_MS + 2_500);    // the watchdog ticks every 2 s
        expect(MOVE_ANSWER_SILENCE_MS + 2_500).toBeLessThan(HALF_OPEN_MS);
        await vi.advanceTimersByTimeAsync(5_000);                             // the reconnect pause
        expect(FakeWebSocket.instances).toHaveLength(2);
        const second = await openSocket();
        expect(moves(second).map((m) => m.command_id)).toEqual(['c1']);
    });

    it('a frame after the move means the socket lives: the answer may be slow, no early replacement', async () => {
        const first = await openSocket();
        gameSocket.setLiveGame(true);
        gameSocket.send('make_move', move('c1'));
        await vi.advanceTimersByTimeAsync(1_000);
        first.receive({event: 'ping', n: 'p'});
        await vi.advanceTimersByTimeAsync(MOVE_ANSWER_SILENCE_MS + 2_500);
        expect(FakeWebSocket.instances).toHaveLength(1);
    });

    it('a jump of the system clock neither replaces a healthy socket nor hides a dead one (task 39.73)', async () => {
        const first = await openSocket();
        gameSocket.setLiveGame(true);
        first.receive({event: 'ping', n: 'p'});
        vi.setSystemTime(Date.now() + 3_600_000);                       // NTP or a manual change: an hour forward
        await vi.advanceTimersByTimeAsync(2_500 + 5_000);               // a watchdog tick and a reconnect pause after it
        expect(FakeWebSocket.instances).toHaveLength(1);                // the healthy socket was kept
        first.receive({event: 'ping', n: 'p'});
        vi.setSystemTime(Date.now() - 7_200_000);                       // and two hours back
        await vi.advanceTimersByTimeAsync(HALF_OPEN_MS + 2_500);        // real silence: still found dead in time
        await vi.advanceTimersByTimeAsync(5_000);                       // the reconnect pause
        expect(FakeWebSocket.instances).toHaveLength(2);
    });

    it('logout forgets the waiting moves; the list keeps at most MAX_UNANSWERED_MOVES', async () => {
        await openSocket();
        for (let i = 0; i < MAX_UNANSWERED_MOVES + 3; i += 1) gameSocket.send('make_move', move(`c${i}`, 100 + i));
        let next = await reconnect();
        const resent = moves(next).map((m) => m.command_id);
        expect(resent).toHaveLength(MAX_UNANSWERED_MOVES);
        expect(resent[resent.length - 1]).toBe(`c${MAX_UNANSWERED_MOVES + 2}`);   // the newest are kept
        expect(gameSocket.hasUnansweredMove(100 + MAX_UNANSWERED_MOVES + 2)).toBe(true);

        gameSocket.disconnect();
        expect(gameSocket.hasUnansweredMove(100 + MAX_UNANSWERED_MOVES + 2)).toBe(false);
        gameSocket.connect('jwt');
        next = await openSocket();
        expect(moves(next)).toEqual([]);
    });
});

describe('gameSocket: a game action without an answer is kept like a move (task 39.188)', () => {
    const OPPONENT = 22;
    const ME = 11;
    const actions = (socket: FakeWebSocket) => socket.sent.map((m) => JSON.parse(m).action).filter((a) => a !== 'pong');
    /** The last message of this action written to the socket. */
    const sentOf = (socket: FakeWebSocket, action: string) =>
        socket.sent.map((m) => JSON.parse(m)).filter((m) => m.action === action).at(-1);
    /** The reconnect snapshot of game 7 (websockets._active_game_snapshot): its position and the standing offer. */
    const snapshot = (version: number, offerFrom: number | null) => ({
        event: 'match_found', game_id: 7, opponent_id: OPPONENT, state_version: version, draw_offer_from: offerFrom,
    });

    beforeEach(() => {
        vi.useFakeTimers();
        FakeWebSocket.instances = [];
        setToken('jwt');
        vi.stubGlobal('WebSocket', FakeWebSocket);
        vi.stubGlobal('fetch', vi.fn().mockResolvedValue(ticketOk()));
        vi.spyOn(console, 'warn').mockImplementation(() => undefined);
        vi.spyOn(console, 'error').mockImplementation(() => undefined);
        vi.spyOn(Math, 'random').mockReturnValue(1);
        gameSocket.connect('jwt');
    });

    afterEach(() => {
        gameSocket.disconnect();
        vi.useRealTimers();
        vi.restoreAllMocks();
        vi.unstubAllGlobals();
    });

    /** A socket that knows game 7 at version 4 (the opponent's move) and plays it live. */
    async function liveGame(): Promise<FakeWebSocket> {
        const first = await openSocket();
        gameSocket.setLiveGame(true);
        first.receive({event: 'move_made', game_id: 7, command_id: 'theirs', state_version: 4});
        return first;
    }

    /** The clock runs past MOVE_ANSWER_SILENCE_MS, the watchdog replaces the silent socket, the next one opens. */
    async function replacedAfterSilence(): Promise<FakeWebSocket> {
        await untilSocketAfter(1, MOVE_ANSWER_SILENCE_MS + 2_500 + 5_000);
        expect(FakeWebSocket.instances).toHaveLength(2);
        return openSocket();
    }

    it('S2: a resignation written to a half-open socket replaces it after MOVE_ANSWER_SILENCE_MS and goes out again at once', async () => {
        const first = await liveGame();
        gameSocket.send('resign', {game_id: 7});
        expect(actions(first)).toEqual(['resign']);              // written - and lost in the dead connection
        expect(MOVE_ANSWER_SILENCE_MS + 2_500 + 5_000).toBeLessThan(HALF_OPEN_MS + 5_000);
        const second = await replacedAfterSilence();
        expect(actions(second)).toEqual(['resign']);             // the server re-checks it: a finished game ignores it
        const third = await reconnect();                         // still no frame: again, once per socket
        expect(actions(third)).toEqual(['resign']);
    });

    it('a server without acknowledgements (a rolled-back API) refuses the command id: the action goes out plain, quietly', async () => {
        const first = await liveGame();
        const seen = vi.fn();
        gameSocket.on('error', seen);
        gameSocket.send('resign', {game_id: 7});
        first.receive({event: 'error', action: 'resign', game_id: 7, code: 'invalid_message',
            params: {action: 'resign', field: 'command_id'}});
        const sent = first.sent.map((m) => JSON.parse(m)).filter((m) => m.action === 'resign');
        expect(sent).toHaveLength(2);
        expect(sent[1]).not.toHaveProperty('command_id');       // the same resignation, as that server reads it
        expect(seen).not.toHaveBeenCalled();                     // no "reload the page" for the player
        expect(gameSocket.hasKeptAction(7, 'resign')).toBe(false);
        gameSocket.send('offer_draw', {game_id: 7});
        expect(JSON.parse(first.sent[first.sent.length - 1])).not.toHaveProperty('command_id');
        gameSocket.off('error', seen);
    });

    it('abort_game and claim_abandoned are kept and go out again at once, like a resignation', async () => {
        await liveGame();
        gameSocket.send('abort_game', {game_id: 7});
        gameSocket.send('claim_abandoned', {game_id: 7, claim: 'win'});
        const second = await reconnect();
        expect(second.sent.map((m) => JSON.parse(m)).filter((m) => m.action !== 'pong'))
            .toEqual([expect.objectContaining({action: 'abort_game'}), expect.objectContaining({action: 'claim_abandoned', claim: 'win'})]);
    });

    it('S5: a frame after the action keeps the socket; only the action\'s own acknowledgement answers it', async () => {
        const first = await liveGame();
        gameSocket.send('resign', {game_id: 7});
        await vi.advanceTimersByTimeAsync(MOVE_ANSWER_SILENCE_MS - 100);
        first.receive({event: 'ping', n: 'p'});                 // the socket lives: no early replacement
        await vi.advanceTimersByTimeAsync(MOVE_ANSWER_SILENCE_MS + 2_500);
        expect(FakeWebSocket.instances).toHaveLength(1);
        expect(gameSocket.hasKeptAction(7, 'resign')).toBe(true);   // a ping may have crossed it: not an answer
        first.receive({event: 'chat_message', game_id: 7, text: 'gg'});
        expect(gameSocket.hasKeptAction(7, 'resign')).toBe(true);   // nor a chat line already on its way (task 39.195)
        first.receive({event: 'action_ack', game_id: 7, command_id: 'another tab'});
        expect(gameSocket.hasKeptAction(7, 'resign')).toBe(true);   // another tab's action
        first.receive({event: 'action_ack', game_id: 7, command_id: sentOf(first, 'resign').command_id});
        expect(gameSocket.hasKeptAction(7, 'resign')).toBe(false);  // the server read it
        const second = await reconnect();
        expect(actions(second)).toEqual([]);
    });

    it('task 39.195: the opponent\'s move arriving after a resignation does not answer it; the dead socket resends it', async () => {
        const first = await liveGame();
        gameSocket.send('resign', {game_id: 7});
        const sent = sentOf(first, 'resign');
        expect(typeof sent.command_id).toBe('string');
        first.receive({event: 'move_made', game_id: 7, command_id: 'theirs-2', state_version: 5});   // was on its way
        expect(gameSocket.hasKeptAction(7, 'resign')).toBe(true);
        const second = await replacedAfterSilence();           // and the socket proves dead
        expect(second.sent.map((m) => JSON.parse(m)).filter((m) => m.action === 'resign'))
            .toEqual([expect.objectContaining({command_id: sent.command_id})]);   // the same command, sent again
    });

    it('an action sent again as the socket opens is not answered by that socket\'s greeting, snapshot, ping or drain warning', async () => {
        await liveGame();
        gameSocket.send('resign', {game_id: 7});
        const second = await reconnect();
        expect(actions(second)).toEqual(['resign']);
        second.receive({event: 'ping', n: 'p'});
        second.receive({event: 'connected', protocol_version: 2});
        second.receive(snapshot(4, null));
        second.receive({event: 'server_draining', deadline_ms: 1});
        expect(gameSocket.hasKeptAction(7, 'resign')).toBe(true);
        const third = await reconnect();                         // the second socket died right after it opened
        expect(actions(third)).toEqual(['resign']);
    });

    it('a repeated click keeps one copy of a game action, so waiting moves are not pushed out', async () => {
        await liveGame();
        gameSocket.send('make_move', move('c1', 7, 4));
        for (let i = 0; i < MAX_UNANSWERED_MOVES + 2; i += 1) gameSocket.send('resign', {game_id: 7});
        const second = await reconnect();
        expect(actions(second)).toEqual(['make_move', 'resign']);
    });

    it('S6: a move and a resignation kept together go out again in the order they were made', async () => {
        await liveGame();
        gameSocket.send('make_move', move('c1', 7, 4));
        gameSocket.send('resign', {game_id: 7});
        const second = await reconnect();
        expect(actions(second)).toEqual(['make_move', 'resign']);
    });

    it('S1: an accepted draw waits for the snapshot and goes out again once if the offer still stands at that position', async () => {
        const first = await liveGame();
        first.receive({event: 'draw_offered', game_id: 7, player_id: OPPONENT});
        gameSocket.send('accept_draw', {game_id: 7});
        const second = await replacedAfterSilence();
        expect(actions(second)).toEqual([]);                     // bound to a position: not before the snapshot
        expect(gameSocket.hasKeptAction(7, 'accept_draw')).toBe(true);
        second.receive(snapshot(4, OPPONENT));
        expect(actions(second)).toEqual(['accept_draw']);
        second.receive(snapshot(4, OPPONENT));                   // never twice on one socket
        expect(actions(second)).toEqual(['accept_draw']);
        second.receive({event: 'game_over', game_id: 7, result: '1/2-1/2'});
        expect(gameSocket.hasKeptAction(7, 'accept_draw')).toBe(false);
    });

    it('S4: the opponent moved before the reconnect - the kept draw answer is dropped, the snapshot shows the game', async () => {
        await liveGame();
        gameSocket.send('accept_draw', {game_id: 7});
        gameSocket.send('decline_draw', {game_id: 7});
        const second = await reconnect();
        second.receive(snapshot(5, null));
        expect(actions(second)).toEqual([]);
        expect(gameSocket.hasKeptAction(7, 'accept_draw')).toBe(false);
        expect(gameSocket.hasKeptAction(7, 'decline_draw')).toBe(false);
    });

    it('a draw answer whose offer is gone at the same position is dropped, not refused', async () => {
        await liveGame();
        gameSocket.send('accept_draw', {game_id: 7});
        const second = await reconnect();
        second.receive(snapshot(4, null));                       // withdrawn by the timeout, or declined in another tab
        expect(actions(second)).toEqual([]);
    });

    it('a draw offer goes out again at the same position with no offer standing, and is kept until its refusal or acknowledgement answers it', async () => {
        await liveGame();
        gameSocket.send('offer_draw', {game_id: 7});
        const second = await reconnect();
        second.receive(snapshot(4, null));
        expect(actions(second)).toEqual(['offer_draw']);
        expect(gameSocket.hasKeptAction(7, 'offer_draw')).toBe(true);
        expect(gameSocket.wasResentDrawOffer(7)).toBe(true);   // a draw_offer_too_soon now means: declined meanwhile
        second.receive({event: 'ping', n: 'p'});
        expect(gameSocket.hasKeptAction(7, 'offer_draw')).toBe(true);
        second.receive({event: 'error', game_id: 7, code: 'draw_offer_too_soon',
            command_id: sentOf(second, 'offer_draw').command_id});
        expect(gameSocket.hasKeptAction(7, 'offer_draw')).toBe(false);
        expect(gameSocket.wasResentDrawOffer(7)).toBe(true);   // still known when the game hook reads the refusal
        gameSocket.send('offer_draw', {game_id: 7});           // the player offers again at that position: a real refusal
        expect(gameSocket.wasResentDrawOffer(7)).toBe(false);
        second.receive({event: 'move_made', game_id: 7, command_id: 'next', state_version: 5});
        expect(gameSocket.wasResentDrawOffer(7)).toBe(false);  // a new position: a later refusal is not about it
    });

    it('an offer sent at once is never a resent one', async () => {
        await liveGame();
        gameSocket.send('offer_draw', {game_id: 7});
        expect(gameSocket.wasResentDrawOffer(7)).toBe(false);
        gameSocket.disconnect();
        expect(gameSocket.wasResentDrawOffer(7)).toBe(false);
    });

    it('a draw offer the snapshot already shows as standing reached the server: it is not sent again', async () => {
        await liveGame();
        gameSocket.send('offer_draw', {game_id: 7});
        const second = await reconnect();
        second.receive(snapshot(4, ME));                         // not the opponent's: this player's own offer
        expect(actions(second)).toEqual([]);
        expect(gameSocket.hasKeptAction(7, 'offer_draw')).toBe(false);
    });

    it('a snapshot older than the position the draw action was made at does not send it', async () => {
        await liveGame();
        gameSocket.send('accept_draw', {game_id: 7});
        const second = await reconnect();
        second.receive(snapshot(3, OPPONENT));
        expect(actions(second)).toEqual([]);
        expect(gameSocket.hasKeptAction(7, 'accept_draw')).toBe(false);
    });

    it('a position the socket never saw cannot be compared: the draw action is dropped at the snapshot', async () => {
        await openSocket();
        gameSocket.send('offer_draw', {game_id: 7});
        const second = await reconnect();
        second.receive(snapshot(4, null));
        expect(actions(second)).toEqual([]);
    });

    it('S3: the game ended - game_over forgets every kept action of it; no snapshot comes, nothing is sent', async () => {
        await liveGame();
        gameSocket.send('offer_draw', {game_id: 7});
        gameSocket.send('resign', {game_id: 8});
        latest().onclose?.({code: 1006});
        await vi.advanceTimersByTimeAsync(5_000);
        const second = await openSocket();
        expect(actions(second)).toEqual(['resign']);             // game 8's goes out at once
        second.receive({event: 'game_over', game_id: 7, result: '1-0'});
        expect(gameSocket.hasKeptAction(7, 'offer_draw')).toBe(false);
        second.receive({event: 'game_over', game_id: 8, result: '1-0'});
        expect(gameSocket.hasKeptAction(8, 'resign')).toBe(false);
    });

    it('a newer position of the game before the snapshot drops a kept draw action', async () => {
        await liveGame();
        gameSocket.send('decline_draw', {game_id: 7});
        latest().onclose?.({code: 1006});
        await vi.advanceTimersByTimeAsync(5_000);
        const second = await openSocket();
        second.receive({event: 'move_made', game_id: 7, command_id: 'theirs2', state_version: 5});
        second.receive(snapshot(4, OPPONENT));                   // a stale snapshot changes nothing now
        expect(actions(second)).toEqual([]);
    });

    it('a kept game action is not a waiting move, and logout forgets it', async () => {
        await liveGame();
        gameSocket.send('resign', {game_id: 7});
        expect(gameSocket.hasUnansweredMove(7)).toBe(false);
        expect(gameSocket.hasKeptAction(7, 'resign')).toBe(true);
        gameSocket.disconnect();
        expect(gameSocket.hasKeptAction(7, 'resign')).toBe(false);
    });

    it('a game action queued while offline goes out once when the socket opens, as before', async () => {
        await liveGame();
        latest().onclose?.({code: 1006});
        gameSocket.send('accept_draw', {game_id: 7});
        await vi.advanceTimersByTimeAsync(5_000);
        const second = await openSocket();
        expect(actions(second)).toEqual(['accept_draw']);
        second.receive(snapshot(4, OPPONENT));                   // it went out on this socket: never sent twice
        expect(actions(second)).toEqual(['accept_draw']);
        expect(gameSocket.hasKeptAction(7, 'accept_draw')).toBe(true);   // the snapshot was built before it was read
    });

    it('an offer queued while offline is still on its way when the snapshot comes, so it stays shown as sent', async () => {
        await liveGame();
        latest().onclose?.({code: 1006});
        gameSocket.send('offer_draw', {game_id: 7});
        await vi.advanceTimersByTimeAsync(5_000);
        const second = await openSocket();
        second.receive(snapshot(4, null));
        expect(gameSocket.hasKeptAction(7, 'offer_draw')).toBe(true);
        expect(actions(second)).toEqual(['offer_draw']);
    });
});
