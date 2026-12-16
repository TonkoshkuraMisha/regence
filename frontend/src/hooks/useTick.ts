// --- FILE: frontend/src/hooks/useTick.ts ---
// Repeating work that pauses in a hidden tab (task 48.18). A poll of a list or the tick of a countdown that only shows
// time ran on in a background tab too - requests nobody reads and a phone's battery. everyWhileVisible(work, everyMs) is
// a drop-in for setInterval inside an effect: it runs while the page is visible, stops when the tab is hidden, and on the
// way back does the work at once (the list and the countdown are fresh the moment the player looks) before resuming.
// useTick is the same as a hook. Not for the game clock, the game socket, presence, an arena's "waiting for a pairing"
// mark or a countdown that counts by decrementing - those must keep running (they stay on setInterval). The one
// exception is a countdown whose point is to stop in a hidden tab: ArenaReturnButton must not move a hidden tab away, and
// the work done at once on return takes at most one second off its count (cold audit 16.12).

import {useEffect, useRef} from 'react';

/** Runs work every everyMs while the page is visible; returns the function that stops it for good. */
export function everyWhileVisible(work: () => void, everyMs: number): () => void {
    let timer: number | null = null;
    const start = () => {
        if (timer === null) timer = window.setInterval(work, everyMs);
    };
    const pause = () => {
        if (timer !== null) {
            window.clearInterval(timer);
            timer = null;
        }
    };
    const onVisibility = () => {
        if (document.hidden) {
            pause();
        } else if (timer === null) {
            work();          // back in view: fresh at once, not after a whole interval
            start();
        }
    };
    if (!document.hidden) start();
    document.addEventListener('visibilitychange', onVisibility);
    return () => {
        pause();
        document.removeEventListener('visibilitychange', onVisibility);
    };
}

/** everyWhileVisible as a hook: the latest work runs every everyMs while active and the page is visible. */
export function useTick(work: () => void, everyMs: number, active = true): void {
    const latest = useRef(work);
    useEffect(() => {
        latest.current = work;
    });
    useEffect(() => {
        if (!active) return undefined;
        return everyWhileVisible(() => latest.current(), everyMs);
    }, [everyMs, active]);
}
