// --- FILE: frontend/src/hooks/useEscapeKey.ts ---
// Esc on the page (task 48.13, step 47): the play board (clears the selection, premoves, the promotion window and the
// appearance dropdown), the game viewer (clears the player's marks, closes the appearance panel) and the sign-in window
// (closes it) each had their own copy of this window keydown listener. While active, an Escape keydown anywhere on the
// window calls onEscape; active=false adds no listener. The latest onEscape is always called, without re-adding the
// listener on every render (the same pattern as useClickOutside).

import {useEffect, useRef} from 'react';

/** Calls onEscape when Escape is pressed while active. */
export function useEscapeKey(onEscape: () => void, active = true): void {
    const handler = useRef(onEscape);
    handler.current = onEscape;
    useEffect(() => {
        if (!active) return;
        const onKey = (event: KeyboardEvent) => {
            if (event.key === 'Escape') handler.current();
        };
        window.addEventListener('keydown', onKey);
        return () => window.removeEventListener('keydown', onKey);
    }, [active]);
}
