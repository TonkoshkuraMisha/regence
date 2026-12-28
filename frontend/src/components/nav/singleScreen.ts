// --- FILE: frontend/src/components/nav/singleScreen.ts ---
// Which pages are one screen tall (task 48.40): the window's height belongs to the board, the page does not scroll and
// the back bar steps aside (App.tsx). Two sources: the fixed routes of the game board (SINGLE_SCREEN_ROUTES - the hall,
// a challenge, a correspondence game, the game viewer) and any page that is showing the main board shell right now
// (board/MainBoardLayout.tsx claims the screen while it is mounted - a test while a question is on, a puzzle, a lesson),
// so a page that shows a list first and a board later gets the board's screen only for the board.

import {useLayoutEffect, useSyncExternalStore} from 'react';

/** Routes that are always the board's screen (moved here from App.tsx). */
const SINGLE_SCREEN_ROUTES: readonly RegExp[] = [
    /^\/$/,
    /^\/challenge\//,
    // A correspondence game and a simul board are played on the main board (task 48.36).
    /^\/correspondence\//,
    // The game viewer is the same screen with a board for the library and for games from other sites: otherwise the
    // move panel stretches over the whole game, and the page moves along with the current move.
    /^\/(game|library\/game|import\/game)\//,
];

let claims = 0;
const listeners = new Set<() => void>();

function notify(): void {
    listeners.forEach((listener) => listener());
}

function subscribe(listener: () => void): () => void {
    listeners.add(listener);
    return () => listeners.delete(listener);
}

/** Whether this path is one of the fixed board routes. */
export function isSingleScreenPath(pathname: string): boolean {
    return SINGLE_SCREEN_ROUTES.some((route) => route.test(pathname));
}

/**
 * The main board shell holds the screen while it is mounted (a counter: two shells never fight over it). The claim and
 * its release are layout effects: the store update re-renders App before the browser paints, so a board that mounts
 * after its data never shows one frame in the scrolling page with the back bar and then jumps up.
 */
export function useClaimSingleScreen(): void {
    useLayoutEffect(() => {
        claims += 1;
        notify();
        return () => {
            claims -= 1;
            notify();
        };
    }, []);
}

/** Whether the page is one screen tall now: a fixed board route or a mounted main board shell. */
export function useSingleScreen(pathname: string): boolean {
    const claimed = useSyncExternalStore(subscribe, () => claims > 0, () => false);
    return claimed || isSingleScreenPath(pathname);
}
