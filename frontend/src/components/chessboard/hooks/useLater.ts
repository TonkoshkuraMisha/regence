// --- FILE: frontend/src/components/chessboard/hooks/useLater.ts ---
// Delayed actions that belong to a component (task 42.20): `later(fn, ms)` runs fn after ms unless the component has
// unmounted by then - every pending timer is cleared on unmount, so a status that clears itself after 3 s ("draw
// declined", "link copied") never fires into a board that is already gone. A bare setTimeout kept its closure alive and
// called the setter after the page changed. No data source: the timers are the browser's.

import {useCallback, useEffect, useRef} from 'react';

export type Later = (action: () => void, delayMs: number) => void;

export function useLater(): Later {
    const timers = useRef(new Set<ReturnType<typeof setTimeout>>());

    useEffect(() => {
        const pending = timers.current;
        return () => {
            pending.forEach(clearTimeout);
            pending.clear();
        };
    }, []);

    return useCallback((action: () => void, delayMs: number) => {
        const timer = setTimeout(() => {
            timers.current.delete(timer);
            action();
        }, delayMs);
        timers.current.add(timer);
    }, []);
}
