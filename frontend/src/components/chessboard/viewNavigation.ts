// --- FILE: frontend/src/components/chessboard/viewNavigation.ts ---
// Paging through a game on the board (task 48.13): which position is shown after a step back, forward, to the start or
// to the live position. Pure rules, shared by the keyboard (useMoveNavigationKeys) and the buttons under the move list
// in Chessboard.tsx; the caller plays the sound and decides whether a step that changes nothing is skipped.
// The view index: LIVE_VIEW - the live position, START_VIEW - the start of the game before the first move, otherwise the
// index of the move after which the position is shown (0 .. history length - 1; the last move is shown as LIVE_VIEW).

/** The live position (the last move made). */
export const LIVE_VIEW = -1;
/** The start position, before the first move. */
export const START_VIEW = -2;

export type ViewStep = 'first' | 'prev' | 'next' | 'last';

/** The view index after one step through a game of `length` moves. */
export function stepView(step: ViewStep, viewIndex: number, length: number): number {
    switch (step) {
        case 'first':
            return START_VIEW;
        case 'last':
            return LIVE_VIEW;
        case 'prev': {
            if (length === 0) return viewIndex;
            const current = viewIndex === LIVE_VIEW ? length - 1 : viewIndex;
            return current <= 0 ? START_VIEW : current - 1;
        }
        case 'next':
            if (viewIndex === START_VIEW) return length > 1 ? 0 : LIVE_VIEW;
            if (viewIndex === LIVE_VIEW) return LIVE_VIEW;
            return viewIndex + 1 >= length - 1 ? LIVE_VIEW : viewIndex + 1;
    }
}
