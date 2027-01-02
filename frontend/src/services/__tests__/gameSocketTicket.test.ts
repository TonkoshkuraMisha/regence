// --- FILE: frontend/src/services/__tests__/gameSocketTicket.test.ts ---

import {afterEach, beforeEach, describe, expect, it, vi} from 'vitest';
import {gameSocket, WS_TICKET_TIMEOUT_MS} from '../gameSocket';
import {getToken, setToken} from '../authToken';
import {CONNECTION_STATE_EVENT} from '../connectionState';

class FakeWebSocket {
    static OPEN = 1;
    static CONNECTING = 0;
    static instances: FakeWebSocket[] = [];
    readyState = FakeWebSocket.CONNECTING;
    onopen: (() => void) | null = null;
    onmessage: ((e: {data: string}) => void) | null = null;
    onclose: ((e: {code: number}) => void) | null = null;
    onerror: ((e: unknown) => void) | null = null;

    constructor(public url: string) {
        FakeWebSocket.instances.push(this);
    }

    send() {
    }

    close() {
    }
}

const flush = () => new Promise((resolve) => setTimeout(resolve, 0));
/**
 * The reconnect pause, at most a minute (fake timers): the clock runs until the next attempt's socket is there. A blind
 * minute would leave that socket connecting past WS_OPEN_TIMEOUT_MS, and it would be given up (task 39.186).
 */
async function untilSocket() {
    for (let waited = 0; waited < 60_000 && FakeWebSocket.instances.length === 0; waited += 500) {
        await vi.advanceTimersByTimeAsync(500);
    }
}

describe('gameSocket: connecting by a one-time ticket', () => {
    let events: string[];

    beforeEach(() => {
        FakeWebSocket.instances = [];
        setToken('jwt.secret.token');  // the login token is in memory (task 17.5)
        events = [];
        vi.stubGlobal('WebSocket', FakeWebSocket);
        vi.stubGlobal('window', {dispatchEvent: (e: Event) => events.push(e.type)});
    });

    afterEach(() => {
        gameSocket.disconnect();
        vi.unstubAllGlobals();
    });

    it('a ticket request that hangs is cut off and the next attempt follows (task 39.28)', async () => {
        vi.useFakeTimers();
        try {
            const warn = vi.spyOn(console, 'warn').mockImplementation(() => undefined);
            // The first request never answers (a half-open network) unless it is aborted; the second one does.
            const fetchMock = vi.fn()
                .mockImplementationOnce((_url: string, init: RequestInit) => new Promise((_resolve, reject) => {
                    init.signal?.addEventListener('abort', () => reject(init.signal?.reason));
                }))
                .mockResolvedValue({ok: true, status: 200, json: async () => ({ticket: 'second'})});
            vi.stubGlobal('fetch', fetchMock);

            gameSocket.connect('jwt.secret.token');
            await vi.advanceTimersByTimeAsync(WS_TICKET_TIMEOUT_MS - 1);
            expect(FakeWebSocket.instances).toHaveLength(0);   // still waiting
            expect(fetchMock).toHaveBeenCalledOnce();
            await vi.advanceTimersByTimeAsync(1);              // cut off
            await untilSocket();                               // the reconnect pause
            expect(fetchMock).toHaveBeenCalledTimes(2);
            expect(FakeWebSocket.instances).toHaveLength(1);
            expect(FakeWebSocket.instances[0].url).toContain('ticket=second');
            warn.mockRestore();
        } finally {
            vi.useRealTimers();
        }
    });

    it('an answer without a ticket opens no socket with a bad address; the next attempt follows (task 48.16)', async () => {
        vi.useFakeTimers();
        try {
            const warn = vi.spyOn(console, 'warn').mockImplementation(() => undefined);
            const fetchMock = vi.fn()
                .mockResolvedValueOnce({ok: true, status: 200, json: async () => ({detail: 'proxy page'})})
                .mockResolvedValue({ok: true, status: 200, json: async () => ({ticket: 'good'})});
            vi.stubGlobal('fetch', fetchMock);

            gameSocket.connect('jwt.secret.token');
            await vi.advanceTimersByTimeAsync(0);
            expect(FakeWebSocket.instances).toHaveLength(0);   // never "ticket=undefined"
            await untilSocket();                               // the reconnect pause
            expect(fetchMock).toHaveBeenCalledTimes(2);
            expect(FakeWebSocket.instances).toHaveLength(1);
            expect(FakeWebSocket.instances[0].url).toContain('ticket=good');
            warn.mockRestore();
        } finally {
            vi.useRealTimers();
        }
    });

    it('a ticket whose body stalls after the headers is cut off too (task 39.28)', async () => {
        vi.useFakeTimers();
        try {
            const warn = vi.spyOn(console, 'warn').mockImplementation(() => undefined);
            const fetchMock = vi.fn()
                .mockImplementationOnce(async (_url: string, init: RequestInit) => ({
                    ok: true, status: 200,
                    json: () => new Promise((_resolve, reject) => {
                        init.signal?.addEventListener('abort', () => reject(init.signal?.reason));
                    }),
                }))
                .mockResolvedValue({ok: true, status: 200, json: async () => ({ticket: 'second'})});
            vi.stubGlobal('fetch', fetchMock);

            gameSocket.connect('jwt.secret.token');
            await vi.advanceTimersByTimeAsync(WS_TICKET_TIMEOUT_MS);
            await untilSocket();                               // the reconnect pause
            expect(fetchMock).toHaveBeenCalledTimes(2);
            expect(FakeWebSocket.instances[0].url).toContain('ticket=second');
            warn.mockRestore();
        } finally {
            vi.useRealTimers();
        }
    });

    it('puts a ticket into the WebSocket address, not the JWT', async () => {
        const fetchMock = vi.fn().mockResolvedValue({ok: true, status: 200, json: async () => ({ticket: 'one-time'})});
        vi.stubGlobal('fetch', fetchMock);

        gameSocket.connect('jwt.secret.token');
        await flush();

        expect(fetchMock).toHaveBeenCalledOnce();
        const [, init] = fetchMock.mock.calls[0];
        expect(init.headers.Authorization).toBe('Bearer jwt.secret.token');
        expect(FakeWebSocket.instances).toHaveLength(1);
        expect(FakeWebSocket.instances[0].url).toContain('ticket=one-time');
        expect(FakeWebSocket.instances[0].url).not.toContain('jwt.secret.token');
    });

    it('on 401 for the ticket request logs out and does not connect', async () => {
        vi.stubGlobal('fetch', vi.fn().mockResolvedValue({ok: false, status: 401}));

        gameSocket.connect('jwt.secret.token');
        await flush();

        expect(FakeWebSocket.instances).toHaveLength(0);
        expect(getToken()).toBeNull();
        expect(events).toContain('regence-auth-expired');
    });

    it('a close with code 1008 whose session the server refuses (revoked) logs out', async () => {
        vi.stubGlobal('fetch', vi.fn(async (url: string) => (String(url).endsWith('/auth/refresh')
            ? {ok: false, status: 401}
            : {ok: true, status: 200, json: async () => ({ticket: 't'})})));

        gameSocket.connect('jwt.secret.token');
        await flush();
        FakeWebSocket.instances[0].onclose?.({code: 1008});
        await flush();  // the session is asked first; only its refusal logs out

        expect(getToken()).toBeNull();
        expect(events).toContain('regence-auth-expired');
    });

    it('does not open a socket if they disconnected while waiting for the ticket', async () => {
        let resolveFetch: (v: unknown) => void = () => {
        };
        vi.stubGlobal('fetch', vi.fn().mockReturnValue(new Promise((r) => (resolveFetch = r))));

        gameSocket.connect('jwt.secret.token');
        gameSocket.disconnect();
        resolveFetch({ok: true, status: 200, json: async () => ({ticket: 'late'})});
        await flush();

        expect(FakeWebSocket.instances).toHaveLength(0);
    });

    it('closing the old socket after a token change does not touch the new connection', async () => {
        vi.stubGlobal('fetch', vi.fn().mockResolvedValue({ok: true, status: 200, json: async () => ({ticket: 't'})}));

        gameSocket.connect('jwt.secret.token');
        await flush();
        gameSocket.connect('another.user.token');
        await flush();
        expect(FakeWebSocket.instances).toHaveLength(2);
        const [oldSocket, newSocket] = FakeWebSocket.instances;
        newSocket.readyState = FakeWebSocket.OPEN;
        const sendSpy = vi.spyOn(newSocket, 'send');

        // The close event of the old socket arrives late — including with code 1008.
        oldSocket.onclose?.({code: 1008});

        expect(events).not.toContain('regence-auth-expired');
        gameSocket.send('leave_queue');
        expect(sendSpy).toHaveBeenCalledOnce();           // went to the current socket,
        expect(FakeWebSocket.instances).toHaveLength(2);  // and did not open a third connection
    });

    // --- Review 2 (03.12.2026, C-03): the socket belongs to the player, not to one 15-minute access token --------

    const jwtOf = (sub: number, n: number) =>
        `h.${btoa(JSON.stringify({sub: String(sub), n, exp: Math.floor(Date.now() / 1000) + 900}))}.s`;
    const ticketFor = () => ({ok: true, status: 200, json: async () => ({ticket: 't'})});

    it('a refreshed token of the same player keeps the socket, and the next reconnect uses the new token', async () => {
        const fetchMock = vi.fn().mockResolvedValue(ticketFor());
        vi.stubGlobal('fetch', fetchMock);
        const first = jwtOf(7, 1);
        setToken(first);
        gameSocket.connect(first);
        await flush();
        const socket = FakeWebSocket.instances[0];
        const close = vi.spyOn(socket, 'close');

        const refreshed = jwtOf(7, 2);  // minute 14: the background refresh of the same player
        setToken(refreshed);
        gameSocket.connect(refreshed);  // a board mounting later passes the new token
        await flush();
        expect(close).not.toHaveBeenCalled();
        expect(FakeWebSocket.instances).toHaveLength(1);

        socket.onclose?.({code: 1006});  // minute 16: the network drops
        await new Promise((resolve) => setTimeout(resolve, 1600));
        const lastTicket = fetchMock.mock.calls.at(-1)!;
        expect(lastTicket[1].headers.Authorization).toBe(`Bearer ${refreshed}`);
        expect(events).not.toContain('regence-auth-expired');
    });

    it('a 401 on the ticket refreshes the session once and connects instead of logging out', async () => {
        const renewed = jwtOf(7, 3);
        const fetchMock = vi.fn(async (url: string) => {
            if (url.endsWith('/auth/refresh')) return {ok: true, status: 200, json: async () => ({access_token: renewed})};
            const auth = fetchMock.mock.calls.filter(([u]) => String(u).endsWith('/auth/ws-ticket')).length;
            return auth === 1 ? {ok: false, status: 401} : ticketFor();  // the stale token is refused once
        });
        vi.stubGlobal('fetch', fetchMock);
        const stale = jwtOf(7, 1);
        setToken(stale);
        gameSocket.connect(stale);
        await flush();
        await flush();
        expect(FakeWebSocket.instances).toHaveLength(1);
        expect(getToken()).toBe(renewed);
        expect(events).not.toContain('regence-auth-expired');
    });

    it('another player reopens the socket', async () => {
        vi.stubGlobal('fetch', vi.fn().mockResolvedValue(ticketFor()));
        const alice = jwtOf(7, 1);
        setToken(alice);
        gameSocket.connect(alice);
        await flush();
        const close = vi.spyOn(FakeWebSocket.instances[0], 'close');
        const bob = jwtOf(8, 1);
        setToken(bob);
        gameSocket.connect(bob);
        await flush();
        expect(close).toHaveBeenCalled();
        expect(FakeWebSocket.instances).toHaveLength(2);
    });

    // --- Independent review of #493: a transient failure is never a logout ------------------------------------------

    it('a 401 on the ticket while the refresh gets no answer (a deploy) keeps the player signed in', async () => {
        vi.stubGlobal('fetch', vi.fn(async (url: string) => (String(url).endsWith('/auth/refresh')
            ? {ok: false, status: 502}
            : {ok: false, status: 401})));
        const token = jwtOf(7, 1);
        setToken(token);
        gameSocket.connect(token);
        await flush();
        await flush();
        expect(getToken()).toBe(token);
        expect(events).not.toContain('regence-auth-expired');
    });

    it('a 1008 close of a refused ticket with a working session reconnects instead of logging out', async () => {
        const renewed = jwtOf(7, 4);
        vi.stubGlobal('fetch', vi.fn(async (url: string) => (String(url).endsWith('/auth/refresh')
            ? {ok: true, status: 200, json: async () => ({access_token: renewed})}
            : ticketFor())));
        const token = jwtOf(7, 1);
        setToken(token);
        gameSocket.connect(token);
        await flush();
        FakeWebSocket.instances[0].onclose?.({code: 1008});
        await flush();
        expect(getToken()).toBe(renewed);
        expect(events).not.toContain('regence-auth-expired');
    });

    it('after a 1008 close the socket is not reported online while the session is being checked (task 42.20)', async () => {
        let answerRefresh: (value: unknown) => void = () => undefined;
        vi.stubGlobal('fetch', vi.fn((url: string) => (String(url).endsWith('/auth/refresh')
            ? new Promise((resolve) => {
                answerRefresh = resolve;
            })
            : Promise.resolve(ticketFor()))));
        const states: string[] = [];
        const onState = (data: unknown) => states.push(String((data as {state: string}).state));
        gameSocket.on(CONNECTION_STATE_EVENT, onState);
        try {
            const token = jwtOf(7, 1);
            setToken(token);
            gameSocket.connect(token);
            await flush();
            FakeWebSocket.instances[0].onopen?.();
            expect(states.at(-1)).toBe('online');

            FakeWebSocket.instances[0].onclose?.({code: 1008});
            await flush();
            // The refresh has not answered yet: the board must already show that the connection is gone.
            expect(states.at(-1)).not.toBe('online');

            answerRefresh({ok: true, status: 200, json: async () => ({access_token: jwtOf(7, 2)})});
            await flush();
            expect(states).not.toContain('offline');
        } finally {
            gameSocket.off(CONNECTION_STATE_EVENT, onState);
        }
    });

    it('a session that expires during a ticket request lets the next sign-in connect (39.257)', async () => {
        let answerRefresh: (value: unknown) => void = () => undefined;
        let answerTicket: (value: unknown) => void = () => undefined;
        let tickets = 0;
        vi.stubGlobal('fetch', vi.fn((url: string) => {
            if (String(url).endsWith('/auth/refresh')) return new Promise((resolve) => { answerRefresh = resolve; });
            tickets += 1;
            return tickets === 2 ? new Promise((resolve) => { answerTicket = resolve; }) : Promise.resolve(ticketFor());
        }));
        const token = jwtOf(7, 1);
        setToken(token);
        gameSocket.connect(token);
        await flush();
        FakeWebSocket.instances[0].onopen?.();
        FakeWebSocket.instances[0].onclose?.({code: 1008});       // the session check starts and hangs
        await flush();
        gameSocket.send('chat_message', {game_id: 5, text: 'hi'}); // a ticket request starts and hangs too
        await flush();
        answerRefresh({ok: false, status: 401, json: async () => ({})});   // the session is gone: logged out
        await flush();
        expect(events).toContain('regence-auth-expired');
        answerTicket(ticketFor());                                 // the stale ticket answers after the logout
        await flush();
        const next = jwtOf(8, 1);                                  // the next sign-in
        setToken(next);
        gameSocket.connect(next);
        await flush();
        expect(FakeWebSocket.instances).toHaveLength(2);
    });

    it('a socket opened while the 1008 session check was answering stays online (audit 39.255)', async () => {
        let answerRefresh: (value: unknown) => void = () => undefined;
        vi.stubGlobal('fetch', vi.fn((url: string) => (String(url).endsWith('/auth/refresh')
            ? new Promise((resolve) => {
                answerRefresh = resolve;
            })
            : Promise.resolve(ticketFor()))));
        const states: string[] = [];
        const onState = (data: unknown) => states.push(String((data as {state: string}).state));
        gameSocket.on(CONNECTION_STATE_EVENT, onState);
        try {
            const token = jwtOf(7, 1);
            setToken(token);
            gameSocket.connect(token);
            await flush();
            FakeWebSocket.instances[0].onopen?.();
            FakeWebSocket.instances[0].onclose?.({code: 1008});
            await flush();
            // The refresh is slow; a chat line sent meanwhile opens a new socket, and it connects.
            gameSocket.send('chat_message', {game_id: 5, text: 'hi'});
            await flush();
            expect(FakeWebSocket.instances).toHaveLength(2);
            FakeWebSocket.instances[1].readyState = FakeWebSocket.OPEN;
            FakeWebSocket.instances[1].onopen?.();
            expect(states.at(-1)).toBe('online');

            answerRefresh({ok: true, status: 200, json: async () => ({access_token: jwtOf(7, 2)})});
            await flush();
            expect(states.at(-1)).toBe('online');       // not "reconnecting" over the open socket
        } finally {
            gameSocket.off(CONNECTION_STATE_EVENT, onState);
        }
    });
});

