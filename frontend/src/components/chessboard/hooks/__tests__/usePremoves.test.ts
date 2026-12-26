// Premove chain (task B.2): the position after the premoves — pieces are rearranged without checking the rules; a
// Fischer castling premove is the king onto its own rook (48.35).

import {Chess} from 'chess.js';
import {describe, expect, it} from 'vitest';
import {applyPremoves} from '../usePremoves';
import {Chess960} from '../../../chess960/chess960Rules';

describe('applyPremoves', () => {
    it('chain: knight f3, then g5 — the piece is taken from the square after the first premove', () => {
        const view = applyPremoves(new Chess(), [{from: 'g1', to: 'f3'}, {from: 'f3', to: 'g5'}]);
        expect(view.get('g5' as never)).toMatchObject({type: 'n', color: 'w'});
        expect(view.get('g1' as never)).toBeFalsy();
        expect(view.get('f3' as never)).toBeFalsy();
    });

    it('castling moves the rook, promotion puts the chosen piece', () => {
        const castle = applyPremoves(new Chess('4k3/8/8/8/8/8/8/R3K2R w KQ - 0 1'), [{from: 'e1', to: 'c1'}]);
        expect(castle.get('d1' as never)).toMatchObject({type: 'r'});
        expect(castle.get('a1' as never)).toBeFalsy();
        const promote = applyPremoves(new Chess('4k3/P7/8/8/8/8/8/4K3 w - - 0 1'), [{from: 'a7', to: 'a8', promotion: 'n'}]);
        expect(promote.get('a8' as never)).toMatchObject({type: 'n', color: 'w'});
    });

    it('a Fischer castling premove (48.35): the king onto its own rook puts the king on g/c and the rook beside it', () => {
        const game = new Chess960('rk5r/pppppppp/8/8/8/8/PPPPPPPP/RK5R b HAha - 0 1');
        const short = applyPremoves(game, [{from: 'b1', to: 'h1'}]);
        expect([short.get('g1' as never), short.get('f1' as never), short.get('b1' as never), short.get('h1' as never)])
            .toEqual([{type: 'k', color: 'w'}, {type: 'r', color: 'w'}, undefined, undefined]);
        const long = applyPremoves(game, [{from: 'b1', to: 'a1'}]);
        expect([long.get('c1' as never), long.get('d1' as never), long.get('a1' as never)])
            .toEqual([{type: 'k', color: 'w'}, {type: 'r', color: 'w'}, undefined]);
    });

    it('a premove from an empty square is skipped, the original game is not changed', () => {
        const game = new Chess();
        const view = applyPremoves(game, [{from: 'e4', to: 'e5'}]);
        expect(view.fen()).toBe(game.fen());
    });
});
