// --- FILE: frontend/src/components/chessboard/hooks/useSocketFallback.ts ---
// The delayed HTTP repeat of a socket action (task 48.13, step 89, from useGameSocket.ts; review 03.12.2026, independent
// review of C-15). A socket can look open while the network is gone (a sleeping laptop): an action sent through it is
// then repeated over HTTP once if it still had no effect after SOCKET_FALLBACK_MS. One pending repeat per action, so a
// queue join and an accept do not cancel each other's; the timers die with the board.

import {useCallback, useEffect, useRef} from 'react';

/** How long a socket action may stay without effect before its HTTP repeat, ms. */
export const SOCKET_FALLBACK_MS = 5000;

/** Returns fallbackLater(action, stillNeeded, run): run once after SOCKET_FALLBACK_MS if stillNeeded() then. */
export function useSocketFallback() {
    const timersRef = useRef<Record<string, ReturnType<typeof setTimeout>>>({});
    useEffect(() => () => {
        Object.values(timersRef.current).forEach(clearTimeout);
    }, []);
    return useCallback((action: string, stillNeeded: () => boolean, run: () => Promise<void>) => {
        const timers = timersRef.current;
        if (timers[action]) clearTimeout(timers[action]);
        timers[action] = setTimeout(() => {
            delete timers[action];
            if (stillNeeded()) void run();
        }, SOCKET_FALLBACK_MS);
    }, []);
}
