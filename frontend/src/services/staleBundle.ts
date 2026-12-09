// --- FILE: frontend/src/services/staleBundle.ts ---
// A page opened before a release asks for one of its lazily loaded parts (a chunk such as the evaluation chart after a
// game), but the release replaced the files and that chunk is gone: the import fails and the page used to crash into the
// error screen (production 06.12.2026, "Failed to fetch dynamically imported module: …/EvalChart-….js" in the middle
// of a game). The page now reloads itself once onto the new release instead; a game against a person comes back from
// the server (my-active), a bot game from its saved snapshot.
//
// Wired in main.tsx (Vite's vite:preloadError and unhandled rejections) and in PageErrorBoundary (a lazy component that
// failed while rendering). A reload is attempted at most once per RELOAD_GUARD_MS, so a chunk that is really missing
// does not loop - the error screen then shows as before.

import {addBreadcrumb} from './breadcrumbs';

/** Messages of a failed dynamic import in Chrome, Firefox and Safari. */
const STALE_CHUNK_MESSAGES = [
    'Failed to fetch dynamically imported module',
    'error loading dynamically imported module',
    'Importing a module script failed',
];
/** At most one automatic reload in this window (per tab), ms. */
export const RELOAD_GUARD_MS = 30_000;
const STORAGE_KEY = 'regence_stale_bundle_reload_at';

/** Whether an error is a lazily loaded part of the page that could not be fetched (a release replaced it). */
export function isStaleChunkError(error: unknown): boolean {
    const message = error instanceof Error ? error.message : String(error ?? '');
    return STALE_CHUNK_MESSAGES.some((text) => message.includes(text));
}

/**
 * Reloads the page onto the new release unless it already did so within RELOAD_GUARD_MS. Returns whether a reload was
 * started (the caller then shows nothing - the page is going away).
 */
export function reloadForNewRelease(now: number = Date.now(), reload: () => void = () => window.location.reload()): boolean {
    let last = 0;
    try {
        last = Number(sessionStorage.getItem(STORAGE_KEY) || 0);
    } catch {
        // storage blocked: without the guard a reload could repeat, so do not reload at all
        return false;
    }
    if (now - last < RELOAD_GUARD_MS) return false;
    try {
        sessionStorage.setItem(STORAGE_KEY, String(now));
    } catch {
        return false;
    }
    addBreadcrumb('reload', 'stale chunk of an old release');   // the new page's "reload" report says why (39.60)
    reload();
    return true;
}

/** Listens for failed lazy imports outside React rendering (called once from main.tsx). */
export function installStaleBundleReload(): void {
    window.addEventListener('vite:preloadError', (event) => {
        if (reloadForNewRelease()) event.preventDefault();
    });
    window.addEventListener('unhandledrejection', (event) => {
        if (isStaleChunkError(event.reason)) reloadForNewRelease();
    });
}
