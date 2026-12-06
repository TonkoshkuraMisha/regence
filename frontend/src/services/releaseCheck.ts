// --- FILE: frontend/src/services/releaseCheck.ts ---
// Whether a newer release of the site is out than the one this page runs (production 06.12.2026: a phone tab opened
// before a release kept running the old code for hours - iOS browsers bring a tab back from memory without reloading -
// so fixes "did not work" for the owner while a fresh page had them).
//
// The page knows its own build by the script it was started from (/assets/index-<hash>.js in index.html). The check
// fetches index.html again (nginx serves it with Cache-Control: no-cache, the service worker goes to the network for
// it) and compares the entry script. It runs when the tab becomes visible again (at most once per MIN_GAP_MS) and
// every CHECK_EVERY_MS. A newer release is taken by a quiet reload - only outside a live game; during one nothing
// happens (no banner either, owner's decision of 06.12.2026: a phone has pull-to-refresh), and the first check after
// the game reloads.
// In development (Vite, no hashed entry script) the check is off.

/** How often an open page checks for a new release, ms. */
export const CHECK_EVERY_MS = 10 * 60_000;
/** A tab that becomes visible again does not check more often than this, ms. */
export const MIN_GAP_MS = 60_000;
const ENTRY = /\/assets\/index-[\w-]+\.js/;

let gameInProgress = false;
let lastCheckAt = 0;

/** The entry script this page was started from, or null (development, tests). */
export function currentEntry(doc: Document = document): string | null {
    const scripts = Array.from(doc.querySelectorAll<HTMLScriptElement>('script[type="module"][src]'));
    for (const script of scripts) {
        const match = ENTRY.exec(script.getAttribute('src') ?? '');
        if (match) return match[0];
    }
    return null;
}

/** The entry script named by a fresh index.html, or null when it cannot be read. */
export function entryOf(html: string): string | null {
    return ENTRY.exec(html)?.[0] ?? null;
}

/** Whether the page is behind the release index.html now names. */
export function isNewer(current: string | null, served: string | null): boolean {
    return Boolean(current && served && current !== served);
}

/**
 * The board tells whether a live game is on (Chessboard), so a new release does not reload the page mid-game. When the
 * game ends the page is not reloaded at once - the player is reading the result; the next check (the tab shown again,
 * or the timer) takes the release.
 */
export function setGameInProgress(on: boolean): void {
    gameInProgress = on;
}

/** Asks the server which release is current and reloads onto a newer one, outside a live game only. */
export async function checkForNewRelease(
    fetchIndex: () => Promise<string> = async () => (await fetch('/', {cache: 'no-store'})).text(),
    reload: () => void = () => window.location.reload(),
    now: number = Date.now(),
): Promise<void> {
    const current = currentEntry();
    if (!current) return;
    lastCheckAt = now;
    let served: string | null;
    try {
        served = entryOf(await fetchIndex());
    } catch {
        return;  // no network or the site is restarting: try again next time
    }
    if (!isNewer(current, served)) return;
    if (!gameInProgress) reload();
}

/** Starts the checks (main.tsx): when the tab is shown again and on a timer. */
export function installReleaseCheck(): void {
    if (!currentEntry()) return;
    document.addEventListener('visibilitychange', () => {
        if (document.visibilityState === 'visible' && Date.now() - lastCheckAt >= MIN_GAP_MS) void checkForNewRelease();
    });
    window.setInterval(() => void checkForNewRelease(), CHECK_EVERY_MS);
}

/** Test hook: back to the start. */
export function resetReleaseCheckForTests(): void {
    gameInProgress = false;
    lastCheckAt = 0;
}
