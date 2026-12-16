// The status dot store (services/presence.ts, task 44.1) through the real request path (fetch), with fake timers: the
// names of one render go in one request, they are asked again every PRESENCE_POLL_MS while visible, a hidden tab stops
// asking and a visible one asks at once, a late reply does not paint over a newer one, a guest asks nothing.

import {afterEach, beforeEach, describe, expect, it, vi} from 'vitest';
import {clearToken, setToken} from '../authToken';
import {
    MAX_PRESENCE_BATCH, PRESENCE_BATCH_DELAY_MS, PRESENCE_POLL_MS, PRESENCE_STALE_ANSWER_MS, presenceOf, resetPresence,
    watchPresence,
} from '../presence';

/** A JWT valid for an hour: its refresh timer stays far beyond the test (the client reads only sub and exp). */
function jwt(sub = '1', salt = 0): string {
    const b64 = (value: object) => btoa(JSON.stringify(value)).replace(/=+$/, '');
    return `${b64({alg: 'HS256'})}.${b64({sub, exp: Math.floor(Date.now() / 1000) + 3600 + salt})}.signature`;
}

type Players = Record<string, {status: string; game_id: number | null} | null>;

/** fetch answering /social/presence from a table the test changes; every asked name list is recorded. */
function presenceServer(table: Players) {
    const asked: string[][] = [];
    const fetchMock = vi.fn(async (url: string) => {
        const names = new URL(url, 'http://x').searchParams.getAll('u');
        asked.push(names);
        const players = Object.fromEntries(names.filter((n) => n in table).map((n) => [n, table[n]]));
        return {ok: true, status: 200, json: async () => ({players})} as Response;
    });
    vi.stubGlobal('fetch', fetchMock);
    return {asked, fetchMock};
}

const online = {status: 'online', game_id: null};
const playing = {status: 'playing', game_id: 7};

function setVisibility(state: 'visible' | 'hidden') {
    Object.defineProperty(document, 'visibilityState', {configurable: true, get: () => state});
    document.dispatchEvent(new Event('visibilitychange'));
}

beforeEach(() => {
    vi.useFakeTimers();
    setVisibility('visible');
    setToken(jwt());
});

afterEach(() => {
    resetPresence();
    clearToken();
    vi.useRealTimers();
    vi.unstubAllGlobals();
    vi.restoreAllMocks();
});

describe('presence store', () => {
    it('asks the names of one render in one request, case-insensitively', async () => {
        const {asked} = presenceServer({anna: online, boris: null});
        watchPresence('Anna');
        watchPresence('boris');
        watchPresence('ANNA');
        await vi.advanceTimersByTimeAsync(PRESENCE_BATCH_DELAY_MS);
        expect(asked).toEqual([['anna', 'boris']]);
        expect(presenceOf('anna')).toEqual(online);
        expect(presenceOf('Boris')).toBeNull();          // hidden from this viewer: no dot
        expect(presenceOf('nobody')).toBeNull();
    });

    it('asks again every poll while visible, and not for names off screen', async () => {
        const table: Players = {anna: online, boris: online};
        const {asked} = presenceServer(table);
        watchPresence('anna');
        const unwatchBoris = watchPresence('boris');
        await vi.advanceTimersByTimeAsync(PRESENCE_BATCH_DELAY_MS);
        unwatchBoris();
        table.anna = playing;
        await vi.advanceTimersByTimeAsync(PRESENCE_POLL_MS + PRESENCE_BATCH_DELAY_MS);
        expect(asked.at(-1)).toEqual(['anna']);
        expect(presenceOf('anna')).toEqual(playing);
    });

    it('a hidden tab stops asking; becoming visible asks at once', async () => {
        const {asked} = presenceServer({anna: online});
        watchPresence('anna');
        await vi.advanceTimersByTimeAsync(PRESENCE_BATCH_DELAY_MS);
        setVisibility('hidden');
        await vi.advanceTimersByTimeAsync(PRESENCE_POLL_MS * 3);
        expect(asked).toHaveLength(1);
        setVisibility('visible');
        await vi.advanceTimersByTimeAsync(PRESENCE_BATCH_DELAY_MS);
        expect(asked).toHaveLength(2);
    });

    it('a reply that arrives after a newer one is ignored', async () => {
        const replies: Array<(players: Players) => void> = [];
        vi.stubGlobal('fetch', vi.fn(() => new Promise<Response>((resolve) => {
            replies.push((players) => resolve({ok: true, status: 200, json: async () => ({players})} as Response));
        })));
        watchPresence('anna');
        await vi.advanceTimersByTimeAsync(PRESENCE_BATCH_DELAY_MS);            // request 1 (slow)
        await vi.advanceTimersByTimeAsync(PRESENCE_POLL_MS + PRESENCE_BATCH_DELAY_MS);   // request 2
        replies[1]({anna: playing});
        await vi.advanceTimersByTimeAsync(0);
        replies[0]({anna: online});                                            // the old answer comes last
        await vi.advanceTimersByTimeAsync(0);
        expect(presenceOf('anna')).toEqual(playing);
    });

    it('splits a long list into requests of MAX_PRESENCE_BATCH names', async () => {
        const {asked} = presenceServer({});
        for (let i = 0; i < MAX_PRESENCE_BATCH + 5; i++) watchPresence(`p${i}`);
        await vi.advanceTimersByTimeAsync(PRESENCE_BATCH_DELAY_MS);
        expect(asked.map((names) => names.length)).toEqual([MAX_PRESENCE_BATCH, 5]);
    });

    it('a guest asks nothing; signing in asks for what is on screen and a sign-out forgets it', async () => {
        clearToken();
        const {asked} = presenceServer({anna: online});
        watchPresence('anna');
        await vi.advanceTimersByTimeAsync(PRESENCE_POLL_MS);
        expect(asked).toHaveLength(0);
        setToken(jwt());
        await vi.advanceTimersByTimeAsync(PRESENCE_BATCH_DELAY_MS);
        expect(presenceOf('anna')).toEqual(online);
        clearToken();
        expect(presenceOf('anna')).toBeNull();
    });

    it('a refreshed token of the same player keeps the dots (no blink)', async () => {
        const {asked} = presenceServer({anna: online});
        watchPresence('anna');
        await vi.advanceTimersByTimeAsync(PRESENCE_BATCH_DELAY_MS);
        setToken(jwt('1', 900));
        expect(presenceOf('anna')).toEqual(online);
        await vi.advanceTimersByTimeAsync(PRESENCE_BATCH_DELAY_MS);
        expect(asked).toHaveLength(1);
    });

    it('another player signing in drops a reply still in flight for the previous one', async () => {
        const replies: Array<(players: Players) => void> = [];
        vi.stubGlobal('fetch', vi.fn(() => new Promise<Response>((resolve) => {
            replies.push((players) => resolve({ok: true, status: 200, json: async () => ({players})} as Response));
        })));
        watchPresence('kid');
        await vi.advanceTimersByTimeAsync(PRESENCE_BATCH_DELAY_MS);     // asked as player 1, who may see the child
        setToken(jwt('2'));
        await vi.advanceTimersByTimeAsync(PRESENCE_BATCH_DELAY_MS);     // asked again as player 2
        replies[0]({kid: online});                                      // player 1's answer arrives late
        await vi.advanceTimersByTimeAsync(0);
        expect(presenceOf('kid')).toBeNull();
        replies[1]({});                                                 // player 2 may not see the child
        await vi.advanceTimersByTimeAsync(0);
        expect(presenceOf('kid')).toBeNull();
    });

    it('a name back on screen is asked at once, not after the next poll', async () => {
        const table: Players = {anna: online};
        const {asked} = presenceServer(table);
        const unwatch = watchPresence('anna');
        await vi.advanceTimersByTimeAsync(PRESENCE_BATCH_DELAY_MS);
        unwatch();
        table.anna = playing;
        watchPresence('anna');
        await vi.advanceTimersByTimeAsync(PRESENCE_BATCH_DELAY_MS);
        expect(asked).toHaveLength(2);
        expect(presenceOf('anna')).toEqual(playing);
    });

    it('an answer without the players map changes nothing and does not throw', async () => {
        const table: Players = {anna: online};
        const {fetchMock} = presenceServer(table);
        watchPresence('anna');
        await vi.advanceTimersByTimeAsync(PRESENCE_BATCH_DELAY_MS);
        fetchMock.mockResolvedValueOnce({ok: true, status: 200, json: async () => ({unexpected: true})} as Response);
        await vi.advanceTimersByTimeAsync(PRESENCE_POLL_MS + PRESENCE_BATCH_DELAY_MS);
        expect(presenceOf('anna')).toEqual(online);
    });

    it('a failed request keeps the last answer and is logged, not thrown', async () => {
        const table: Players = {anna: online};
        const {fetchMock} = presenceServer(table);
        const warn = vi.spyOn(console, 'warn').mockImplementation(() => {});
        watchPresence('anna');
        await vi.advanceTimersByTimeAsync(PRESENCE_BATCH_DELAY_MS);
        fetchMock.mockRejectedValueOnce(new TypeError('network down'));
        await vi.advanceTimersByTimeAsync(PRESENCE_POLL_MS + PRESENCE_BATCH_DELAY_MS);
        expect(presenceOf('anna')).toEqual(online);
        expect(warn).toHaveBeenCalledWith(expect.stringContaining('presence'), expect.anything());
    });
});

describe('presence store: failed polls (review A-11)', () => {
    /** The presence server answers until `down` is set, then every request fails like a dropped network. */
    function flakyServer(table: Players) {
        const state = {down: false};
        vi.stubGlobal('fetch', vi.fn(async (url: string) => {
            if (state.down) throw new TypeError('Failed to fetch');
            const names = new URL(url, 'http://x').searchParams.getAll('u');
            const players = Object.fromEntries(names.filter((n) => n in table).map((n) => [n, table[n]]));
            return {ok: true, status: 200, json: async () => ({players})} as Response;
        }));
        vi.spyOn(console, 'warn').mockImplementation(() => {});
        return state;
    }

    it('one lost poll keeps the dot; a second one drops the stale "online" instead of showing it for ever', async () => {
        const server = flakyServer({anna: online});
        watchPresence('anna');
        await vi.advanceTimersByTimeAsync(PRESENCE_BATCH_DELAY_MS);
        expect(presenceOf('anna')).toEqual(online);

        server.down = true;
        await vi.advanceTimersByTimeAsync(PRESENCE_POLL_MS);           // the first failed poll: no blink
        expect(presenceOf('anna')).toEqual(online);
        await vi.advanceTimersByTimeAsync(PRESENCE_POLL_MS);           // the answer is now PRESENCE_STALE_ANSWER_MS old
        expect(PRESENCE_STALE_ANSWER_MS).toBe(2 * PRESENCE_POLL_MS);
        expect(presenceOf('anna')).toBeNull();

        server.down = false;
        await vi.advanceTimersByTimeAsync(PRESENCE_POLL_MS);           // the network is back: the dot comes back
        expect(presenceOf('anna')).toEqual(online);
    });

    it('a tab back after a long while drops the old answer when its first request fails', async () => {
        const server = flakyServer({anna: playing});
        watchPresence('anna');
        await vi.advanceTimersByTimeAsync(PRESENCE_BATCH_DELAY_MS);
        setVisibility('hidden');
        await vi.advanceTimersByTimeAsync(5 * PRESENCE_POLL_MS);       // hidden: nothing asked, the answer ages
        expect(presenceOf('anna')).toEqual(playing);
        server.down = true;
        setVisibility('visible');
        await vi.advanceTimersByTimeAsync(PRESENCE_BATCH_DELAY_MS);
        expect(presenceOf('anna')).toBeNull();
    });
});
