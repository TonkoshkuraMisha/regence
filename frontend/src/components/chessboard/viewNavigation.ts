// --- FILE: frontend/src/components/chessboard/viewNavigation.ts ---
// Paging through a game on the board (task 48.13): which position is shown after a step back, forward, to the start or
// to the live position, which move a step lands on (its sound), and the position a view index shows (shownPosition).
// Pure rules; the play board's keys and buttons go through hooks/useBoardMoveNavigation.ts, so both behave alike.
// The view index: LIVE_VIEW - the live position, START_VIEW - the start of the game before the first move, otherwise the
// index of the move after which the position is shown (0 .. history length - 1; the last move is shown as LIVE_VIEW).

import {rulesLike} from './rules';
import type {BoardRules, RulesMove} from './rules';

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

/** Where a step of the play board lands: the view index and the move shown there (null - the start, no move). */
export interface BoardStep {
    index: number;
    san: string | null;
}

/** The move whose position the view index shows (null for the start or an empty game). */
function shownMove(index: number, sans: readonly string[]): string | null {
    if (index === START_VIEW || sans.length === 0) return null;
    return sans[index === LIVE_VIEW ? sans.length - 1 : index] ?? null;
}

/**
 * One step through a game of these moves (SAN, in order) from the shown view index: where it lands and the move shown
 * there, or null when the step changes nothing - an empty game, or already at that end (such a step stays silent).
 */
export function boardStep(step: ViewStep, viewIndex: number, sans: readonly string[]): BoardStep | null {
    if (sans.length === 0) return null;
    const index = stepView(step, viewIndex, sans.length);
    if (index === viewIndex) return null;
    return {index, san: shownMove(index, sans)};
}

/**
 * A move picked in the move list: the view index that shows it (the last move is the live position), or null when it
 * is shown already.
 */
export function pickedMove(moveIndex: number, viewIndex: number, sans: readonly string[]): BoardStep | null {
    const index = moveIndex >= sans.length - 1 ? LIVE_VIEW : moveIndex;
    if (index === viewIndex) return null;
    return {index, san: shownMove(index, sans)};
}

/**
 * The position a view index shows: the live game itself, or the game replayed from its start (startFen, or the
 * variant's own start) up to and including the move at the index - none at START_VIEW. A fresh game, so the live one is never touched.
 */
export function shownPosition(live: BoardRules, history: readonly RulesMove[], viewIndex: number, startFen: string | null): BoardRules {
    if (viewIndex === LIVE_VIEW) return live;
    const shown = rulesLike(live, startFen ?? undefined);
    const last = viewIndex === START_VIEW ? -1 : viewIndex;
    for (let i = 0; i <= last; i++) {
        if (history[i]) shown.move(history[i]);
    }
    return shown;
}
