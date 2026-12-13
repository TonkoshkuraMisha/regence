// A late answer belongs to its own puzzle (task 45.10, finding E-1 of the second cold pass): the player moves, the
// server is slow, the player presses "Next" - the answer for the first puzzle must not mark the second one solved or
// failed, nor play its replies and solution on the new board.

import {act, fireEvent, render, screen} from '@testing-library/react';
import {MemoryRouter, Route, Routes} from 'react-router-dom';
import {afterEach, beforeEach, describe, expect, it, vi} from 'vitest';
import PuzzlesPage from '../PuzzlesPage';
import {resetThemeRegistryCache} from '../../../services/themes';
import {setToken} from '../../../services/authToken';

const FEN = '4r1k1/5ppp/8/8/8/8/3R1PPP/3R2K1 b - - 0 1';
const FIRST = {id: 7, fen: FEN, first_move: 'e8e2', rating: 1480, themes: [], color: 'white', solution_length: 2};
const SECOND = {...FIRST, id: 8};
const PROFILE = {rating: 1500, games: 3, streak: 1, best: {'3': 4, '5': 0}, history: []};
const RESULT = {solved: true, rating_before: 1500, rating_after: 1512, delta: 12, streak: 2, themes: [], run: null};

beforeEach(() => {
    setToken('jwt');
    vi.useFakeTimers({shouldAdvanceTime: true});
    resetThemeRegistryCache();
});
afterEach(() => {
    vi.useRealTimers();
    vi.unstubAllGlobals();
    localStorage.clear();
});

const square = (name: string) => document.querySelector(`[data-square="${name}"]`) as HTMLElement;

describe('PuzzlesPage: a late answer', () => {
    it('for the previous puzzle changes nothing on the next one', async () => {
        let answerFirstMove: (body: unknown) => void = () => undefined;
        const lateAnswer = new Promise((resolve) => {
            answerFirstMove = resolve;
        });
        let served = 0;
        vi.stubGlobal('fetch', vi.fn(async (input: string | URL | Request) => {
            const url = String(input);
            let body: unknown = PROFILE;
            if (url.includes('/themes')) body = {sections: [], themes: []};
            else if (url.includes('/next')) body = served++ === 0 ? FIRST : SECOND;
            else if (url.includes('/7/move')) body = lateAnswer;
            return {ok: true, status: 200, json: async () => body} as Response;
        }));
        render(<MemoryRouter initialEntries={['/puzzles']}><Routes>
            <Route path="/puzzles" element={<PuzzlesPage/>}/>
        </Routes></MemoryRouter>);
        await act(async () => {
            fireEvent.click(await screen.findByTestId('puzzle-next'));
        });
        await act(async () => {
            await vi.advanceTimersByTimeAsync(600);
        });
        // The player moves on puzzle 7; the server has not answered yet.
        await act(async () => {
            fireEvent.click(square('d2'));
        });
        await act(async () => {
            fireEvent.click(square('d8'));
        });
        // "Next" while the answer is in flight: puzzle 8 is on the board.
        await act(async () => {
            fireEvent.click(screen.getByTestId('puzzle-next'));
        });
        await act(async () => {
            await vi.advanceTimersByTimeAsync(600);
        });
        // Now the answer for puzzle 7 arrives: it must not finish puzzle 8.
        await act(async () => {
            answerFirstMove({correct: true, done: true, reply: null, solution: null, result: RESULT});
            await vi.advanceTimersByTimeAsync(3000);
        });
        expect(screen.queryByTestId('puzzle-outcome')).toBeNull();
        expect(square('d2').querySelector('img')?.getAttribute('alt')).toBe('white rook');
    });
});
