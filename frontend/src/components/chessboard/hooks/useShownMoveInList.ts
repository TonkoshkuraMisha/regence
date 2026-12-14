// --- FILE: frontend/src/components/chessboard/hooks/useShownMoveInList.ts ---
// The move list follows the shown move (task 48.13, step 12 - one hook for the board and the game viewer, which each had
// their own copy of this effect): the active move goes to the middle of the list window (scrollMove.ts - only the list
// scrolls, never the page or the board). With no active move the list goes to its end on the live board (no move shown
// means the live position) and to its top in the viewer (no move shown means the start position).

import {useEffect} from 'react';
import type {RefObject} from 'react';
import {scrollMoveIntoList} from '../scrollMove';

/** Where the list goes when no move is marked active: the live position (end) or the start position (top). */
export type NoShownMove = 'end' | 'top';

/**
 * Keeps the shown move in view. `activeSelector` finds the active move button inside the list; `viewIndex` -1 means no
 * move is shown; `moves` is the number of moves, so a new move on the live board scrolls the list too.
 */
export function useShownMoveInList(list: RefObject<HTMLElement | null>, activeSelector: string, viewIndex: number,
                                   moves: number, noShownMove: NoShownMove): void {
    useEffect(() => {
        const box = list.current;
        if (!box) return;
        const active = box.querySelector<HTMLElement>(activeSelector);
        if (active) scrollMoveIntoList(box, active);
        else if (viewIndex === -1) box.scrollTop = noShownMove === 'end' ? box.scrollHeight : 0;
    }, [list, activeSelector, viewIndex, moves, noShownMove]);
}
