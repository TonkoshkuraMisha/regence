// Cancelling a casual game with a bot before the player's first move (owner request 08.12.2026, task 44.7; it reverses the
// 22.11 decision "no cancel in a bot game" for this one case). Until the player has made a move the controls show "Abort
// game" instead of "Resign": the game ends with no result, nothing is saved, the bot stops. After the first move -
// "Resign" as before. A ladder or tournament game has no cancel (fair play: it would let a player dodge a loss).
import {act, fireEvent, render, screen} from '@testing-library/react';
import {MemoryRouter} from 'react-router-dom';
import {afterEach, beforeEach, describe, expect, it, vi} from 'vitest';
import Chessboard from '../Chessboard';
import {mockFetchRouter} from '../../test/mocks';
import {resetBotCatalogCache} from '../../services/botCatalog';
import {setToken} from '../../services/authToken';
import {openBots} from '../../test/newGame';
import {loadBotGameSnapshot} from '../../services/botGameSnapshot';

vi.mock('../../services/gameSocket', () => ({
    gameSocket: {connect: vi.fn(), setBoard: vi.fn(), setLiveGame: vi.fn(), disconnect: vi.fn(), send: vi.fn(), on: vi.fn(), off: vi.fn()},
}));
vi.mock('../../services/soundEngine', async (importOriginal) => {
    const actual = await importOriginal<typeof import('../../services/soundEngine')>();
    return {...actual, soundEngine: {play: vi.fn(), isMuted: vi.fn(() => false), toggleMute: vi.fn(() => true)}};
});

const saved: unknown[] = [];
const stubApi = () => vi.stubGlobal('fetch', mockFetchRouter({
    '/profile/me': () => ({id: 1, username: 'TestPlayer', blitz_rating: 1500}),
    '/profile/matchmaking/queue': () => [],
    '/profile/games/live': () => [],
    '/profile/games/my-active': () => ({active: false}),
    '/bots/move': () => new Promise(() => {}),   // the bot "thinks" forever: its move is not needed here
    '/bots/save-game': () => {
        saved.push(1);
        return {game_id: 1, status: 'finished', result: '1-0'};
    },
}));
const renderBoard = () => render(<MemoryRouter initialEntries={['/']}><Chessboard/></MemoryRouter>);
const square = (id: string) => document.querySelector(`[data-square="${id}"]`) as HTMLElement;

beforeEach(() => {
    saved.length = 0;
    resetBotCatalogCache();
    setToken('test-token');
    vi.useFakeTimers({shouldAdvanceTime: true});
});
afterEach(() => {
    vi.useRealTimers();
    vi.unstubAllGlobals();
    localStorage.clear();
});

describe('aborting a casual bot game before the first move', () => {
    it('before the first move "Abort game" ends it with no result and saves nothing', async () => {
        stubApi();
        renderBoard();
        await openBots();
        await act(async () => fireEvent.click(await screen.findByRole('button', {name: /White/})));
        expect(screen.queryByRole('button', {name: /Resign/})).toBeNull();
        await act(async () => fireEvent.click(screen.getByTestId('bot-abort')));
        expect(await screen.findByText(/cancelled before your first move/)).toBeInTheDocument();
        expect(screen.queryByTestId('bot-abort')).toBeNull();
        expect(saved).toEqual([]);
        expect(loadBotGameSnapshot('TestPlayer')).toBeNull();
    });

    it('after the first move it is "Resign" again', async () => {
        stubApi();
        renderBoard();
        await openBots();
        await act(async () => fireEvent.click(await screen.findByRole('button', {name: /White/})));
        await act(async () => fireEvent.click(square('e2')));
        await act(async () => fireEvent.click(square('e4')));
        expect(screen.queryByTestId('bot-abort')).toBeNull();
        expect(screen.getByRole('button', {name: /Resign/})).toBeInTheDocument();
    });
});

describe('aborting a ladder game before the first move', () => {
    it('cancels it on the server too: the session goes, nothing is saved', async () => {
        const ladderState = {
            rating: 1000, games: 0, step: 0, total: 2, active_opponent: null,
            rungs: [
                {key: 'morphy', kind: 'historical', id: 'morphy', rating: 2050, measured: true, status: 'current'},
                {key: 'paulsen', kind: 'historical', id: 'paulsen', rating: 2100, measured: false, status: 'locked'},
            ],
        };
        const fetchMock = mockFetchRouter({
            '/profile/me': () => ({id: 1, username: 'TestPlayer', blitz_rating: 1500}),
            '/profile/matchmaking/queue': () => [],
            '/profile/games/live': () => [],
            '/profile/games/my-active': () => ({active: false}),
            '/bots/catalog': () => ({calibration: null, historical: [], archetypes: []}),
            '/bots/ladder/abort': () => ({aborted: true}),
            '/bots/ladder/start': () => ({
                opponent: {key: 'morphy', kind: 'historical', id: 'morphy', rating: 2050, bot_id: 'morphy', config: null},
                color: 'white', step: 0, forfeited: null,
            }),
            '/bots/ladder': () => ladderState,
            '/bots/move': () => new Promise(() => {}),
            '/bots/save-game': () => {
                saved.push(1);
                return {game_id: 1, status: 'finished', result: '0-1'};
            },
        });
        vi.stubGlobal('fetch', fetchMock);
        renderBoard();
        await openBots();
        fireEvent.click(await screen.findByRole('tab', {name: 'Ladder'}));
        const white = await screen.findByRole('button', {name: /White/});
        await act(async () => {
            fireEvent.click(white);
        });
        await act(async () => {
            fireEvent.click(screen.getByTestId('bot-abort'));
        });
        expect(await screen.findByText(/cancelled before your first move/)).toBeInTheDocument();
        const urls = (fetchMock.mock.calls as unknown as [string][]).map(([url]) => String(url));
        expect(urls.some((url) => url.includes('/bots/ladder/abort'))).toBe(true);
        expect(saved).toEqual([]);
    });
});

describe('an abort on its way to the server (task 39.59)', () => {
    it('is sent once on a double click, and the board takes no move until the answer', async () => {
        let answer: (value: unknown) => void = () => undefined;
        const fetchMock = mockFetchRouter({
            '/profile/me': () => ({id: 1, username: 'TestPlayer', blitz_rating: 1500}),
            '/profile/matchmaking/queue': () => [],
            '/profile/games/live': () => [],
            '/profile/games/my-active': () => ({active: false}),
            '/bots/catalog': () => ({calibration: null, historical: [], archetypes: []}),
            '/bots/ladder/abort': () => new Promise((resolve) => { answer = resolve; }),
            '/bots/ladder/start': () => ({
                opponent: {key: 'morphy', kind: 'historical', id: 'morphy', rating: 2050, bot_id: 'morphy', config: null},
                color: 'white', step: 0, forfeited: null,
            }),
            '/bots/ladder': () => ({rating: 1000, games: 0, step: 0, total: 1, active_opponent: null, rungs: [
                {key: 'morphy', kind: 'historical', id: 'morphy', rating: 2050, measured: true, status: 'current'}]}),
            '/bots/move': () => new Promise(() => {}),
        });
        vi.stubGlobal('fetch', fetchMock);
        renderBoard();
        await openBots();
        fireEvent.click(await screen.findByRole('tab', {name: 'Ladder'}));
        const white = await screen.findByRole('button', {name: /White/});
        await act(async () => { fireEvent.click(white); });
        const abort = screen.getByTestId('bot-abort');
        await act(async () => { fireEvent.click(abort); fireEvent.click(abort); });
        await act(async () => fireEvent.click(square('e2')));
        await act(async () => fireEvent.click(square('e4')));
        const aborts = () => (fetchMock.mock.calls as unknown as [string][])
            .filter(([url]) => String(url).includes('/bots/ladder/abort')).length;
        expect(aborts()).toBe(1);
        expect(square('e4').querySelector('img')).toBeNull();      // the pawn did not move while the abort was on its way
        await act(async () => answer({aborted: true}));
        expect(await screen.findByText(/cancelled before your first move/)).toBeInTheDocument();
        expect(aborts()).toBe(1);
    });
});

describe('the clock of a bot game starts with the player\'s first move (task 44.7, the owner\'s screenshot of 08.12)', () => {
    const clocks = () => screen.getAllByTestId('player-clock').map((clock) => clock.textContent);

    it('stands still before the first move and runs after it', async () => {
        stubApi();
        renderBoard();
        await openBots();
        await act(async () => fireEvent.click(await screen.findByRole('button', {name: /White/})));
        const atStart = clocks();
        await act(async () => { vi.advanceTimersByTime(5_000); });
        expect(clocks()).toEqual(atStart);           // nobody's time runs while the game may still be aborted
        await act(async () => fireEvent.click(square('e2')));
        await act(async () => fireEvent.click(square('e4')));
        const afterMove = clocks();
        await act(async () => { vi.advanceTimersByTime(5_000); });
        expect(clocks()).not.toEqual(afterMove);     // the bot is to move now: its clock runs
    });
});
