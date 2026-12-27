// --- FILE: frontend/src/test/presence.ts ---
// Test helper for the player status dots (task 44.1, services/presence.ts): a signed-in viewer - guests ask nothing - and
// a fetch whose GET /social/presence answers the given statuses (keys are lower-case names, as the server sends them),
// every other request going to the fetch stub already in place. forgetPresence undoes both and empties the shared store,
// so a batch timer or an answer of one test never reaches the next.

import {vi} from 'vitest';
import {clearToken, setToken} from '../services/authToken';
import {resetPresence, type PresenceStatus} from '../services/presence';

/** Answers the status request with `statuses` ({name: status} or {name: [status, live game id]}); returns the fetch. */
export function answerPresence(statuses: Record<string, PresenceStatus | [PresenceStatus, number]>) {
    const other = globalThis.fetch;
    const players = Object.fromEntries(Object.entries(statuses).map(([name, value]) => {
        const [status, gameId] = Array.isArray(value) ? value : [value, null];
        return [name, {status, game_id: gameId}];
    }));
    const fetchMock = vi.fn(async (input: string | URL | Request, init?: RequestInit) => (
        String(input).includes('/social/presence')
            ? {ok: true, status: 200, json: async () => ({players})} as Response
            : other(input, init)));
    vi.stubGlobal('fetch', fetchMock);
    resetPresence();
    setToken('presence-viewer');
    return fetchMock;
}

/** Signs the viewer out and empties the status store (afterEach of a test that used answerPresence). */
export function forgetPresence(): void {
    clearToken();
    resetPresence();
}
