// --- FILE: frontend/src/components/chessboard/__tests__/viewNavigation.test.ts ---
// Paging through a game (task 48.13): the view index after a step, for the keyboard and the buttons alike. The cases are
// the ones the two inline copies in Chessboard.tsx handled before they were joined.

import {describe, expect, it} from 'vitest';
import {boardStep, LIVE_VIEW, pickedMove, START_VIEW, stepView} from '../viewNavigation';

describe('stepView', () => {
    it('first and last jump to the start and the live position', () => {
        expect(stepView('first', 3, 10)).toBe(START_VIEW);
        expect(stepView('last', 3, 10)).toBe(LIVE_VIEW);
    });

    it('back from the live position shows the position before the last move, then steps to the start', () => {
        expect(stepView('prev', LIVE_VIEW, 10)).toBe(8);
        expect(stepView('prev', 4, 10)).toBe(3);
        expect(stepView('prev', 0, 10)).toBe(START_VIEW);
        expect(stepView('prev', START_VIEW, 10)).toBe(START_VIEW);
        expect(stepView('prev', LIVE_VIEW, 1)).toBe(START_VIEW);
    });

    it('back in a game with no moves stays where it is', () => {
        expect(stepView('prev', LIVE_VIEW, 0)).toBe(LIVE_VIEW);
    });

    it('forward reaches the live position at the last move and stays there', () => {
        expect(stepView('next', START_VIEW, 10)).toBe(0);
        expect(stepView('next', START_VIEW, 1)).toBe(LIVE_VIEW);
        expect(stepView('next', START_VIEW, 0)).toBe(LIVE_VIEW);
        expect(stepView('next', 3, 10)).toBe(4);
        expect(stepView('next', 7, 10)).toBe(8);
        expect(stepView('next', 8, 10)).toBe(LIVE_VIEW);   // the next one is the last move, shown as live
        expect(stepView('next', LIVE_VIEW, 10)).toBe(LIVE_VIEW);
    });
});

describe('boardStep and pickedMove (step 14: the play board keys and buttons)', () => {
    const sans = ['e4', 'e5', 'Nf3', 'Nc6'];

    it('a step lands on a move and names it; the start names none', () => {
        expect(boardStep('prev', LIVE_VIEW, sans)).toEqual({index: 2, san: 'Nf3'});
        expect(boardStep('next', 1, sans)).toEqual({index: 2, san: 'Nf3'});
        expect(boardStep('next', 2, sans)).toEqual({index: LIVE_VIEW, san: 'Nc6'});
        expect(boardStep('last', START_VIEW, sans)).toEqual({index: LIVE_VIEW, san: 'Nc6'});
        expect(boardStep('first', 2, sans)).toEqual({index: START_VIEW, san: null});
    });

    it('a step that changes nothing is null: no moves, or already at that end', () => {
        expect(boardStep('prev', LIVE_VIEW, [])).toBeNull();
        expect(boardStep('first', START_VIEW, sans)).toBeNull();
        expect(boardStep('prev', START_VIEW, sans)).toBeNull();
        expect(boardStep('next', LIVE_VIEW, sans)).toBeNull();
        expect(boardStep('last', LIVE_VIEW, sans)).toBeNull();
    });

    it('a move picked in the list: the last one is the live position, the one shown already is null', () => {
        expect(pickedMove(1, LIVE_VIEW, sans)).toEqual({index: 1, san: 'e5'});
        expect(pickedMove(3, 1, sans)).toEqual({index: LIVE_VIEW, san: 'Nc6'});
        expect(pickedMove(3, LIVE_VIEW, sans)).toBeNull();
        expect(pickedMove(1, 1, sans)).toBeNull();
    });
});
