// --- FILE: frontend/src/components/chessboard/hooks/__tests__/useShownMoveInList.test.ts ---
// The move list follows the shown move (task 48.13, step 12): the active move to the middle of the list, and with none
// shown the list goes to its end on the live board and to its top in the game viewer.

import {renderHook} from '@testing-library/react';
import {describe, expect, it} from 'vitest';
import {useShownMoveInList} from '../useShownMoveInList';
import type {NoShownMove} from '../useShownMoveInList';

/** A list 100 px high with 1 000 px of moves; the move at `at` px from its top is active when given. */
function list(activeAt: number | null): HTMLDivElement {
    const box = document.createElement('div');
    Object.defineProperty(box, 'clientHeight', {value: 100});
    Object.defineProperty(box, 'scrollHeight', {value: 1000});
    box.getBoundingClientRect = () => ({top: 0, height: 100} as DOMRect);
    if (activeAt !== null) {
        const move = document.createElement('button');
        move.className = 'active-move';
        move.getBoundingClientRect = () => ({top: activeAt - box.scrollTop, height: 20} as DOMRect);
        box.appendChild(move);
    }
    box.scrollTop = 500;
    return box;
}

type Props = { viewIndex: number; moves: number; none: NoShownMove };

function follow(box: HTMLDivElement, initialProps: Props) {
    return renderHook(({viewIndex, moves, none}: Props) =>
        useShownMoveInList({current: box}, '.active-move', viewIndex, moves, none), {initialProps});
}

describe('useShownMoveInList', () => {
    it('the active move goes to the middle of the list', () => {
        const box = list(700);
        follow(box, {viewIndex: 30, moves: 60, none: 'end'});
        expect(box.scrollTop).toBe(660);   // 700 - (100 - 20) / 2
    });

    it('with no move shown the live board goes to the end, the viewer to the top', () => {
        const live = list(null);
        follow(live, {viewIndex: -1, moves: 60, none: 'end'});
        expect(live.scrollTop).toBe(1000);
        const viewer = list(null);
        follow(viewer, {viewIndex: -1, moves: 60, none: 'top'});
        expect(viewer.scrollTop).toBe(0);
    });

    it('a new move on the live board follows it; a move shown but not drawn leaves the list alone', () => {
        const box = list(null);
        const hook = follow(box, {viewIndex: -1, moves: 60, none: 'end'});
        box.scrollTop = 0;
        hook.rerender({viewIndex: -1, moves: 61, none: 'end'});
        expect(box.scrollTop).toBe(1000);
        box.scrollTop = 300;
        hook.rerender({viewIndex: 12, moves: 61, none: 'end'});
        expect(box.scrollTop).toBe(300);
    });
});
