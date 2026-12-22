// The marks of a play-board square (task 48.13, step 43): selection, last-move shading by the setting and giving way to the
// selection and a premove, premove squares, legal targets, the dragged piece and the drop square.

import {describe, expect, it} from 'vitest';
import {squareMarks, type SquareMarkContext} from '../squareMarks';

const none: SquareMarkContext = {
    selected: null, lastMove: null, lastMoveStyle: 'highlight', premoves: [], targets: new Set(), drag: null,
};

describe('squareMarks', () => {
    it('a plain square has no marks', () => {
        expect(squareMarks('e4', none)).toEqual({
            selected: false, lastMoveShade: false, premove: false, target: false, dragged: false, dropTarget: false,
        });
    });

    it('the last move shades both its squares, unless the setting draws only the arrow', () => {
        const c = {...none, lastMove: {from: 'e2', to: 'e4'}};
        expect(squareMarks('e2', c).lastMoveShade).toBe(true);
        expect(squareMarks('e4', c).lastMoveShade).toBe(true);
        expect(squareMarks('e4', {...c, lastMoveStyle: 'both'}).lastMoveShade).toBe(true);
        expect(squareMarks('e4', {...c, lastMoveStyle: 'arrow'}).lastMoveShade).toBe(false);
    });

    it('the shading gives way to the selection and to a premove on the same square', () => {
        const c = {...none, lastMove: {from: 'e2', to: 'e4'}};
        expect(squareMarks('e4', {...c, selected: 'e4'})).toMatchObject({selected: true, lastMoveShade: false});
        expect(squareMarks('e4', {...c, premoves: [{from: 'e4', to: 'e5'}]})).toMatchObject({premove: true, lastMoveShade: false});
    });

    it('premoves mark their from and to squares; targets come from the given set', () => {
        const c = {...none, premoves: [{from: 'g1', to: 'f3'}], targets: new Set(['d4'])};
        expect(squareMarks('g1', c).premove).toBe(true);
        expect(squareMarks('f3', c).premove).toBe(true);
        expect(squareMarks('d4', c).target).toBe(true);
    });

    it('a drag hides the piece on its square and outlines the square under the pointer, not its own', () => {
        const c = {...none, drag: {from: 'e2', over: 'e4'}};
        expect(squareMarks('e2', c)).toMatchObject({dragged: true, dropTarget: false});
        expect(squareMarks('e4', c)).toMatchObject({dragged: false, dropTarget: true});
        expect(squareMarks('e2', {...none, drag: {from: 'e2', over: 'e2'}}).dropTarget).toBe(false);
    });
});
