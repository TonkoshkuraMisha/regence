// The result panel's "Club coach" cards are a chunk of their own (task 48.10): the board fetches it as soon as the
// player's game starts - a bot game or a game against a human - so the cards are there when the game ends even if a
// release replaces the files meanwhile. Nothing is fetched before a game, nor for a spectator, who gets no result panel.
import {act, fireEvent, render, screen} from '@testing-library/react';
import {MemoryRouter} from 'react-router-dom';
import {afterEach, beforeEach, describe, expect, it, vi, type Mock} from 'vitest';
import Chessboard from '../Chessboard';
import {gameSocket} from '../../services/gameSocket';
import {emitSocketEvent, mockFetchRouter} from '../../test/mocks';
import {resetBotCatalogCache} from '../../services/botCatalog';
import {setToken} from '../../services/authToken';
import {openBots, openHuman} from '../../test/newGame';

const preloadCoachCards = vi.fn();
vi.mock('../chessboard/GameSummaryPanel', async (importOriginal) => {
    const actual = await importOriginal<typeof import('../chessboard/GameSummaryPanel')>();
    return {...actual, preloadCoachCards: () => preloadCoachCards()};
});
vi.mock('../../services/gameSocket', () => ({
    gameSocket: {
        connect: vi.fn(), setBoard: vi.fn(), setLiveGame: vi.fn(), disconnect: vi.fn(), isOnline: vi.fn(() => true),
        send: vi.fn(), on: vi.fn(), off: vi.fn(),
    },
}));
vi.mock('../../services/soundEngine', async (importOriginal) => {
    const actual = await importOriginal<typeof import('../../services/soundEngine')>();
    return {...actual, soundEngine: {play: vi.fn(), isMuted: vi.fn(() => false), toggleMute: vi.fn(() => true)}};
});

const onMock = gameSocket.on as unknown as Mock;

const GAME = {
    game_id: 5, white_username: 'TestPlayer', white_rating: 1500, black_username: 'Rival', black_rating: 1510,
    base_time_ms: 180000, increment_ms: 0, white_time_ms: 180000, black_time_ms: 180000,
    fen: 'rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1', pgn: '', state_version: 0,
};

/** Delivers a socket event to the board's latest handler of it. */
async function emit(event: string, data: object) {
    await act(async () => {
        const calls = onMock.mock.calls.filter(([name]: [string]) => name === event);
        if (calls.length === 0) emitSocketEvent(onMock, event, data);
        else calls[calls.length - 1][1](data);
    });
}

function renderBoard(routeState: unknown = null) {
    vi.stubGlobal('fetch', mockFetchRouter({
        '/profile/me': () => ({id: 1, username: 'TestPlayer', blitz_rating: 1500}),
        '/profile/matchmaking/queue': () => [],
        '/profile/games/live': () => [],
        '/profile/games/my-active': () => ({active: false}),
        '/bots/move': () => new Promise(() => {}),   // the bot "thinks" forever: its move is not needed here
    }));
    return render(<MemoryRouter initialEntries={[{pathname: '/', state: routeState}]}><Chessboard/></MemoryRouter>);
}

beforeEach(() => {
    preloadCoachCards.mockClear();
    onMock.mockClear();
    resetBotCatalogCache();
    setToken('test-token');
});
afterEach(() => {
    vi.unstubAllGlobals();
    localStorage.clear();
});

describe('the "Club coach" chunk is fetched as the player\'s game starts (task 48.10)', () => {
    it('a bot game: not before the game, once when it starts', async () => {
        renderBoard();
        await openBots();
        expect(preloadCoachCards).not.toHaveBeenCalled();
        await act(async () => fireEvent.click(await screen.findByRole('button', {name: /White/})));
        expect(preloadCoachCards).toHaveBeenCalledTimes(1);
    });

    it('a game against a human: when the match is found', async () => {
        renderBoard();
        await openHuman();
        expect(preloadCoachCards).not.toHaveBeenCalled();
        await emit('match_found', {...GAME, event: 'match_found', color: 'white', opponent_id: 2});
        expect(preloadCoachCards).toHaveBeenCalledTimes(1);
    });

    it('a spectator gets no result panel, so nothing is fetched', async () => {
        renderBoard({spectate: 9});
        await emit('spectate_started', {
            ...GAME, event: 'spectate_started', game_id: 9, white_username: 'Alpha', black_username: 'Beta', pgn: '1. e4 e5',
            state_version: 2,
        });
        expect(screen.getByText('Spectators can only read the chat.')).toBeInTheDocument();
        expect(preloadCoachCards).not.toHaveBeenCalled();
    });
});
