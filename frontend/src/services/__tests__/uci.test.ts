// A UCI move as the boards and chess.js take it (services/uci.ts): the squares, and the promotion piece - the fifth
// letter, or the given default.

import {describe, expect, it} from 'vitest';
import {Chess} from 'chess.js';
import {moveUci, uciMove, uciSquares} from '../uci';

describe('uci', () => {
    it('reads the squares of a move', () => {
        expect(uciSquares('e2e4')).toEqual({from: 'e2', to: 'e4'});
        expect(uciSquares('e7e8q')).toEqual({from: 'e7', to: 'e8'});
    });

    it('takes the promotion from the fifth letter, else the default or nothing', () => {
        expect(uciMove('e7e8n')).toEqual({from: 'e7', to: 'e8', promotion: 'n'});
        expect(uciMove('e2e4')).toEqual({from: 'e2', to: 'e4', promotion: undefined});
        expect(uciMove('e7e8', 'q')).toEqual({from: 'e7', to: 'e8', promotion: 'q'});
        expect(uciMove('e7e8r', 'q').promotion).toBe('r');
    });

    it("is a move chess.js plays, and a default promotion does not disturb an ordinary move", () => {
        const game = new Chess();
        expect(game.move(uciMove('e2e4', 'q')).san).toBe('e4');
        expect(new Chess('8/4P3/8/8/8/8/k7/7K w - - 0 1').move(uciMove('e7e8', 'q')).san).toBe('e8=Q');
    });

    it('writes a chess.js move back as UCI, with the promotion only when there is one (step 70)', () => {
        const game = new Chess();
        expect(moveUci(game.move('e4'))).toBe('e2e4');
        const promoted = new Chess('8/4P3/8/8/8/8/k7/7K w - - 0 1').move({from: 'e7', to: 'e8', promotion: 'n'});
        expect(moveUci(promoted)).toBe('e7e8n');
        expect(uciMove(moveUci(promoted))).toEqual({from: 'e7', to: 'e8', promotion: 'n'});
    });
});
