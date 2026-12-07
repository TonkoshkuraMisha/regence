// --- FILE: frontend/src/components/chessboard/__tests__/seenPositions.test.ts ---
// Task 41.45: the positions sent with a bot's move request - from the last pawn move or capture, oldest first, bounded.

import {Chess} from 'chess.js';
import {describe, expect, it} from 'vitest';
import {MAX_SEEN_POSITIONS, positionsSinceIrreversible} from '../seenPositions';

describe('positionsSinceIrreversible', () => {
    it('a fresh game: only the start position', () => {
        const game = new Chess();
        expect(positionsSinceIrreversible(game)).toEqual([game.fen()]);
    });

    it('knights shuffling: every position since the start, the repeated one twice', () => {
        const game = new Chess();
        for (const san of ['Nf3', 'Nf6', 'Ng1', 'Ng8']) game.move(san);
        const positions = positionsSinceIrreversible(game);
        expect(positions).toHaveLength(5);
        expect(positions[0].split(' ').slice(0, 3)).toEqual(positions[4].split(' ').slice(0, 3));
    });

    it('stops at the last pawn move or capture', () => {
        const game = new Chess();
        for (const san of ['e4', 'Nf6', 'Nc3', 'Ng8']) game.move(san);
        const positions = positionsSinceIrreversible(game);
        expect(positions).toHaveLength(4);                       // after e4, Nf6, Nc3 and Ng8 - nothing before e4
        expect(positions[positions.length - 1]).toBe(game.fen());
    });

    it('never more than the server takes', () => {
        const game = new Chess('7k/8/8/8/8/8/8/R5K1 w - - 0 1');
        for (let i = 0; i < 80; i++) game.move(i % 4 < 2 ? (i % 2 ? 'Kg8' : 'Ra2') : (i % 2 ? 'Kh8' : 'Ra1'));
        expect(positionsSinceIrreversible(game).length).toBeLessThanOrEqual(MAX_SEEN_POSITIONS);
    });
});
