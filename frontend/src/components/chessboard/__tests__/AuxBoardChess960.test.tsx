// --- FILE: frontend/src/components/chessboard/__tests__/AuxBoardChess960.test.tsx ---
// The coach panel's side board in a Chess960 game (task 48.35, review finding): the board hands it a Shredder-FEN, which
// chess.js refuses; the side board takes the Fischer rules (rules.ts) and castles by them - the king onto its own rook.

import {fireEvent, render, screen} from '@testing-library/react';
import {describe, expect, it, vi} from 'vitest';
import {AuxBoard} from '../AuxBoard';

const FISCHER = 'rk5r/pppppppp/8/8/8/8/PPPPPPPP/RK5R w HAha - 0 1';

const cell = (square: string) => document.querySelector(`[data-aux-square="${square}"]`) as HTMLElement;
const pieceOn = (square: string) => cell(square).querySelector('[data-piece]')?.getAttribute('data-piece') ?? null;

describe('the side board in a Chess960 game', () => {
    it('opens on a Shredder-FEN and castles the king onto its rook by the Fischer rules', () => {
        render(<AuxBoard fen={FISCHER} flipped={false} lightColor="#eee" darkColor="#555" onClose={vi.fn()}
                         renderPiece={(piece) => <span data-piece={`${piece.color}${piece.type}`}/>}/>);
        expect(pieceOn('b1')).toBe('wk');
        fireEvent.click(cell('b1'));
        fireEvent.click(cell('h1'));
        expect([pieceOn('g1'), pieceOn('f1'), pieceOn('b1'), pieceOn('h1')]).toEqual(['wk', 'wr', null, null]);
        expect(screen.getByTestId('aux-moves').textContent).toBe('O-O');
    });
});
