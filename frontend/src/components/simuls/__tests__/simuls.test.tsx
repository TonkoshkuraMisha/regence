// Simul pages (task 17.2): the list shows the cards and opens a new simul with the chosen boards and colour; the simul
// page lets a player join and the host start, and once started shows every board with whose move it is and a link to
// the player's own board.

import {act, fireEvent, render, screen} from '@testing-library/react';
import {MemoryRouter, Route, Routes} from 'react-router-dom';
import {afterEach, beforeEach, describe, expect, it, vi} from 'vitest';
import {SimulsPage} from '../SimulsPage';
import {SimulPage} from '../SimulPage';
import {setToken} from '../../../services/authToken';
import {setConfirmAsker} from '../../../services/confirm';
import type {SimulView} from '../../../services/simuls';

const OPEN: SimulView = {
    id: 4, host: 'master', host_color: 'white', max_boards: 5, players: 1, status: 'open', is_host: false, joined: false,
    entrants: ['friend'], boards: [], score: 0, finished_boards: 0, my_game_id: null,
};
const RUNNING: SimulView = {
    ...OPEN, status: 'running', players: 2, entrants: [], is_host: true, score: 0.5, finished_boards: 1,
    boards: [
        {game_id: 31, opponent: 'friend', fen: 'rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1', turn: 'white',
            status: 'active', result: null},
        {game_id: 32, opponent: 'me', fen: 'rnbqkbnr/pppppppp/8/8/4P3/8/PPPP1PPP/RNBQKBNR b KQkq - 0 1', turn: 'black',
            status: 'finished', result: '1/2-1/2'},
    ],
};

type Call = { url: string; method: string; body: unknown };

function stub(respond: (url: string, method: string) => unknown) {
    const calls: Call[] = [];
    vi.stubGlobal('fetch', vi.fn(async (input: string | URL | Request, init?: RequestInit) => {
        const url = String(input);
        const method = init?.method ?? 'GET';
        calls.push({url, method, body: init?.body ? JSON.parse(String(init.body)) : null});
        return {ok: true, status: 200, json: async () => respond(url, method)} as Response;
    }));
    return calls;
}

beforeEach(() => setToken('jwt'));
afterEach(() => {
    setConfirmAsker(null);
    vi.unstubAllGlobals();
    localStorage.clear();
});

describe('SimulsPage', () => {
    it('lists simuls and opens a new one with the chosen boards and colour', async () => {
        const calls = stub((_url, method) => (method === 'POST' ? {...OPEN, id: 9, is_host: true}
            : {simuls: [OPEN], min_boards: 2, max_boards: 30}));
        render(
            <MemoryRouter initialEntries={['/simuls']}>
                <Routes>
                    <Route path="/simuls" element={<SimulsPage/>}/>
                    <Route path="/simuls/:id" element={<p data-testid="opened"/>}/>
                </Routes>
            </MemoryRouter>,
        );
        expect(await screen.findByTestId('simul-card-4')).toHaveTextContent('1 of 5 boards taken');
        fireEvent.change(screen.getByTestId('simul-boards'), {target: {value: '12'}});
        fireEvent.change(screen.getByTestId('simul-color'), {target: {value: 'black'}});
        await act(async () => {
            fireEvent.click(screen.getByTestId('simul-create'));
        });
        expect(calls.find((c) => c.method === 'POST')?.body).toEqual({boards: 12, color: 'black'});
        expect(screen.getByTestId('opened')).toBeInTheDocument();
    });
});

function renderSimul() {
    return render(
        <MemoryRouter initialEntries={['/simuls/4']}>
            <Routes><Route path="/simuls/:id" element={<SimulPage/>}/></Routes>
        </MemoryRouter>,
    );
}

describe('SimulPage', () => {
    it('a player joins an open simul', async () => {
        const calls = stub((_url, method) => (method === 'POST' ? {...OPEN, joined: true, players: 2} : OPEN));
        renderSimul();
        expect(await screen.findByTestId('simul-entrants')).toHaveTextContent('friend');
        await act(async () => {
            fireEvent.click(screen.getByTestId('simul-join'));
        });
        expect(calls.some((c) => c.method === 'POST' && c.url.endsWith('/simuls/4/join'))).toBe(true);
        expect(screen.getByTestId('simul-leave')).toBeInTheDocument();
    });

    it('a running simul shows every board, whose move and the score', async () => {
        stub(() => ({...RUNNING, my_game_id: 32}));
        renderSimul();
        expect(await screen.findByTestId('simul-board-31')).toHaveTextContent('Host to move');
        expect(screen.getByTestId('simul-board-32')).toHaveTextContent('1/2-1/2');
        expect(screen.getByTestId('simul-board-31')).toHaveAttribute('href', '/correspondence/31');
        expect(screen.getByTestId('simul-status')).toHaveTextContent('score 0.5 after 1 of 2 boards');
        expect(screen.getByTestId('simul-my-board')).toHaveAttribute('href', '/correspondence/32');
    });

    // Owner decision of 13.12.2026 (task 45.17, B-6): a vanished player must not keep the host's simul running.
    it('the host ends a running simul after confirming; the boards still played are drawn by the server', async () => {
        const asked: string[] = [];
        let answer = false;
        setConfirmAsker(async ({message}) => {
            asked.push(message);
            return answer;
        });
        const calls = stub((url, method) => (method === 'POST' && url.endsWith('/finish')
            ? {...RUNNING, status: 'finished', finished_boards: 2, score: 1,
                boards: RUNNING.boards.map((b) => ({...b, status: 'finished', result: '1/2-1/2'}))}
            : RUNNING));
        renderSimul();
        const end = await screen.findByTestId('simul-finish');
        await act(async () => {
            fireEvent.click(end);
        });
        expect(asked).toHaveLength(1);
        expect(calls.some((c) => c.url.endsWith('/finish'))).toBe(false);   // a refused confirmation ends nothing

        answer = true;
        await act(async () => {
            fireEvent.click(screen.getByTestId('simul-finish'));
        });
        expect(calls.some((c) => c.method === 'POST' && c.url.endsWith('/simuls/4/finish'))).toBe(true);
        expect(screen.getByTestId('simul-status')).toHaveTextContent('Finished');
        expect(screen.queryByTestId('simul-finish')).toBeNull();
    });

    it('a broken simul answer is a message on the page, not a crash of the boards (task 48.16)', async () => {
        stub(() => ({...RUNNING, boards: [{...RUNNING.boards[0], fen: null}]}));
        renderSimul();
        expect(await screen.findByText(/The server sent an unexpected answer/)).toBeInTheDocument();
        expect(screen.queryByTestId('simul-board-31')).toBeNull();
    });

    it('only the host of a running simul is offered to end it', async () => {
        stub(() => ({...RUNNING, is_host: false}));
        renderSimul();
        await screen.findByTestId('simul-board-31');
        expect(screen.queryByTestId('simul-finish')).toBeNull();
    });
});
