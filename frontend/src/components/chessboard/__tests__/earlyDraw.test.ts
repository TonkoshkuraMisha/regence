// The arena's early-draw rule as the client applies it (task 46.6): the server's threshold, nothing of its own.
import {describe, expect, it} from 'vitest';
import {drawWouldScoreNothing, earlyDrawMoves} from '../earlyDraw';

describe('earlyDraw', () => {
    it('a draw scores nothing below the threshold, and from it on counts', () => {
        expect(drawWouldScoreNothing(19, 20)).toBe(true);
        expect(drawWouldScoreNothing(20, 20)).toBe(false);
    });

    it('no threshold - no warning', () => {
        expect(drawWouldScoreNothing(2, 0)).toBe(false);
    });

    it('names the move: 20 half-moves are move 10', () => {
        expect(earlyDrawMoves(20)).toBe(10);
        expect(earlyDrawMoves(9)).toBe(5);
    });
});
