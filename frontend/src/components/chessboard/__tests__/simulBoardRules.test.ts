// --- FILE: frontend/src/components/chessboard/__tests__/simulBoardRules.test.ts ---
// The simul's boards beside the main board (simulBoardRules.ts, task 48.36): the host's next board to move goes round
// from the board on screen and skips finished boards and boards where the player moves; the list's newer position of
// the board on screen is seen by its pieces alone.

import {describe, expect, it} from 'vitest';
import {currentBoardMoved, nextHostBoard} from '../simulBoardRules';
import type {SimulBoard} from '../../../services/simuls';

const START = 'rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1';
const board = (game_id: number, turn: 'white' | 'black', status: 'active' | 'finished' = 'active'): SimulBoard =>
    ({game_id, opponent: `p${game_id}`, fen: START, turn, status, result: status === 'finished' ? '1-0' : null});

describe('nextHostBoard', () => {
    const boards = [board(1, 'white'), board(2, 'black'), board(3, 'white', 'finished'), board(4, 'white')];

    it('goes to the next board where the host moves, round from the board on screen', () => {
        expect(nextHostBoard(boards, 1, 'white')).toBe(4);
        expect(nextHostBoard(boards, 4, 'white')).toBe(1);
        expect(nextHostBoard(boards, 2, 'white')).toBe(4);
    });

    it('no other board waiting for the host: none', () => {
        expect(nextHostBoard([board(1, 'white'), board(2, 'black')], 1, 'white')).toBeNull();
        expect(nextHostBoard([], 1, 'white')).toBeNull();
    });
});

describe('currentBoardMoved', () => {
    it('the list shows other pieces on the board on screen: moved; the same pieces with other counters: not', () => {
        const after = {...board(1, 'black'), fen: 'rnbqkbnr/pppppppp/8/8/4P3/8/PPPP1PPP/RNBQKBNR b KQkq - 0 1'};
        expect(currentBoardMoved([after], 1, START)).toBe(true);
        expect(currentBoardMoved([board(1, 'white')], 1, START.replace(' 0 1', ' 3 7'))).toBe(false);
        expect(currentBoardMoved([after], 2, START)).toBe(false);
        expect(currentBoardMoved([after], 1, null)).toBe(false);
    });
});
