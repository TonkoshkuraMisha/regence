// --- FILE: frontend/src/hooks/useClickOutside.ts ---
// Closing a dropdown or a menu on a press outside it (task 48.13, step 5): the account menu (App.tsx), the main menu
// (nav/MainNav.tsx) and the board's appearance dropdown (Chessboard.tsx) each had their own copy of this listener.
// A mousedown anywhere on the document outside the element calls onOutside; active=false (a closed dropdown) adds no
// listener at all. The latest onOutside is always called, without re-adding the listener on every render.

import {useEffect, useRef} from 'react';
import type {RefObject} from 'react';

/** Calls onOutside on a mousedown outside ref's element while active. */
export function useClickOutside(ref: RefObject<HTMLElement | null>, onOutside: () => void, active = true): void {
    const handler = useRef(onOutside);
    handler.current = onOutside;
    useEffect(() => {
        if (!active) return;
        const onDown = (event: MouseEvent) => {
            if (ref.current && !ref.current.contains(event.target as Node)) handler.current();
        };
        document.addEventListener('mousedown', onDown);
        return () => document.removeEventListener('mousedown', onDown);
    }, [ref, active]);
}
