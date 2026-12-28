// The login token in memory and the refresh cookie (task 17.5).

import {afterEach, beforeEach, describe, expect, it, vi} from 'vitest';
import {beforeSignIn, clearToken, getToken, logout, onTokenChange, refreshOutcome, refreshSession, REFRESH_TIMEOUT_MS, restoreSession, setToken} from '../authToken';

/** A JWT with an exp field (the client does not need the signature). */
function jwt(expSeconds: number): string {
    const b64 = (value: object) => btoa(JSON.stringify(value)).replace(/=+$/, '');
    return `${b64({alg: 'HS256'})}.${b64({sub: '1', exp: expSeconds})}.signature`;
}

const ok = (body: unknown) => ({ok: true, status: 200, json: async () => body}) as Response;
const unauthorized = () => ({ok: false, status: 401, json: async () => ({})}) as Response;

beforeEach(() => {
    clearToken();
});

afterEach(() => {
    vi.restoreAllMocks();
    vi.useRealTimers();
    vi.unstubAllGlobals();
    localStorage.clear();
});

describe('login session', () => {
    it('on load removes the old token from localStorage and restores the login by cookie', async () => {
        localStorage.setItem('token', 'old-day-long-jwt');
        const fetchMock = vi.fn(async () => ok({access_token: 'fresh'}));
        vi.stubGlobal('fetch', fetchMock);

        expect(await restoreSession()).toBe('fresh');
        expect(getToken()).toBe('fresh');
        expect(localStorage.getItem('token')).toBeNull();
        const [url, init] = fetchMock.mock.calls[0] as unknown as [string, RequestInit];
        expect(url).toMatch(/\/api\/v1\/auth\/refresh$/);
        expect(init).toMatchObject({method: 'POST', credentials: 'include'});
    });

    it('simultaneous refreshes share one request', async () => {
        const fetchMock = vi.fn(async () => ok({access_token: 'fresh'}));
        vi.stubGlobal('fetch', fetchMock);
        await Promise.all([refreshSession(), refreshSession(), refreshSession()]);
        expect(fetchMock).toHaveBeenCalledOnce();
    });

    it('without a session — a guest; a failure does not erase a login that happened during the request', async () => {
        let answer: (r: Response) => void = () => undefined;
        vi.stubGlobal('fetch', vi.fn(() => new Promise<Response>((resolve) => {
            answer = resolve;
        })));
        const pending = refreshSession();
        setToken('logged-in-meanwhile');
        answer(unauthorized());
        expect(await pending).toBeNull();
        expect(getToken()).toBe('logged-in-meanwhile');

        clearToken();
        vi.stubGlobal('fetch', vi.fn(async () => unauthorized()));
        expect(await refreshSession()).toBeNull();
        expect(getToken()).toBeNull();
    });

    it('the token is refreshed a minute before expiry', async () => {
        vi.useFakeTimers();
        vi.setSystemTime(new Date('2026-11-14T12:00:00Z'));
        const fetchMock = vi.fn(async () => ok({access_token: 'next'}));
        vi.stubGlobal('fetch', fetchMock);
        setToken(jwt(Date.now() / 1000 + 15 * 60));  // 15 minutes

        await vi.advanceTimersByTimeAsync(13 * 60 * 1000);
        expect(fetchMock).not.toHaveBeenCalled();
        await vi.advanceTimersByTimeAsync(60 * 1000 + 10);
        expect(fetchMock).toHaveBeenCalledOnce();
        expect(getToken()).toBe('next');
    });

    it('a refresh the server cannot answer keeps the token and retries - minute 14 of a game during a deploy', async () => {
        vi.useFakeTimers();
        vi.setSystemTime(new Date('2026-11-14T12:00:00Z'));
        vi.spyOn(Math, 'random').mockReturnValue(1);  // the retry spread at its top: pauses of exactly 15 s, then 30 s
        const expired: string[] = [];
        vi.stubGlobal('window', {...window, dispatchEvent: (e: Event) => expired.push(e.type)});
        const fetchMock = vi.fn()
            .mockResolvedValueOnce({ok: false, status: 502, json: async () => ({})} as Response)
            .mockRejectedValueOnce(new TypeError('offline'))
            .mockResolvedValue(ok({access_token: 'next'}));
        vi.stubGlobal('fetch', fetchMock);
        const token = jwt(Date.now() / 1000 + 15 * 60);
        setToken(token);

        await vi.advanceTimersByTimeAsync(14 * 60 * 1000 + 10);  // the refresh: 502
        expect(getToken()).toBe(token);
        await vi.advanceTimersByTimeAsync(15_000);  // the retry: offline
        expect(getToken()).toBe(token);
        await vi.advanceTimersByTimeAsync(30_000);  // the next retry (the pause doubled) gets an answer
        expect(getToken()).toBe('next');
        expect(expired).not.toContain('regence-auth-expired');
    });

    it('logout forgets the token at once and erases the session on the server', async () => {
        const fetchMock = vi.fn(async () => ({ok: true, status: 204}) as Response);
        vi.stubGlobal('fetch', fetchMock);
        const seen: (string | null)[] = [];
        const unsubscribe = onTokenChange((token) => seen.push(token));
        setToken('t');

        await logout();
        unsubscribe();
        expect(getToken()).toBeNull();
        expect(seen).toEqual(['t', null]);
        const [url, init] = fetchMock.mock.calls[0] as unknown as [string, RequestInit];
        expect(url).toMatch(/\/api\/v1\/auth\/logout$/);
        expect(init).toMatchObject({method: 'POST', credentials: 'include'});
    });
});

describe('a logout the server could not finish (task 39.212)', () => {
    const unavailable = () => ({ok: false, status: 503, json: async () => ({})}) as Response;
    const done = () => ({ok: true, status: 204}) as Response;

    it('a 503 is retried until the server deletes the session', async () => {
        vi.useFakeTimers();
        const fetchMock = vi.fn().mockResolvedValueOnce(unavailable()).mockResolvedValueOnce(done());
        vi.stubGlobal('fetch', fetchMock);
        setToken('t');

        const finished = logout();
        expect(getToken()).toBeNull();                       // the UI is logged out at once
        await vi.advanceTimersByTimeAsync(1_000);
        await finished;
        expect(fetchMock).toHaveBeenCalledTimes(2);
        expect(localStorage.getItem('regence_logout_pending')).toBeNull();
    });

    it('still unfinished, the next refresh tries the logout again and never signs back in with the kept cookie', async () => {
        vi.useFakeTimers();
        const fetchMock = vi.fn(async (_url: string) => unavailable());
        vi.stubGlobal('fetch', fetchMock);
        setToken('t');
        const finished = logout();
        await vi.advanceTimersByTimeAsync(1_000 + 2_000);
        await finished;
        expect(fetchMock).toHaveBeenCalledTimes(3);
        expect(localStorage.getItem('regence_logout_pending')).toBe('1');

        // Page reload: the server is back. The refresh finishes the logout first and asks for no token.
        fetchMock.mockImplementation(async (url: string) => (url.endsWith('/auth/logout') ? done() : ok({access_token: 'back'})));
        expect(await restoreSession()).toBeNull();
        const urls = fetchMock.mock.calls.slice(3).map(([url]) => url);
        expect(urls).toHaveLength(1);
        expect(urls[0]).toMatch(/\/auth\/logout$/);
        expect(localStorage.getItem('regence_logout_pending')).toBeNull();
    });

    it('a sign-in during the retries stops them: the new session\'s cookie is never sent to the logout', async () => {
        vi.useFakeTimers();
        const fetchMock = vi.fn(async (_url: string) => unavailable());
        vi.stubGlobal('fetch', fetchMock);
        setToken('t');
        const finished = logout();
        await vi.advanceTimersByTimeAsync(0);
        expect(fetchMock).toHaveBeenCalledTimes(1);
        await beforeSignIn();                                // the player signs in before the retry: one more try
        setToken('signed-in-again');
        await vi.advanceTimersByTimeAsync(1_000 + 2_000);
        await finished;
        expect(fetchMock).toHaveBeenCalledTimes(2);
        expect(getToken()).toBe('signed-in-again');
        expect(localStorage.getItem('regence_logout_pending')).toBeNull();
    });

    it('a sign-in in another tab (the shared mark gone) stops this tab\'s retries', async () => {
        vi.useFakeTimers();
        const fetchMock = vi.fn(async (_url: string) => unavailable());
        vi.stubGlobal('fetch', fetchMock);
        setToken('t');
        const finished = logout();
        await vi.advanceTimersByTimeAsync(0);
        localStorage.removeItem('regence_logout_pending');   // the other tab's beforeSignIn
        await vi.advanceTimersByTimeAsync(1_000 + 2_000);
        await finished;
        expect(fetchMock).toHaveBeenCalledTimes(1);
    });

    it('a refresh result does not drop a logout another tab still has pending', () => {
        localStorage.setItem('regence_logout_pending', '1');
        setToken('refreshed-elsewhere');
        expect(localStorage.getItem('regence_logout_pending')).toBe('1');
    });

    it('a proxy\'s 4xx is not a finished logout: it is tried again', async () => {
        vi.useFakeTimers();
        const forbidden = () => ({ok: false, status: 403, json: async () => ({})}) as Response;
        const fetchMock = vi.fn().mockResolvedValueOnce(forbidden()).mockResolvedValueOnce(done());
        vi.stubGlobal('fetch', fetchMock);
        setToken('t');
        const finished = logout();
        await vi.advanceTimersByTimeAsync(1_000);
        await finished;
        expect(fetchMock).toHaveBeenCalledTimes(2);
        expect(localStorage.getItem('regence_logout_pending')).toBeNull();
    });

    it('a provider sign-in after a logout left pending (the tab was closed): the logout is finished before leaving, and the new session is not signed out on return', async () => {
        localStorage.setItem('regence_logout_pending', '1');
        const fetchMock = vi.fn(async (url: string) => (url.endsWith('/auth/logout') ? done() : ok({access_token: 'from-google'})));
        vi.stubGlobal('fetch', fetchMock);

        await beforeSignIn();                                // the "Continue with Google" click
        expect(fetchMock.mock.calls.map(([url]) => url)).toEqual([expect.stringMatching(/\/auth\/logout$/)]);
        expect(localStorage.getItem('regence_logout_pending')).toBeNull();

        // Back from the provider with the new cookie: the page load signs in, no logout is sent with it.
        expect(await restoreSession()).toBe('from-google');
        expect(fetchMock.mock.calls.slice(1).map(([url]) => url)).toEqual([expect.stringMatching(/\/auth\/refresh$/)]);
    });

    it('a sign-in waits for a logout already on the wire: its answer clears the cookie, so it must land first', async () => {
        let answer: (res: Response) => void = () => undefined;
        vi.stubGlobal('fetch', vi.fn(() => new Promise<Response>((resolve) => { answer = resolve; })));
        setToken('t');
        const finished = logout();
        let settled = false;
        const signIn = beforeSignIn().then(() => { settled = true; });
        await Promise.resolve();
        await Promise.resolve();
        expect(settled).toBe(false);
        answer(done());
        await signIn;
        await finished;
        expect(settled).toBe(true);
        expect(localStorage.getItem('regence_logout_pending')).toBeNull();
    });
});

describe('a refresh that never answers (task 39.28)', () => {
    /** A request that answers only by failing when its signal aborts: a half-open network. */
    const hanging = (_url: string, init: RequestInit) => new Promise<Response>((_resolve, reject) => {
        init.signal?.addEventListener('abort', () => reject(init.signal?.reason));
    });

    it('is cut off as "no answer" - retried later, never a logout', async () => {
        vi.useFakeTimers();
        vi.spyOn(console, 'warn').mockImplementation(() => undefined);
        setToken('kept');
        vi.stubGlobal('fetch', vi.fn(hanging));
        const outcome = refreshOutcome();
        await vi.advanceTimersByTimeAsync(REFRESH_TIMEOUT_MS);
        expect(await outcome).toEqual({kind: 'unavailable'});
        expect(getToken()).toBe('kept');
    });

    it('a body that stalls after the headers is cut off too', async () => {
        vi.useFakeTimers();
        vi.spyOn(console, 'warn').mockImplementation(() => undefined);
        vi.stubGlobal('fetch', vi.fn(async (_url: string, init: RequestInit) => ({
            ok: true, status: 200,
            json: () => new Promise((_resolve, reject) => {
                init.signal?.addEventListener('abort', () => reject(init.signal?.reason));
            }),
        }) as unknown as Response));
        const outcome = refreshOutcome();
        await vi.advanceTimersByTimeAsync(REFRESH_TIMEOUT_MS);
        expect(await outcome).toEqual({kind: 'unavailable'});
    });
});


describe('a page back from sleep refreshes a due session at once (task 43.10)', () => {
    let stop: () => void = () => undefined;
    afterEach(() => {
        stop();
        clearToken();
        vi.useRealTimers();
        vi.unstubAllGlobals();
    });

    it('the page becoming visible refreshes an expired token once; a fresh one is left alone', async () => {
        vi.useFakeTimers();
        vi.setSystemTime(new Date('2026-12-11T10:00:00Z'));
        const now = Date.now();
        const calls: string[] = [];
        let answer: (value: Response) => void = () => undefined;
        vi.stubGlobal('fetch', vi.fn((url: string) => {
            calls.push(String(url));
            return new Promise<Response>((resolve) => { answer = resolve; });     // held: the refresh is still on its way
        }));
        const {installWakeRefresh} = await import('../authToken');
        setToken(jwt(now / 1000 + 600));                      // ten minutes left: not due
        stop = installWakeRefresh();
        document.dispatchEvent(new Event('visibilitychange'));
        expect(calls).toHaveLength(0);
        vi.setSystemTime(now + 11 * 60_000);                  // the laptop slept: the token expired meanwhile
        document.dispatchEvent(new Event('visibilitychange'));
        window.dispatchEvent(new Event('online'));            // while the first refresh is on its way: shared
        expect(calls.filter((u) => u.endsWith('/auth/refresh'))).toHaveLength(1);
        answer({ok: true, status: 200, json: async () => ({access_token: jwt(now / 1000 + 2000)})} as Response);
        await vi.waitFor(() => expect(getToken()).not.toBeNull());
    });
});
