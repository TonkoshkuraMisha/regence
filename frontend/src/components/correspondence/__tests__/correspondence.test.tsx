// Correspondence pages (task 17.2): the overview lists games (own move marked) and challenges and sends a new challenge
// (a name or open, days, colour); the game page sends a move with the number of moves it shows, answers a draw offer,
// keeps a sent move on the board while the server answers, and at the end links to the archive.

import {act, fireEvent, render, screen, within} from '@testing-library/react';
import {MemoryRouter, Route, Routes} from 'react-router-dom';
import {afterEach, beforeEach, describe, expect, it, vi} from 'vitest';
import {CorrespondencePage} from '../CorrespondencePage';
import {CorrespondenceGamePage} from '../CorrespondenceGamePage';
import {setToken} from '../../../services/authToken';
import type {CorrespondenceGame, CorrespondenceOverview} from '../../../services/correspondence';

const GAME: CorrespondenceGame = {
    id: 5, white: {id: 1, username: 'me'}, black: {id: 2, username: 'rival'}, moves: ['e2e4', 'e7e5'],
    fen: 'rnbqkbnr/pppp1ppp/8/4p3/4P3/8/PPPP1PPP/RNBQKBNR w KQkq - 0 2', turn: 'white', my_color: 'white', my_turn: true,
    days_per_move: 3, status: 'active', turn_deadline: '2026-12-01T10:00:00+00:00', draw_offer: null, result: null,
    termination: null, game_id: null,
};
const OVERVIEW: CorrespondenceOverview = {
    active: [GAME], finished: [], outgoing: [],
    incoming: [{id: 9, from: 'friend', to: 'me', days: 5, color: 'random', created_at: null}],
    open: [{id: 11, from: 'stranger', to: null, days: 1, color: 'white', created_at: null}],
    days_options: [1, 2, 3, 5, 7, 14],
    vacation: {days_per_year: 14, days_left: 14, until: null},
};

type Call = { url: string; method: string; body: unknown };

function stub(responses: (url: string, method: string) => unknown) {
    const calls: Call[] = [];
    vi.stubGlobal('fetch', vi.fn(async (input: string | URL | Request, init?: RequestInit) => {
        const url = String(input);
        const method = init?.method ?? 'GET';
        calls.push({url, method, body: init?.body ? JSON.parse(String(init.body)) : null});
        const body = responses(url, method);
        return {ok: true, status: body === undefined ? 204 : 200, json: async () => body} as Response;
    }));
    return calls;
}

const square = (name: string) => document.querySelector(`[data-square="${name}"]`) as HTMLElement;

beforeEach(() => setToken('jwt'));
afterEach(() => {
    vi.unstubAllGlobals();
    localStorage.clear();
});

describe('CorrespondencePage', () => {
    it('lists games and challenges and sends a challenge with the chosen days and colour', async () => {
        const calls = stub((_url, method) => (method === 'POST' ? {id: 20, from: 'me', to: 'rival', days: 7, color: 'black',
            created_at: null} : OVERVIEW));
        render(<MemoryRouter><CorrespondencePage/></MemoryRouter>);
        const row = await screen.findByTestId('corr-game-5');
        expect(row).toHaveTextContent('vs rival');
        expect(row).toHaveTextContent('Your move');
        expect(screen.getByTestId('corr-challenge-9')).toHaveTextContent('From friend');
        expect(within(screen.getByTestId('corr-challenge-11')).getByRole('button', {name: 'Accept'})).toBeInTheDocument();

        fireEvent.change(screen.getByTestId('corr-opponent'), {target: {value: ' rival '}});
        fireEvent.change(screen.getByTestId('corr-days'), {target: {value: '7'}});
        fireEvent.change(screen.getByTestId('corr-color'), {target: {value: 'black'}});
        await act(async () => {
            fireEvent.click(screen.getByTestId('corr-send'));
        });
        const sent = calls.find((c) => c.method === 'POST');
        expect(sent?.url).toContain('/correspondence/challenges');
        expect(sent?.body).toEqual({opponent: 'rival', days: 7, color: 'black'});
    });

    it('books a vacation of the chosen days, then shows until when the deadlines are paused (task 35.19)', async () => {
        let booked = false;
        const calls = stub((url, method) => {
            if (method === 'POST' && url.endsWith('/correspondence/vacation')) {
                booked = true;
                return {days_per_year: 14, days_left: 9, until: '2026-12-08T10:00:00+00:00'};
            }
            return booked ? {...OVERVIEW, vacation: {days_per_year: 14, days_left: 9, until: '2026-12-08T10:00:00+00:00'}} : OVERVIEW;
        });
        render(<MemoryRouter><CorrespondencePage/></MemoryRouter>);
        expect(await screen.findByTestId('corr-vacation-left')).toHaveTextContent('14 of 14 vacation days left this year');
        fireEvent.change(screen.getByTestId('corr-vacation-days'), {target: {value: '5'}});
        await act(async () => fireEvent.click(screen.getByTestId('corr-vacation-book')));
        expect(calls.find((c) => c.method === 'POST')?.body).toEqual({days: 5});
        expect(await screen.findByTestId('corr-vacation-until')).toHaveTextContent('You are on vacation until');
        expect(screen.queryByTestId('corr-vacation-book')).toBeNull();
    });

    it('accepting an open challenge posts to it', async () => {
        const calls = stub((_url, method) => (method === 'POST' ? GAME : OVERVIEW));
        render(<MemoryRouter><CorrespondencePage/></MemoryRouter>);
        const open = await screen.findByTestId('corr-challenge-11');
        await act(async () => {
            fireEvent.click(within(open).getByRole('button', {name: 'Accept'}));
        });
        expect(calls.some((c) => c.method === 'POST' && c.url.endsWith('/correspondence/challenges/11/accept'))).toBe(true);
    });
});

function renderGame() {
    return render(
        <MemoryRouter initialEntries={['/correspondence/5']}>
            <Routes><Route path="/correspondence/:id" element={<CorrespondenceGamePage/>}/></Routes>
        </MemoryRouter>,
    );
}

describe('CorrespondenceGamePage', () => {
    it('resigning asks first: "no" keeps the game, "yes" resigns it (task 46.4)', async () => {
        const calls = stub((_url, method) => (method === 'POST' ? {...GAME, status: 'finished', result: '0-1'} : GAME));
        const ask = vi.spyOn(window, 'confirm').mockReturnValueOnce(false).mockReturnValueOnce(true);
        renderGame();
        const resign = await screen.findByTestId('corr-resign');
        await act(async () => fireEvent.click(resign));
        expect(calls.some((c) => c.url.endsWith('/resign'))).toBe(false);
        await act(async () => fireEvent.click(resign));
        expect(ask).toHaveBeenCalledTimes(2);
        expect(calls.some((c) => c.method === 'POST' && c.url.endsWith('/correspondence/games/5/resign'))).toBe(true);
        ask.mockRestore();
    });

    it('sends a move with the number of moves the page shows', async () => {
        const after = {...GAME, moves: [...GAME.moves, 'g1f3'], my_turn: false, turn: 'black' as const};
        const calls = stub((_url, method) => (method === 'POST' ? after : GAME));
        renderGame();
        expect(await screen.findByTestId('corr-status')).toHaveTextContent('Your move');
        expect(screen.getByTestId('corr-moves')).toHaveTextContent('e4');
        await act(async () => {
            fireEvent.click(square('g1'));
        });
        await act(async () => {
            fireEvent.click(square('f3'));
        });
        const move = calls.find((c) => c.method === 'POST');
        expect(move?.url).toContain('/correspondence/games/5/move');
        expect(move?.body).toEqual({move: 'g1f3', ply: 2});
        expect(screen.getByTestId('corr-status')).toHaveTextContent('Waiting for the opponent');
    });

    it('a sent move stays on the board while the server answers', async () => {
        stub(() => GAME);
        renderGame();
        expect(await screen.findByTestId('corr-status')).toHaveTextContent('Your move');
        // The move request never answers: the board must already show the knight on f3.
        vi.stubGlobal('fetch', vi.fn(async (_input: string | URL | Request, init?: RequestInit) => (init?.method === 'POST'
            ? new Promise<Response>(() => {})
            : {ok: true, status: 200, json: async () => GAME} as Response)));
        await act(async () => {
            fireEvent.click(square('g1'));
        });
        await act(async () => {
            fireEvent.click(square('f3'));
        });
        expect(within(square('f3')).getByAltText('white knight')).toBeInTheDocument();
        expect(within(square('g1')).queryByAltText('white knight')).toBeNull();
    });

    it('answers the opponent\'s draw offer and links to the archive at the end', async () => {
        const offered = {...GAME, draw_offer: 'black' as const};
        const drawn = {...GAME, status: 'finished' as const, result: '1/2-1/2' as const, termination: 'draw_agreement',
            turn_deadline: null, draw_offer: null, my_turn: false, game_id: 77};
        const calls = stub((_url, method) => (method === 'POST' ? drawn : offered));
        renderGame();
        const offer = await screen.findByTestId('corr-draw-offer');
        await act(async () => {
            fireEvent.click(within(offer).getByRole('button', {name: 'Accept the draw'}));
        });
        expect(calls.some((c) => c.method === 'POST' && c.url.endsWith('/correspondence/games/5/draw'))).toBe(true);
        expect(screen.getByTestId('corr-status')).toHaveTextContent('Game over: 1/2-1/2 by agreement');
        expect(screen.getByTestId('corr-archive')).toHaveAttribute('href', '/game/77');
        expect(screen.queryByTestId('corr-resign')).not.toBeInTheDocument();
    });

    it('a failed first load offers "Try again", which loads the game (task 39.71)', async () => {
        let up = false;
        vi.stubGlobal('fetch', vi.fn(async () => (up
            ? {ok: true, status: 200, json: async () => GAME}
            : Promise.reject(new TypeError('Failed to fetch'))) as Response));
        renderGame();
        expect(await screen.findByTestId('corr-load-failed')).toBeInTheDocument();
        up = true;
        await act(async () => {
            fireEvent.click(screen.getByTestId('corr-load-failed-retry'));
        });
        expect(await screen.findByTestId('corr-status')).toHaveTextContent('Your move');
        expect(screen.queryByTestId('corr-load-failed')).not.toBeInTheDocument();
    });

    it('a failed poll is shown only until the next answer arrives (task 39.71)', async () => {
        vi.useFakeTimers();
        try {
            let up = true;
            const waiting = {...GAME, my_turn: false, turn: 'black' as const};
            vi.stubGlobal('fetch', vi.fn(async () => (up
                ? {ok: true, status: 200, json: async () => waiting}
                : Promise.reject(new TypeError('Failed to fetch'))) as Response));
            renderGame();
            await act(async () => {
                await vi.advanceTimersByTimeAsync(0);
            });
            expect(screen.getByTestId('corr-status')).toHaveTextContent('Waiting for the opponent');
            up = false;
            await act(async () => {
                await vi.advanceTimersByTimeAsync(15_000);
            });
            expect(screen.getByTestId('corr-load-failed')).toBeInTheDocument();
            up = true;
            await act(async () => {
                await vi.advanceTimersByTimeAsync(15_000);
            });
            expect(screen.queryByTestId('corr-load-failed')).not.toBeInTheDocument();
        } finally {
            vi.useRealTimers();
        }
    });
});
