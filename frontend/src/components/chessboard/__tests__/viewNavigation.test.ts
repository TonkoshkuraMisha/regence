// --- FILE: frontend/src/components/chessboard/__tests__/viewNavigation.test.ts ---
// Paging through a game (task 48.13): the view index after a step, for the keyboard and the buttons alike. The cases are
// the ones the two inline copies in Chessboard.tsx handled before they were joined.

import {describe, expect, it} from 'vitest';
import {LIVE_VIEW, START_VIEW, stepView} from '../viewNavigation';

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
