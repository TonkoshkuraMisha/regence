// The puzzle books (task 48.45): the list of books with progress, a book opened at its first unsolved puzzle, a solved
// puzzle counted once, the step forward, the task line by goal and colour, and a guest's sign-in notice.

import {act, fireEvent, render, screen, waitFor} from '@testing-library/react';
import {MemoryRouter, Route, Routes} from 'react-router-dom';
import {afterEach, beforeEach, describe, expect, it, vi} from 'vitest';
import {setToken} from '../../../services/authToken';
import {bookTaskKey, PuzzleBookPage, PuzzleBooksPage} from '../PuzzleBooks';

const BOOKS = {
    books: [
        {code: 'mate_in_1', total: 3, solved: 1, next: 1},
        {code: 'endgame', total: 0, solved: 0, next: null},
        {code: 'mate_in_2', total: 2, solved: 2, next: null},
    ],
};
// Black's king steps aside, White mates on the back rank with Rd1-d8.
const task = (index: number, solvedBefore = false) => ({
    id: 20 + index, fen: '6k1/5ppp/8/8/8/8/5PPP/3R2K1 b - - 0 1', first_move: 'g8f8', rating: 800,
    themes: ['mate_in_1'], goal: 'mate', color: 'white', solution_length: 1,
    book: 'mate_in_1', index, total: 3, solved_before: solvedBefore,
});

const cell = (name: string) => document.querySelector(`[data-square="${name}"]`) as HTMLElement;

async function play(from: string, to: string) {
    await act(async () => {
        fireEvent.click(cell(from));
    });
    await act(async () => {
        fireEvent.click(cell(to));
    });
}

function stub(routes: [RegExp, (url: string) => unknown][]) {
    const fetchMock = vi.fn(async (url: string) => {
        const route = routes.find(([pattern]) => pattern.test(String(url)));
        return {ok: true, status: 200, json: async () => (route ? route[1](String(url)) : [])} as Response;
    });
    vi.stubGlobal('fetch', fetchMock);
    return fetchMock;
}

function renderAt(path: string) {
    return render(
        <MemoryRouter initialEntries={[path]}>
            <Routes>
                <Route path="/puzzles/books" element={<PuzzleBooksPage/>}/>
                <Route path="/puzzles/books/:code" element={<PuzzleBookPage/>}/>
            </Routes>
        </MemoryRouter>,
    );
}

beforeEach(() => setToken('jwt'));
afterEach(() => {
    vi.restoreAllMocks();
    setToken(null);
    vi.unstubAllGlobals();
});

describe('puzzle books', () => {
    it('lists the books with progress; an empty book is muted and a finished one is marked', async () => {
        stub([[/\/puzzles\/books$/, () => BOOKS]]);
        renderAt('/puzzles/books');
        const first = await screen.findByTestId('book-mate_in_1');
        expect(first.getAttribute('href')).toBe('/puzzles/books/mate_in_1');
        expect(first.textContent).toContain('Continue');
        expect(screen.getByTestId('book-endgame').tagName).not.toBe('A');
        expect(screen.getByTestId('book-mate_in_2').textContent).toContain('Go through again');
    });

    it('opens the first unsolved puzzle, counts a solve once and steps forward', async () => {
        const fetchMock = stub([
            [/\/puzzles\/books$/, () => BOOKS],
            [/\/puzzles\/books\/mate_in_1\/(\d+)$/, (url) => task(Number(url.split('/').pop()))],
            [/\/puzzles\/21\/move$/, () => ({correct: true, done: true, reply: null, result: {solved: true}})],
        ]);
        renderAt('/puzzles/books/mate_in_1');
        expect((await screen.findByTestId('book-task-of')).textContent).toBe('Puzzle 2 of 3 · 1 of 3 solved');
        expect(screen.getByTestId('course-task').textContent).toBe('White to play and mate.');
        await play('d1', 'd8');
        await waitFor(() => expect(screen.getByTestId('course-solved').textContent).toContain('Puzzle solved.'));
        expect(screen.getByTestId('book-task-of').textContent).toBe('Puzzle 2 of 3 · 2 of 3 solved');
        fireEvent.click(screen.getByTestId('book-next'));
        await waitFor(() => expect(screen.getByTestId('book-task-of').textContent).toContain('Puzzle 3 of 3'));
        expect(fetchMock.mock.calls.map(([url]) => String(url)).filter((url) => /books\/mate_in_1\/\d/.test(url)))
            .toEqual([expect.stringMatching(/\/1$/), expect.stringMatching(/\/2$/)]);
    });

    it('asks a guest to sign in and calls nothing', () => {
        setToken(null);
        const fetchMock = stub([]);
        renderAt('/puzzles/books');
        expect(screen.getByTestId('books-login')).toBeTruthy();
        expect(fetchMock).not.toHaveBeenCalled();
    });

    it('words the task by goal and colour, an unknown goal as the best move', () => {
        expect(bookTaskKey('draw', 'black')).toBe('puzzleBooks.task.draw.black');
        expect(bookTaskKey(null, 'white')).toBe('puzzleBooks.task.material.white');
        expect(bookTaskKey('material', 'white')).toBe('puzzleBooks.task.material.white');
    });
});
