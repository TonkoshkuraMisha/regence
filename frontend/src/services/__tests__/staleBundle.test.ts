// A page left open across a release (production 06.12.2026: "Failed to fetch dynamically imported module …/EvalChart"):
// the error is recognised in every browser's wording, the page reloads once onto the new release, and not again within
// the guard window - a chunk that is really missing must not make the page reload forever.

import {afterEach, describe, expect, it, vi} from 'vitest';
import {RELOAD_GUARD_MS, isStaleChunkError, reloadForNewRelease} from '../staleBundle';
import {getBreadcrumbs} from '../breadcrumbs';

afterEach(() => sessionStorage.clear());

describe('staleBundle', () => {
    it.each([
        'Failed to fetch dynamically imported module: https://regence.club/assets/EvalChart-Bm8MJbvn.js',
        'error loading dynamically imported module: https://regence.club/assets/x.js',
        'Importing a module script failed.',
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
