// --- FILE: frontend/src/services/__tests__/sentryChunkFailure.test.ts ---
// The error reports' library is a chunk of its own (services/sentry.ts, task 36.6). When it fails to download, the page
// keeps going with a console warning and is not reloaded (task 39.176). The mock does what Vite's preload helper does
// in the built client: it fires vite:preloadError and, as nobody prevents it, the import fails with the browser's error.

import {expect, it, vi} from 'vitest';

const {chunkGone} = vi.hoisted(() => ({
    chunkGone: new Error('Failed to fetch dynamically imported module: https://regence.club/assets/index.esm-x.js'),
}));
vi.mock('@sentry/react', () => {
    const event = Object.assign(new Event('vite:preloadError', {cancelable: true}), {payload: chunkGone});
    window.dispatchEvent(event);
    if (!event.defaultPrevented) throw chunkGone;
    return {};
});

import {initSentry} from '../sentry';
import {installStaleBundleReload, isStaleChunkError} from '../staleBundle';

const reload = vi.fn();
installStaleBundleReload(reload);

it('a library chunk that fails to download only warns: the page is not reloaded', async () => {
    const warn = vi.spyOn(console, 'warn').mockImplementation(() => undefined);
    const run = initSentry('https://key@o1.ingest.de.sentry.io/2');
    expect(run.started).toBe(true);
    await run.ready;                                   // settles: monitoring never breaks the page
    expect(warn).toHaveBeenCalledTimes(1);
    const reported = warn.mock.calls[0][1] as Error & { cause?: unknown };
    expect(isStaleChunkError(reported) || isStaleChunkError(reported.cause)).toBe(true);   // a chunk failure indeed
    expect(reload).not.toHaveBeenCalled();
    expect(sessionStorage.length).toBe(0);             // no reload was even attempted: the guard writes first
});
