// --- FILE: frontend/src/test/fastSaveRetries.ts ---
// Board tests that make a game save fail: the pauses between its repeats (useBotGame SAVE_RETRY_DELAYS_MS, 2-15 s) are cut
// to 1 ms for the test, and put back after it.

import {SAVE_RETRY_DELAYS_MS} from '../components/chessboard/hooks/useBotGame';

/** Shortens the save repeats; returns the function that restores them. */
export function fastSaveRetries(): () => void {
    const delays = SAVE_RETRY_DELAYS_MS.splice(0, SAVE_RETRY_DELAYS_MS.length, ...SAVE_RETRY_DELAYS_MS.map(() => 1));
    return () => {
        SAVE_RETRY_DELAYS_MS.splice(0, SAVE_RETRY_DELAYS_MS.length, ...delays);
    };
}
