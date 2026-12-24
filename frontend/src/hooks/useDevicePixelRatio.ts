// --- FILE: frontend/src/hooks/useDevicePixelRatio.ts ---
// The screen's device pixels per CSS pixel (window.devicePixelRatio: 1 on a plain screen, 1.25 at Windows' 125 %, 2 on a
// Retina screen; browser zoom changes it too), kept current when the window moves to another screen or the player
// zooms. A "(resolution: Ndppx)" media query matches only the ratio it names, so its change event fires once the ratio
// is another; the hook then reads the new ratio and listens with a query for that one. Without matchMedia (tests, very
// old browsers) the ratio is read as it is. Used where a size must fall on whole device pixels (ui/MiniDiagram.tsx).

import {useSyncExternalStore} from 'react';

/** The ratio now; 1 where the browser gives none. */
function currentRatio(): number {
    return typeof window !== 'undefined' && window.devicePixelRatio > 0 ? window.devicePixelRatio : 1;
}

/** Calls `onChange` each time the ratio changes; returns the unsubscribe. */
function subscribe(onChange: () => void): () => void {
    if (typeof window === 'undefined' || typeof window.matchMedia !== 'function') return () => undefined;
    let list = window.matchMedia(`(resolution: ${currentRatio()}dppx)`);
    const handle = () => {
        list.removeEventListener('change', handle);
        list = window.matchMedia(`(resolution: ${currentRatio()}dppx)`);
        list.addEventListener('change', handle);
        onChange();
    };
    list.addEventListener('change', handle);
    return () => list.removeEventListener('change', handle);
}

/** Device pixels per CSS pixel of the screen the page is on, kept current. */
export function useDevicePixelRatio(): number {
    return useSyncExternalStore(subscribe, currentRatio, () => 1);
}
