// The pause a trainer takes after a refusal by the request limit (task 48.44): services/tablebase.ts, limitWaitMs and
// probeTablebasePatiently.
import {afterEach, describe, expect, it, vi} from 'vitest';
import {UiError} from '../apiErrors';
import {uiMessage} from '../../i18n';
import {LIMIT_WAIT_MAX_MS, limitWaitMs, probeTablebasePatiently} from '../tablebase';

const refusal = (retryAfter: unknown) => new UiError(uiMessage('serverErrors.engine_rate_limited', {retry_after: retryAfter as number}));

describe('limitWaitMs', () => {
    it('the server\'s retry_after, at least a second and at most the cap', () => {
        expect(limitWaitMs(refusal(4))).toBe(4000);
        expect(limitWaitMs(refusal(0))).toBe(1000);
        expect(limitWaitMs(refusal('soon'))).toBe(1000);
        expect(limitWaitMs(refusal(600))).toBe(LIMIT_WAIT_MAX_MS);
    });

    it('any other failure is not waited out', () => {
        expect(limitWaitMs(new UiError(uiMessage('serverErrors.engine_busy')))).toBeNull();
        expect(limitWaitMs(new TypeError('Failed to fetch'))).toBeNull();
    });
});

describe('probeTablebasePatiently', () => {
    afterEach(() => {
        vi.useRealTimers();
        vi.unstubAllGlobals();
    });

    it('a refused request is asked again after the pause, and the pause is told', async () => {
        vi.useFakeTimers();
        const limited = {ok: false, status: 429, headers: new Headers({'Retry-After': '2'}),
            json: async () => ({detail: {code: 'engine_rate_limited', params: {retry_after: 2}}})} as Response;
        const fine = {ok: true, status: 200, json: async () => ({category: 'draw', dtm: 0, dtz: 0, best: null})} as Response;
        const fetchMock = vi.fn().mockResolvedValueOnce(limited).mockResolvedValueOnce(fine);
        vi.stubGlobal('fetch', fetchMock);
        const waits: number[] = [];
        const probe = probeTablebasePatiently('8/8/8/4k3/8/8/8/KQ6 w - - 0 1', {}, (ms) => waits.push(ms));
        await vi.advanceTimersByTimeAsync(1999);
        expect(fetchMock).toHaveBeenCalledTimes(1);      // not before the pause the server named
        await vi.advanceTimersByTimeAsync(1);
        await expect(probe).resolves.toMatchObject({category: 'draw'});
        expect(waits).toEqual([2000]);
        expect(fetchMock).toHaveBeenCalledTimes(2);
    });
});
