// The correspondence page (task 17.2): the overview lists games (own move marked) and challenges and sends a new challenge
// (a name or open, days, colour). A game itself is played on the main board: ChessboardCorrespondence.test.tsx (48.36).

import {act, fireEvent, render, screen, within} from '@testing-library/react';
import {MemoryRouter} from 'react-router-dom';
import {afterEach, beforeEach, describe, expect, it, vi} from 'vitest';
import {CorrespondencePage} from '../CorrespondencePage';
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
