// --- FILE: frontend/src/hooks/useBoardRoom.ts ---
// The room a page offers a board that is as wide as the page gives it: the width of the element the board stands in,
// measured on the real page and kept current, from which ui/boardGeometry.ts takes the largest board of whole-pixel
// squares that fits (owner, 25.12.2026: the page decides the room, the board its own pixels). The element must take its
// width from the page, not from the board (a block or "w-full" box): the board is then never wider than its room, and a
// board narrower than its room leaves the room as it is. Measured in a layout effect, so the first painted frame already
// has the whole-pixel board, and again whenever the room changes size (ResizeObserver). The width is the layout width,
// which a CSS transform of an ancestor does not change (a dialog's opening scale must not shrink the board for good).
// null before the first measurement, for an element not laid out (width 0) and where ResizeObserver is missing (jsdom in
// tests, very old browsers): the board then fills its room as boards did before.

import {useCallback, useLayoutEffect, useState} from 'react';

/** The element's layout width in CSS px, fractions kept, untouched by transforms; 0 for an element not laid out. */
function layoutWidth(node: HTMLElement): number {
    const width = Number.parseFloat(getComputedStyle(node).width);
    return Number.isFinite(width) ? width : node.offsetWidth;
}

/** A ref for the room element and its width in CSS px (null while unknown, see above). */
export function useBoardRoom<T extends HTMLElement = HTMLDivElement>(): [(node: T | null) => void, number | null] {
    const [node, setNode] = useState<T | null>(null);
    const [width, setWidth] = useState<number | null>(null);
    useLayoutEffect(() => {
        if (!node || typeof ResizeObserver === 'undefined') {
            setWidth(null);
            return undefined;
        }
        const read = (measured: number) => setWidth(measured > 0 ? measured : null);
        read(layoutWidth(node));
        const observer = new ResizeObserver((entries) => {
            const last = entries[entries.length - 1];
            read(last ? last.contentRect.width : layoutWidth(node));
        });
        observer.observe(node);
        return () => observer.disconnect();
    }, [node]);
    const ref = useCallback((element: T | null) => setNode(element), []);
    return [ref, width];
}
