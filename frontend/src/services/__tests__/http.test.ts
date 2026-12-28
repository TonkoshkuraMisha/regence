// --- FILE: frontend/src/services/__tests__/http.test.ts ---
// The shared API request (services/http.ts): the /api/v1 address, the login token and Content-Type for a JSON body, a 204 reply without a body,
// a server refusal — a UiError with the error code, no network — a "no connection" UiError; apiResponse leaves the status to the
// caller, pingServer measures /health; apiChecked refuses an answer of an unexpected shape with a UiError the page can show.

import {afterEach, describe, expect, it, vi} from 'vitest';
import {UiError} from '../apiErrors';
import {setToken} from '../authToken';
import {apiChecked, apiRequest, apiResponse, isSignInPath, PING_TIMEOUT_MS, pingServer, readChecked} from '../http';
import {getBreadcrumbs} from '../breadcrumbs';
import {isNumber, shape} from '../responseShape';
import type {MessageKey} from '../../i18n';

function stubFetch(response: Partial<Response> | Error) {
    const fetchMock = vi.fn(async () => {
        if (response instanceof Error) throw response;
        return {ok: true, status: 200, json: async () => ({}), ...response} as Response;
    });
    vi.stubGlobal('fetch', fetchMock);
    return fetchMock;
}

afterEach(() => {
    setToken(null);
    vi.unstubAllGlobals();
    vi.restoreAllMocks();       // a Date.now spy of a failed clock-jump test does not leak into the next one
});

describe('a sign-in after a logout left pending (task 39.212)', () => {
    it('the logout goes to the server first, with the old cookie; the sign-in follows and nothing stays pending', async () => {
        localStorage.setItem('regence_logout_pending', '1');
        const fetchMock = stubFetch({status: 204});
        await apiResponse('/auth/login', {method: 'POST', body: '{}'});
        const urls = (fetchMock.mock.calls as unknown as [string][]).map(([url]) => url);
        expect(urls).toEqual([expect.stringMatching(/\/auth\/logout$/), expect.stringMatching(/\/auth\/login$/)]);
        expect(localStorage.getItem('regence_logout_pending')).toBeNull();
    });

    it('a signed-in request sends no logout', async () => {
        localStorage.setItem('regence_logout_pending', '1');
        const fetchMock = stubFetch({status: 200});
        await apiResponse('/puzzles/next');
        expect(fetchMock).toHaveBeenCalledTimes(1);
        localStorage.clear();
    });
});

describe('apiRequest', () => {
    it('the /api/v1 address, the login token and a JSON body with a header', async () => {
        setToken('jwt');
        const fetchMock = stubFetch({json: async () => ({id: 7})});
        const result = await apiRequest<{ id: number }>('/feed/posts', {method: 'POST', body: JSON.stringify({body: 'hi'})});
        expect(result).toEqual({id: 7});
        const [url, init] = fetchMock.mock.calls[0] as unknown as [string, RequestInit];
        expect(url).toMatch(/\/api\/v1\/feed\/posts$/);
        expect(init.method).toBe('POST');
        expect(init.headers).toEqual({'Content-Type': 'application/json', Authorization: 'Bearer jwt', 'X-Request-ID': expect.stringMatching(/^[a-z0-9]{16}$/)});
    });

    it('without login and without a body — no headers; own headers complement the shared ones', async () => {
        const fetchMock = stubFetch({});
        await apiRequest('/watch/archive');
        await apiRequest('/watch/archive', {headers: {'X-Test': '1'}});
        expect((fetchMock.mock.calls[0] as unknown as [string, RequestInit])[1].headers).toEqual({'X-Request-ID': expect.any(String)});
        expect((fetchMock.mock.calls[1] as unknown as [string, RequestInit])[1].headers).toEqual({'X-Request-ID': expect.any(String), 'X-Test': '1'});
    });

    it('204 — without a body', async () => {
        stubFetch({status: 204, json: async () => {
            throw new Error('no body');
        }});
        await expect(apiRequest('/imports/1', {method: 'DELETE'})).resolves.toBeUndefined();
    });

    it('the fallback text can depend on the status: 429 without a body — "too many attempts"', async () => {
        stubFetch({ok: false, status: 429, json: async () => {
            throw new Error('not json');
        }});
        const fallback = (status: number): MessageKey => (status === 429 ? 'auth.tooManyAttempts' : 'auth.wrongCredentials');
        const refused = await apiRequest('/auth/login', {method: 'POST'}, fallback).catch((err: unknown) => err);
        expect((refused as UiError).ui).toEqual(expect.objectContaining({key: 'auth.tooManyAttempts'}));
    });

    it('a server refusal — a UiError with a code; no network — "no connection"', async () => {
        stubFetch({ok: false, status: 404, json: async () => ({detail: {code: 'puzzle_not_found', message: 'Puzzle not found'}})});
        const refused = await apiRequest('/feed/posts/1').catch((err: unknown) => err);
        expect(refused).toBeInstanceOf(UiError);
        expect((refused as UiError).ui).toEqual(expect.objectContaining({key: 'serverErrors.puzzle_not_found'}));

        stubFetch(new TypeError('Failed to fetch'));
        const offline = await apiRequest('/feed/posts/1').catch((err: unknown) => err);
        expect((offline as UiError).ui).toEqual(expect.objectContaining({key: 'common.noConnection'}));
    });
});

describe('apiResponse', () => {
    it('a refusal is returned to the caller with its status, with the same token and request number', async () => {
        setToken('jwt');
        const fetchMock = stubFetch({ok: false, status: 409});
        const res = await apiResponse('/profile/matchmaking/join', {method: 'POST', body: '{}'});
        expect(res.status).toBe(409);
        const [url, init] = fetchMock.mock.calls[0] as unknown as [string, RequestInit];
        expect(url).toMatch(/\/api\/v1\/profile\/matchmaking\/join$/);
        expect(init.headers).toEqual({'Content-Type': 'application/json', Authorization: 'Bearer jwt', 'X-Request-ID': expect.any(String)});
    });

    it('an explicit token header wins over the stored one; a network failure is rethrown as is', async () => {
        setToken('old');
        const fetchMock = stubFetch({});
        await apiResponse('/bots/rivalry', {headers: {Authorization: 'Bearer fresh'}});
        expect((fetchMock.mock.calls[0] as unknown as [string, RequestInit])[1].headers).toEqual(
            expect.objectContaining({Authorization: 'Bearer fresh'}));
        const offline = new TypeError('Failed to fetch');
        stubFetch(offline);
        await expect(apiResponse('/bots/move')).rejects.toBe(offline);
    });
});

describe('pingServer', () => {
    it('the /health round trip in ms; no connection — -1', async () => {
        const fetchMock = stubFetch({});
        expect(await pingServer()).toBeGreaterThanOrEqual(0);
        expect((fetchMock.mock.calls[0] as unknown as [string])[0]).toMatch(/\/health$/);
        stubFetch(new TypeError('offline'));
        expect(await pingServer()).toBe(-1);
    });

    it('measures on the monotonic clock and gives up after PING_TIMEOUT_MS (task 39.100)', async () => {
        vi.useFakeTimers();
        try {
            const wall = Date.now();
            vi.stubGlobal('fetch', vi.fn(async () => {
                vi.spyOn(Date, 'now').mockReturnValue(wall + 3_600_000);  // the clock jumps during the request
                vi.advanceTimersByTime(40);
                return {ok: true, status: 200} as Response;
            }));
            expect(await pingServer()).toBe(40);
            vi.mocked(Date.now).mockRestore();

            vi.stubGlobal('fetch', vi.fn((_url: string, init?: RequestInit) => new Promise((_resolve, reject) => {
                init?.signal?.addEventListener('abort', () => reject(new DOMException('timed out', 'TimeoutError')));
            })));
            const pending = pingServer();
            await vi.advanceTimersByTimeAsync(PING_TIMEOUT_MS);
            expect(await pending).toBe(-1);                            // a hung request no longer keeps the menu waiting
        } finally {
            vi.useRealTimers();
        }
    });
});

describe('a refused token is refreshed once (task 43.10)', () => {
    type Reply = {status: number; body?: unknown};

    function serve(api: Reply[], refresh: Reply) {
        const seen: { url: string; auth: string | undefined }[] = [];
        vi.stubGlobal('fetch', vi.fn(async (url: string, init: RequestInit = {}) => {
            const headers = (init.headers ?? {}) as Record<string, string>;
            seen.push({url: String(url), auth: headers.Authorization});
            const reply = String(url).endsWith('/auth/refresh') ? refresh : api.shift() ?? {status: 200};
            return {ok: reply.status < 400, status: reply.status, json: async () => reply.body ?? {}} as Response;
        }));
        return seen;
    }

    it('a 401 refreshes the session and repeats the request with the new token', async () => {
        setToken('old');
        const seen = serve([{status: 401}, {status: 200, body: {id: 3}}], {status: 200, body: {access_token: 'fresh'}});
        expect(await apiRequest<{ id: number }>('/profile/me')).toEqual({id: 3});
        expect(seen.map((s) => [s.url.split('/api/v1')[1], s.auth])).toEqual([
            ['/profile/me', 'Bearer old'], ['/auth/refresh', undefined], ['/profile/me', 'Bearer fresh']]);
    });

    it('the coded refusal (not_authenticated, PR #976) is refreshed and repeated like the old bare one', async () => {
        setToken('old');
        const refused = {status: 401, body: {detail: {code: 'not_authenticated', params: {}, message: 'Could not validate credentials'}}};
        const seen = serve([refused, {status: 200, body: {id: 3}}], {status: 200, body: {access_token: 'fresh'}});
        expect(await apiRequest<{ id: number }>('/profile/me')).toEqual({id: 3});
        expect(seen.map((s) => s.auth)).toEqual(['Bearer old', undefined, 'Bearer fresh']);
    });

    it('a visitor without a token gets the 401 back and nothing is refreshed (no loop)', async () => {
        setToken(null);
        const seen = serve([{status: 401, body: {detail: {code: 'not_authenticated', params: {}}}}], {status: 200, body: {access_token: 'x'}});
        expect((await apiResponse('/tournaments')).status).toBe(401);
        expect(seen.map((s) => s.url.split('/api/v1')[1])).toEqual(['/tournaments']);
    });

    it('no session: the 401 comes back and the player is logged out', async () => {
        setToken('old');
        serve([{status: 401}], {status: 401});
        const res = await apiResponse('/profile/me');
        expect(res.status).toBe(401);
        const {getToken} = await import('../authToken');
        expect(getToken()).toBeNull();
    });

    it('requests that got a 401 at once share one refresh', async () => {
        setToken('old');
        const seen = serve([{status: 401}, {status: 401}, {status: 200}, {status: 200}], {status: 200, body: {access_token: 'fresh'}});
        await Promise.all([apiResponse('/a'), apiResponse('/b')]);
        expect(seen.filter((s) => s.url.endsWith('/auth/refresh'))).toHaveLength(1);
    });

    it('a caller that passes the refused token itself gets the repeat with the new one', async () => {
        setToken('old');
        const seen = serve([{status: 401}, {status: 200}], {status: 200, body: {access_token: 'fresh'}});
        await apiResponse('/games/save', {method: 'POST', body: '{}', headers: {Authorization: 'Bearer old'}});
        expect(seen.filter((s) => !s.url.endsWith('/auth/refresh')).map((s) => s.auth)).toEqual(['Bearer old', 'Bearer fresh']);
    });

    it('a logout while the request was on its way is not undone by a refresh', async () => {
        setToken('old');
        let answer: (value: Response) => void = () => undefined;
        const seen: string[] = [];
        vi.stubGlobal('fetch', vi.fn((url: string) => {
            seen.push(String(url));
            if (String(url).endsWith('/auth/refresh')) {
                return Promise.resolve({ok: true, status: 200, json: async () => ({access_token: 'fresh'})} as Response);
            }
            return new Promise<Response>((resolve) => { answer = resolve; });
        }));
        const pending = apiResponse('/profile/me');
        setToken(null);                                    // the player logs out meanwhile
        answer({ok: false, status: 401, json: async () => ({})} as Response);
        expect((await pending).status).toBe(401);
        const {getToken} = await import('../authToken');
        expect(getToken()).toBeNull();
        expect(seen.some((u) => u.endsWith('/auth/refresh'))).toBe(false);
    });

    it('a signed-in /auth/ route (devices, 2FA, password) is refreshed and repeated like any other (review of 11.12)', async () => {
        for (const path of ['/auth/sessions', '/auth/logout-all', '/auth/change-password', '/auth/2fa/enable',
            '/auth/oauth/identities']) {
            setToken('old');
            const seen = serve([{status: 401}, {status: 200}], {status: 200, body: {access_token: 'fresh'}});
            expect((await apiResponse(path, {method: 'POST'})).status).toBe(200);
            expect(seen.map((s) => s.url.split('/api/v1')[1])).toEqual([path, '/auth/refresh', path]);
        }
    });

    it('the sign-in paths keep their 401 as the answer', () => {
        for (const path of ['/auth/login', '/auth/register', '/auth/restore', '/auth/refresh', '/auth/logout',
            '/auth/oauth/google/signup', '/auth/login?next=1']) {
            expect(isSignInPath(path)).toBe(true);
        }
        expect(isSignInPath('/auth/logout-all')).toBe(false);
        expect(isSignInPath('/auth/sessions')).toBe(false);
    });

    it('no token, or the sign-in itself: the 401 is the answer, no refresh', async () => {
        const seen = serve([{status: 401}, {status: 401}], {status: 200, body: {access_token: 'x'}});
        await apiResponse('/profile/me');
        setToken('jwt');
        await apiResponse('/auth/login', {method: 'POST'});
        expect(seen.some((s) => s.url.endsWith('/auth/refresh'))).toBe(false);
    });
});

describe('apiChecked', () => {
    const isScore = shape<{score: number}>({score: isNumber});

    it('an answer that fits is returned', async () => {
        stubFetch({json: async () => ({score: 3, extra: 'allowed'})});
        await expect(apiChecked('/score', isScore)).resolves.toEqual({score: 3, extra: 'allowed'});
    });

    it('a broken answer is a clear UiError, not a crash later, and leaves its path in the breadcrumbs', async () => {
        stubFetch({json: async () => ({score: 'three'})});
        const err = await apiChecked('/score', isScore).catch((e: unknown) => e);
        expect(err).toBeInstanceOf(UiError);
        expect((err as UiError).ui).toEqual({key: 'common.unexpectedAnswer'});
        expect(getBreadcrumbs().some((c) => c.name === 'unexpected answer /score')).toBe(true);
    });

    it('an answer that is not JSON is the same UiError', async () => {
        stubFetch({json: async () => { throw new SyntaxError('Unexpected token <'); }});
        await expect(apiChecked('/score', isScore)).rejects.toMatchObject({ui: {key: 'common.unexpectedAnswer'}});
    });

    it('an abort or a dropped network while the body is read is not taken for a broken answer (48.16 step 11 review)', async () => {
        const broken = () => getBreadcrumbs().filter((c) => c.name === 'unexpected answer /score').length;
        const before = broken();
        const abort = new DOMException('aborted', 'AbortError');
        stubFetch({json: async () => { throw abort; }});
        await expect(apiChecked('/score', isScore)).rejects.toBe(abort);
        const res = {status: 200, json: async () => { throw new TypeError('network'); }} as unknown as Response;
        await expect(readChecked(res, '/score', isScore)).rejects.toThrow('network');
        expect(broken()).toBe(before);
    });

    it('a refusal keeps its own error code', async () => {
        stubFetch({ok: false, status: 404, json: async () => ({detail: {code: 'not_found'}})});
        const err = await apiChecked('/score', isScore).catch((e: unknown) => e);
        expect(err).toBeInstanceOf(UiError);
        expect((err as UiError).ui).not.toEqual({key: 'common.unexpectedAnswer'});
    });
});
