// --- FILE: frontend/src/hooks/useDevicePixelRatio.ts ---
// The screen's device pixels per CSS pixel (window.devicePixelRatio: 1 on a plain screen, 1.25 at Windows' 125 %, 2 on a
// Retina screen; browser zoom changes it too), kept current when the window moves to another screen or the player
// zooms. A "(resolution: Ndppx)" media query matches only the ratio it names, so its change event fires once the ratio
// is another; the store then reads the new ratio and listens with a query for that one. One query serves every
// component (a catalogue page draws dozens of diagrams), armed while anyone listens. Without matchMedia (tests, very old
// browsers) the ratio is read as it is. chessboard/hooks/useMediaQuery.ts answers one fixed query with yes or no, so it
// cannot give the number. Used where a size must fall on whole device pixels: every board (ui/boardGeometry.ts).

import {useSyncExternalStore} from 'react';

/** The components waiting for a change of the ratio. */
const listeners = new Set<() => void>();
/** The query for the ratio now and its handler, while anyone listens. */
let armed: { list: MediaQueryList; handle: () => void } | null = null;

/** The ratio now; 1 where the browser gives none. */
function currentRatio(): number {
    return typeof window !== 'undefined' && window.devicePixelRatio > 0 ? window.devicePixelRatio : 1;
}

/** Listens with a query for the ratio now; on a change, listens for the new ratio and tells every component. */
function arm(): void {
    const list = window.matchMedia(`(resolution: ${currentRatio()}dppx)`);
    const handle = () => {
        list.removeEventListener('change', handle);
        arm();
        listeners.forEach((listener) => listener());
    };
    list.addEventListener('change', handle);
    armed = {list, handle};
}

/** Calls `onChange` each time the ratio changes; returns the unsubscribe. */
function subscribe(onChange: () => void): () => void {
    if (typeof window === 'undefined' || typeof window.matchMedia !== 'function') return () => undefined;
    listeners.add(onChange);
    if (!armed) arm();
    return () => {
        listeners.delete(onChange);
        if (listeners.size === 0 && armed) {
            armed.list.removeEventListener('change', armed.handle);
            armed = null;
        }
    };
}

/** Device pixels per CSS pixel of the screen the page is on, kept current. */
export function useDevicePixelRatio(): number {
    return useSyncExternalStore(subscribe, currentRatio, () => 1);
}
