// --- FILE: frontend/src/components/__tests__/ChessboardCorrespondence.test.tsx ---
// A correspondence game on the main board (task 48.36; formerly the page CorrespondenceGamePage, task 17.2): the board
// shows the server's line with the players' names and no clock, sends a move with the number of moves it shows, keeps a
// sent move while the server answers and takes back a refused one, takes no move on the opponent's turn, sounds the
// opponent's move when a poll brings it, drops a poll answer older than the game on screen, keeps the move the player
// studies across a poll with nothing new, answers a draw offer, asks before resigning, links to the archive at the end,
// and shows "could not load" only until the next answer. Its player gets no engine help (no coach, x-ray or free-board
// tools; a spectator keeps the x-ray, as in a live game), and a live game the socket announces takes the player to the
// main board. The server is a fetch stub.

import {act, fireEvent, render, screen, waitFor, within} from '@testing-library/react';
import {MemoryRouter, Route, Routes} from 'react-router-dom';
import {afterEach, beforeEach, describe, expect, it, vi, type Mock} from 'vitest';
import Chessboard from '../Chessboard';
import {setToken} from '../../services/authToken';
import {soundEngine} from '../../services/soundEngine';
import {gameSocket} from '../../services/gameSocket';
import type {CorrespondenceGame} from '../../services/correspondence';
import {SLOW_FLOW_TIMEOUT_MS} from '../../test/timeouts';

vi.mock('../../services/gameSocket', () => ({
    gameSocket: {connect: vi.fn(), setBoard: vi.fn(), setLiveGame: vi.fn(), disconnect: vi.fn(), send: vi.fn(), on: vi.fn(), off: vi.fn()},
}));

vi.mock('../../services/soundEngine', async (importOriginal) => {
    const actual = await importOriginal<typeof import('../../services/soundEngine')>();
    return {...actual, soundEngine: {play: vi.fn(), isMuted: vi.fn(() => false), toggleMute: vi.fn(() => true)}};
});

const GAME: CorrespondenceGame = {
    id: 5, white: {id: 1, username: 'me'}, black: {id: 2, username: 'rival'}, moves: ['e2e4', 'e7e5'],
    fen: 'rnbqkbnr/pppp1ppp/8/4p3/4P3/8/PPPP1PPP/RNBQKBNR w KQkq - 0 2', turn: 'white', my_color: 'white', my_turn: true,
    days_per_move: 3, status: 'active', turn_deadline: '2026-12-01T10:00:00+00:00', draw_offer: null, result: null,
    termination: null, game_id: null,
};
const WAITING: CorrespondenceGame = {...GAME, my_turn: false, turn: 'black', moves: ['e2e4'],
    fen: 'rnbqkbnr/pppppppp/8/8/4P3/8/PPPP1PPP/RNBQKBNR b KQkq - 0 1'};

type Call = {url: string; method: string; body: unknown};

/** The server: the game's own answers come from `game`, the board's other reads get empty answers. */
function stub(game: (url: string, method: string) => unknown | Promise<unknown>) {
    const calls: Call[] = [];
    vi.stubGlobal('fetch', vi.fn(async (input: string | URL | Request, init?: RequestInit) => {
        const url = String(input);
        const method = init?.method ?? 'GET';
        calls.push({url, method, body: init?.body ? JSON.parse(String(init.body)) : null});
        if (url.includes('/correspondence/games/')) {
            const body = await game(url, method);
            return {ok: true, status: 200, json: async () => body} as Response;
        }
        if (url.includes('/profile/me')) return {ok: true, status: 200, json: async () => ({id: 1, username: 'me'})} as Response;
        if (url.includes('/profile/games/my-active')) return {ok: true, status: 200, json: async () => ({active: false})} as Response;
        return {ok: true, status: 200, json: async () => []} as Response;
    }));
    return calls;
}

const square = (name: string) => document.querySelector(`[data-square="${name}"]`) as HTMLElement;
const renderGame = () => render(<MemoryRouter initialEntries={['/correspondence/5']}><Chessboard correspondenceId={5}/></MemoryRouter>);
/** The game is on the board: its status is shown and its position stands (the white pawn on e4). */
const ready = async (status: string | RegExp) => {
    expect(await screen.findByTestId('corr-status')).toHaveTextContent(status);
    expect(await within(square('e4')).findByAltText('white pawn')).toBeInTheDocument();
};
const play = async (from: string, to: string) => {
    await act(async () => { fireEvent.click(square(from)); });
    await act(async () => { fireEvent.click(square(to)); });
};

beforeEach(() => setToken('jwt'));
afterEach(() => {
    vi.useRealTimers();
    vi.unstubAllGlobals();
    vi.mocked(soundEngine.play).mockClear();
    vi.mocked(gameSocket.on).mockClear();
    localStorage.clear();
});

describe('a correspondence game on the main board', {timeout: SLOW_FLOW_TIMEOUT_MS}, () => {
    it('shows the line with the players and no clock, and sends a move with the number of moves it shows', async () => {
        const after = {...GAME, moves: [...GAME.moves, 'g1f3'], my_turn: false, turn: 'black' as const};
        const calls = stub((_url, method) => (method === 'POST' ? after : GAME));
        renderGame();
        expect(await screen.findByTestId('corr-status')).toHaveTextContent('Your move');
        expect(await within(square('e4')).findByAltText('white pawn')).toBeInTheDocument();
        expect(screen.getAllByText('rival').length).toBeGreaterThan(0);
        expect(screen.queryByTestId('player-clock')).toBeNull();
        expect(screen.queryByTestId('new-game-open')).toBeNull();   // the hall gives way to the game's card
        await play('g1', 'f3');
        const move = calls.find((c) => c.method === 'POST');
        expect(move?.url).toContain('/correspondence/games/5/move');
        expect(move?.body).toEqual({move: 'g1f3', ply: 2});
        expect(screen.getByTestId('corr-status')).toHaveTextContent('Waiting for the opponent');
    });

    it('a sent move stays on the board while the server answers', async () => {
        stub((_url, method) => (method === 'POST' ? new Promise(() => {}) : GAME));
        renderGame();
        await ready('Your move');
        await play('g1', 'f3');
        expect(within(square('f3')).getByAltText('white knight')).toBeInTheDocument();
        expect(within(square('g1')).queryByAltText('white knight')).toBeNull();
    });

    it('on the opponent\'s turn the board takes no move; the move a poll brings sounds and shows', async () => {
        vi.useFakeTimers({shouldAdvanceTime: true});
        let answer: CorrespondenceGame = WAITING;
        const calls = stub(() => answer);
        renderGame();
        await ready('Waiting for the opponent');
        await play('d2', 'd4');
        expect(calls.some((c) => c.method === 'POST')).toBe(false);
        expect(within(square('d2')).getByAltText('white pawn')).toBeInTheDocument();
        answer = GAME;
        await act(async () => { await vi.advanceTimersByTimeAsync(15_000); });
        expect(within(square('e5')).getByAltText('black pawn')).toBeInTheDocument();
        expect(soundEngine.play).toHaveBeenCalled();
        expect(screen.getByTestId('corr-status')).toHaveTextContent('Your move');
    });

    it('a spectator moves nothing, though the side to move is the colour the board is turned to', async () => {
        const calls = stub(() => ({...GAME, my_color: null, my_turn: false}));
        renderGame();
        await ready(/watch/i);
        await play('g1', 'f3');
        expect(calls.some((c) => c.method === 'POST')).toBe(false);
        expect(within(square('g1')).getByAltText('white knight')).toBeInTheDocument();
    });

    it('its player gets no engine help: no coach, no x-ray, no free-board tools; a spectator keeps the x-ray', async () => {
        stub(() => GAME);
        const {unmount} = renderGame();
        expect(await screen.findByTestId('corr-status')).toHaveTextContent('Your move');
        expect(screen.queryByTestId('side-tab-coach')).toBeNull();
        expect(screen.queryByTestId('side-tab-xray')).toBeNull();
        expect(screen.queryByTestId('sandbox-tools')).toBeNull();
        unmount();
        vi.unstubAllGlobals();
        stub(() => ({...GAME, my_color: null, my_turn: false}));
        renderGame();
        expect(await screen.findByTestId('corr-status')).toHaveTextContent(/watch/i);
        expect(screen.getByTestId('side-tab-xray')).toBeInTheDocument();
        expect(screen.queryByTestId('side-tab-coach')).toBeNull();
    });

    it('a poll with nothing new keeps the earlier move the player is studying', async () => {
        vi.useFakeTimers({shouldAdvanceTime: true});
        let polls = 0;
        stub(() => { polls += 1; return WAITING; });
        renderGame();
        expect(await screen.findByTestId('corr-status')).toHaveTextContent('Waiting for the opponent');
        expect(await within(square('e4')).findByAltText('white pawn')).toBeInTheDocument();
        await act(async () => { fireEvent.keyDown(window, {key: 'ArrowLeft'}); });
        expect(within(square('e2')).getByAltText('white pawn')).toBeInTheDocument();
        await act(async () => { await vi.advanceTimersByTimeAsync(15_000); });
        await waitFor(() => expect(polls).toBeGreaterThan(1));
        expect(within(square('e2')).getByAltText('white pawn')).toBeInTheDocument();
        expect(within(square('e4')).queryByAltText('white pawn')).toBeNull();
    });

    it('a refused move is taken back off the board', async () => {
        stub((_url, method) => (method === 'POST' ? Promise.reject(new TypeError('Failed to fetch')) : GAME));
        renderGame();
        await ready('Your move');
        await play('g1', 'f3');
        await waitFor(() => expect(within(square('g1')).getByAltText('white knight')).toBeInTheDocument());
        expect(within(square('f3')).queryByAltText('white knight')).toBeNull();
    });

    it('a live game the socket announces takes the player to the main board, not under the correspondence controls', async () => {
        stub(() => GAME);
        render(
            <MemoryRouter initialEntries={['/correspondence/5']}>
                <Routes>
                    <Route path="/correspondence/:id" element={<Chessboard correspondenceId={5}/>}/>
                    <Route path="/" element={<div data-testid="main-board-route"/>}/>
                </Routes>
            </MemoryRouter>,
        );
        expect(await screen.findByTestId('corr-status')).toHaveTextContent('Your move');
        await act(async () => {
            // The handler of the board on screen: the latest subscription (the mock keeps the earlier tests' ones too).
            const calls = (gameSocket.on as unknown as Mock).mock.calls.filter(([name]) => name === 'match_found');
            calls.at(-1)?.[1]({event: 'match_found', game_id: 41, color: 'black', fen: GAME.fen, pgn: '', white: 'x', black: 'me'});
        });
        expect(await screen.findByTestId('main-board-route')).toBeInTheDocument();
    });

    it('a poll answer older than the game on screen does not take the move back', async () => {
        vi.useFakeTimers({shouldAdvanceTime: true});
        const after = {...GAME, moves: [...GAME.moves, 'g1f3'], my_turn: false, turn: 'black' as const};
        let polls = 0;
        stub((_url, method) => {
            if (method === 'POST') return after;
            polls += 1;
            return GAME;   // every poll answers the position from before the move
        });
        renderGame();
        await ready('Your move');
        await play('g1', 'f3');
        // The move's answer first (the opponent's turn starts the polls), then a poll with the older position.
        await waitFor(() => expect(screen.getByTestId('corr-status')).toHaveTextContent('Waiting for the opponent'));
        await act(async () => { await vi.advanceTimersByTimeAsync(15_000); });
        await waitFor(() => expect(polls).toBeGreaterThan(1));
        expect(within(square('f3')).getByAltText('white knight')).toBeInTheDocument();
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

    it('a failed first load offers "Try again", which loads the game (task 39.71)', async () => {
        let up = false;
        stub(() => (up ? GAME : Promise.reject(new TypeError('Failed to fetch'))));
        renderGame();
        expect(await screen.findByTestId('corr-load-failed')).toBeInTheDocument();
        up = true;
        await act(async () => {
            fireEvent.click(screen.getAllByTestId('corr-load-failed-retry')[0]);
        });
        expect(await screen.findByTestId('corr-status')).toHaveTextContent('Your move');
        expect(screen.queryByTestId('corr-load-failed')).not.toBeInTheDocument();
    });
});

describe('a simul board on the main board', {timeout: SLOW_FLOW_TIMEOUT_MS}, () => {
    const SIMUL_GAME: CorrespondenceGame = {...GAME, days_per_move: null, turn_deadline: null, simul_id: 3};
    const simulView = (fenOfFive: string) => ({
        id: 3, host: 'me', host_color: 'white', max_boards: 3, players: 3, status: 'running', is_host: true, joined: false,
        entrants: [], score: 0, finished_boards: 0, my_game_id: null,
        boards: [
            {game_id: 5, opponent: 'rival', fen: fenOfFive, turn: 'white', status: 'active', result: null},
            {game_id: 6, opponent: 'second', fen: GAME.fen, turn: 'black', status: 'active', result: null},
            {game_id: 7, opponent: 'third', fen: GAME.fen, turn: 'white', status: 'active', result: null},
        ],
    });

    it('shows every board of the simul beside ours, leads the host to the next board to move, and reads ours at once when the list has it newer', async () => {
        vi.useFakeTimers({shouldAdvanceTime: true});
        let listFen = GAME.fen;
        let gameAnswer: CorrespondenceGame = SIMUL_GAME;
        const calls = stub(() => gameAnswer);
        const base = vi.mocked(fetch).getMockImplementation()!;
        vi.mocked(fetch).mockImplementation(async (input, init) => (String(input).includes('/simuls/3')
            ? {ok: true, status: 200, json: async () => simulView(listFen)} as Response
            : base(input, init)));
        renderGame();
        expect(await screen.findByTestId('simul-boards')).toBeInTheDocument();
        expect(screen.getByTestId('simul-side-board-5')).toHaveAttribute('aria-current', 'true');
        expect(screen.getByTestId('simul-side-board-6')).toHaveAttribute('href', '/correspondence/6');
        expect(screen.getByTestId('simul-next-board')).toBeEnabled();
        const reads = () => calls.filter((c) => c.url.endsWith('/correspondence/games/5')).length;
        const before = reads();
        // The opponent on board 5 moved: the simul's list shows it first, the board reads its game at once.
        listFen = 'rnbqkbnr/pppp1ppp/8/4p3/4P3/5N2/PPPP1PPP/RNBQKB1R b KQkq - 1 2';
        gameAnswer = {...SIMUL_GAME, moves: [...GAME.moves, 'g1f3'], fen: listFen, turn: 'black', my_turn: false};
        await act(async () => { await vi.advanceTimersByTimeAsync(3_000); });
        await waitFor(() => expect(reads()).toBeGreaterThan(before));
        expect(await within(square('f3')).findByAltText('white knight')).toBeInTheDocument();
    });
});
