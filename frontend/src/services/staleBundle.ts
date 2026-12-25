// --- FILE: frontend/src/services/staleBundle.ts ---
// A page opened before a release asks for one of its lazily loaded parts (a chunk such as the evaluation chart after a
// game), but the release replaced the files and that chunk is gone: the import fails and the page used to crash into the
// error screen (production 06.12.2026, "Failed to fetch dynamically imported module: …/EvalChart-….js" in the middle
// of a game). The page now reloads itself once onto the new release instead; a game against a person comes back from
// the server (my-active), a bot game from its saved snapshot.
//
// Who reloads (task 39.176): only what cannot go on without its chunk - the error boundaries of a page, a window and an
// optional block (services/renderErrors.ts), the language catalog a player chose or starts in (i18n: setLanguage,
// loadStartCatalog) and the site skins' styles (config/siteSkin.ts), each through reloadIfStaleChunk - and any failed
// import nobody handled (an unhandled rejection, installStaleBundleReload in main.tsx). A chunk fetched ahead of need
// (the sign-in window for a guest, the tournament celebration, the after-game cards) only logs its failure: the page
// asks again when it needs the chunk. Vite's own vite:preloadError event is left alone: a listener that reloaded on it
// reloaded a guest's page in the middle of whatever they did even when the caller handled the failure, and once it
// prevented the error Vite resolved the import with no module, so a loader such as .then((m) => m.X) threw an error
// unlike a chunk failure - the error screen and a report while the page was going away. A reload is attempted at most
// once per RELOAD_GUARD_MS, so a chunk that is really missing does not loop - the error screen then shows as before.

import {addBreadcrumb} from './breadcrumbs';

/**
 * Messages of a failed dynamic import in Chrome, Firefox and Safari, and Vite's own when a chunk's stylesheet cannot be
 * fetched (its preload helper fails the import before importing the module).
 */
const STALE_CHUNK_MESSAGES = [
    'Failed to fetch dynamically imported module',
    'error loading dynamically imported module',
    'Importing a module script failed',
    'Unable to preload CSS',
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

/**
 * For a caller that cannot go on without the chunk it imported (see the file header): reloads onto the new release when
 * the import failed for a missing chunk, within the guard. Returns whether the page is reloading.
 */
export function reloadIfStaleChunk(error: unknown, reload?: () => void): boolean {
    return isStaleChunkError(error) && reloadForNewRelease(Date.now(), reload);
}

/** Reloads for a failed lazy import nobody handled (called once from main.tsx); see the file header for the rest. */
export function installStaleBundleReload(reload?: () => void): void {
    window.addEventListener('unhandledrejection', (event) => {
        reloadIfStaleChunk(event.reason, reload);
    });
}
