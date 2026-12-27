// A page left open across a release (production 06.12.2026: "Failed to fetch dynamically imported module …/EvalChart"):
// the error is recognised in every browser's wording, the page reloads once onto the new release, and not again within
// the guard window - a chunk that is really missing must not make the page reload forever. Who reloads (task 39.176):
// a failed import nobody handled, and a caller that cannot do without its chunk; Vite's own preload event is left to the
// caller, so a handled failure (a chunk fetched ahead of need) never reloads and an import never resolves empty.

import {afterEach, beforeAll, beforeEach, describe, expect, it, vi} from 'vitest';
import {RELOAD_GUARD_MS, installStaleBundleReload, isStaleChunkError, reloadForNewRelease, reloadIfStaleChunk} from '../staleBundle';
import {getBreadcrumbs} from '../breadcrumbs';

afterEach(() => sessionStorage.clear());

describe('staleBundle', () => {
    it.each([
        'Failed to fetch dynamically imported module: https://regence.club/assets/EvalChart-Bm8MJbvn.js',
        'error loading dynamically imported module: https://regence.club/assets/x.js',
        'Importing a module script failed.',
        'Unable to preload CSS for https://regence.club/assets/EvalChart-Bm8MJbvn.css',
    ])('"%s" is a stale chunk', (message) => {
        expect(isStaleChunkError(new Error(message))).toBe(true);
    });

    it('other errors are not', () => {
        expect(isStaleChunkError(new Error('Cannot read properties of undefined'))).toBe(false);
        expect(isStaleChunkError(undefined)).toBe(false);
    });

    it('reloads once, not again inside the guard window, and again after it', () => {
        const reload = vi.fn();
        const t0 = 1_000_000;
        expect(reloadForNewRelease(t0, reload)).toBe(true);
        expect(reloadForNewRelease(t0 + RELOAD_GUARD_MS - 1, reload)).toBe(false);
        expect(reloadForNewRelease(t0 + RELOAD_GUARD_MS, reload)).toBe(true);
        expect(reload).toHaveBeenCalledTimes(2);
        expect(getBreadcrumbs().at(-1)).toMatchObject({kind: 'reload', name: 'stale chunk of an old release'});   // 39.60
    });
});

describe('who reloads (task 39.176)', () => {
    const reload = vi.fn();
    const chunkGone = new Error('Failed to fetch dynamically imported module: https://regence.club/assets/AuthModal-x.js');
    beforeAll(() => installStaleBundleReload(reload));
    beforeEach(() => reload.mockClear());

    /** An unhandled rejection as the browser fires it (jsdom has no PromiseRejectionEvent). */
    function unhandled(reason: unknown): void {
        window.dispatchEvent(Object.assign(new Event('unhandledrejection'), {reason}));
    }

    it('Vite\'s preload error is left to its caller: not prevented, no reload', () => {
        const event = Object.assign(new Event('vite:preloadError', {cancelable: true}), {payload: chunkGone});
        window.dispatchEvent(event);
        // Not prevented, Vite rethrows the error: the import rejects with it and never resolves with no module.
        expect(event.defaultPrevented).toBe(false);
        expect(reload).not.toHaveBeenCalled();
        expect(sessionStorage.length).toBe(0);   // no reload attempted by any path: the guard writes before reloading
    });

    it('a failed import nobody handled reloads once within the guard; another unhandled error does not', () => {
        unhandled(new Error('network down'));
        expect(reload).not.toHaveBeenCalled();
        unhandled(chunkGone);
        unhandled(chunkGone);
        expect(reload).toHaveBeenCalledTimes(1);
    });

    it('a caller that cannot do without its chunk reloads through reloadIfStaleChunk; another error keeps the page', () => {
        expect(reloadIfStaleChunk(new Error('bad answer'), reload)).toBe(false);
        expect(reloadIfStaleChunk(new Error('Unable to preload CSS for https://regence.club/assets/x.css'), reload)).toBe(true);
        expect(reload).toHaveBeenCalledTimes(1);
    });
});
