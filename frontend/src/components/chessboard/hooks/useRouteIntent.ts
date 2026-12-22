// Taking a route intent once (task 48.13, step 23): what another page asked the board to do (chessboard/routeIntent.ts)
// is acted on when it arrives, and the router's state is cleared then, so a reload or a later render does not repeat it.
// An intent the board cannot take yet (a game is on it) is left in place, as before. One rule instead of the same effect
// written for every sender.

import {useEffect} from 'react';

/** What take returns when the board cannot take the intent now: the intent stays in the router's state. */
export const NOT_NOW = false;

/**
 * Acts on the intent when it arrives: take does the work, or returns NOT_NOW to leave the intent untaken; then clear
 * removes it from the router's state. take and clear are read at that moment, not kept.
 */
export function useRouteIntent<T>(intent: T | null | undefined, take: (intent: T) => boolean | void, clear: () => void): void {
    useEffect(() => {
        if (!intent) return;
        if (take(intent) === NOT_NOW) return;
        clear();
    }, [intent]); // eslint-disable-line react-hooks/exhaustive-deps -- a route intent is taken once, when it arrives
}
