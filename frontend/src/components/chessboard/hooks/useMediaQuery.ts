// --- FILE: frontend/src/components/chessboard/hooks/useMediaQuery.ts ---
// Whether a CSS media query matches now, updated when it starts or stops matching (window.matchMedia and its change event).
// Used where the layout differs by more than styles, so an element is rendered in one place only: the player bars stand
// beside the board on a wide screen and above and below it on a narrow one (Chessboard.tsx). Without matchMedia (tests,
// very old browsers) the answer is "no match": the narrow layout, which works everywhere.

import {useEffect, useState} from 'react';

function matches(query: string): boolean {
    return typeof window !== 'undefined' && typeof window.matchMedia === 'function' && window.matchMedia(query).matches;
}

/** True while the media query matches. */
export function useMediaQuery(query: string): boolean {
    const [match, setMatch] = useState(() => matches(query));
    useEffect(() => {
        if (typeof window === 'undefined' || typeof window.matchMedia !== 'function') return;
        const list = window.matchMedia(query);
        const onChange = () => setMatch(list.matches);
        onChange();
        list.addEventListener('change', onChange);
        return () => list.removeEventListener('change', onChange);
    }, [query]);
    return match;
}
