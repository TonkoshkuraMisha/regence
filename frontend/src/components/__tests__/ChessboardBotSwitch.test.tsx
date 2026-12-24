// --- FILE: frontend/src/components/__tests__/ChessboardBotSwitch.test.tsx ---
// Playing the other side against a bot (task 53.12; mini-spec in pull request #1583). The switch ends the current game
// without a result and starts a new game against the same bot, from the current position, with the other colour. These
// tests come before the code (a risk area: a bot game's save and the player's records). The bot answers with prepared
// moves (the /bots/move stub), time is fake timers, and moves are clicks through test/boardMoves.ts.

import {act, fireEvent, render, screen, waitFor} from '@testing-library/react';
import {MemoryRouter} from 'react-router-dom';
import {afterEach, beforeEach, describe, expect, it, vi} from 'vitest';
import {Chess} from 'chess.js';
import Chessboard from '../Chessboard';
import {mockFetchRouter} from '../../test/mocks';
import {resetBotCatalogCache} from '../../services/botCatalog';
import {setToken} from '../../services/authToken';
import {openBots} from '../../test/newGame';
import {boardCell, playMove} from '../../test/boardMoves';
import {loadBotGameSnapshot, saveBotGameSnapshot} from '../../services/botGameSnapshot';
import {setConfirmAsker} from '../../services/confirm';
import {switchSidesAllowed} from '../chessboard/hooks/useBotGame';

vi.mock('../../services/gameSocket', () => ({
    gameSocket: {connect: vi.fn(), setBoard: vi.fn(), setLiveGame: vi.fn(), disconnect: vi.fn(), send: vi.fn(), on: vi.fn(), off: vi.fn()},
}));

vi.mock('../../services/soundEngine', async (importOriginal) => {
    const actual = await importOriginal<typeof import('../../services/soundEngine')>();
    return {
        ...actual,
        soundEngine: {play: vi.fn(), isMuted: vi.fn(() => false), toggleMute: vi.fn(() => false)},
    };
});

const SWITCH = /Play the other side/;
const pieceAt = (square: string) => boardCell(square).querySelector('img')?.getAttribute('alt') ?? null;
/** The first square in the DOM: a8 while White is at the bottom, h1 once the board shows Black at the bottom. */
const firstSquare = () => document.querySelector('[data-square]')?.getAttribute('data-square');

/** The position after 1.e4 e5, White to move: where every switch below happens. */
const AFTER_E4_E5 = (() => {
    const chess = new Chess();
    chess.move('e4');
    chess.move('e5');
    return chess.fen();
})();

type Reply = {uci: string; san: string; thinkingMs?: number};
type FetchMock = ReturnType<typeof mockFetchRouter>;
type Routes = Parameters<typeof mockFetchRouter>[0];

/** What every board asks the server before a game: the player and nothing else going on. */
const PLAYER_ROUTES: Routes = {
    '/profile/me': () => ({id: 1, username: 'TestPlayer', blitz_rating: 1500}),
    '/profile/matchmaking/queue': () => [],
    '/profile/games/live': () => [],
    '/profile/games/my-active': () => ({active: false}),
};

/** Bot replies in order of requests (after the last one it repeats itself); the player starts with White. `routes` adds
 * or replaces answers of the server (a draw answer the test holds back). */
async function startBotGame(replies: Reply[], routes: Routes = {}): Promise<FetchMock> {
    let call = 0;
    const fetchMock = mockFetchRouter({
        ...routes,
        ...PLAYER_ROUTES,
        '/bots/move': () => {
            const reply = replies[Math.min(call, replies.length - 1)];
            call += 1;
            return {uci: reply.uci, san: reply.san, fen_after: '', source: 'book', comment: '', thinking_time_ms: reply.thinkingMs ?? 10};
        },
        '/bots/save-game': () => ({game_id: 999, status: 'finished', result: '1-0'}),
    });
    vi.stubGlobal('fetch', fetchMock);
    render(
        <MemoryRouter initialEntries={['/']}>
            <Chessboard/>
        </MemoryRouter>,
    );
    await openBots();
    await act(async () => {
        fireEvent.click(await screen.findByRole('button', {name: /White/}));
    });
    return fetchMock;
}

async function botReplies() {
    await act(async () => {
        await vi.advanceTimersByTimeAsync(500);
    });
}

/** The JSON bodies of the requests to one endpoint, in order. */
function bodiesOf(fetchMock: FetchMock, endpoint: string): Array<Record<string, unknown>> {
    return (fetchMock.mock.calls as unknown as Array<[string, RequestInit | undefined]>)
        .filter(([url]) => String(url).includes(endpoint))
        .map(([, init]) => JSON.parse(String(init?.body ?? '{}')) as Record<string, unknown>);
}

async function switchSides(confirmed = true) {
    vi.spyOn(window, 'confirm').mockReturnValue(confirmed);
    await act(async () => {
        fireEvent.click(screen.getByRole('button', {name: SWITCH}));
    });
}

beforeEach(() => {
    resetBotCatalogCache();
    setToken('test-token');
    vi.useFakeTimers({shouldAdvanceTime: true});
});

afterEach(() => {
    setConfirmAsker(null);
    vi.useRealTimers();
    vi.unstubAllGlobals();
    vi.restoreAllMocks();
    localStorage.clear();
});

describe('playing the other side against a bot', () => {
    it('after the confirmation the player has the other side: the board turns and the bot moves for its new side', async () => {
        const fetchMock = await startBotGame([{uci: 'e7e5', san: 'e5'}, {uci: 'g1f3', san: 'Nf3'}, {uci: 'f1b5', san: 'Bb5'}]);
        await playMove('e2', 'e4');
        await botReplies();
        expect(pieceAt('e5')).toBe('black pawn');
        expect(firstSquare()).toBe('a8');

        await switchSides();
        await botReplies();

        // White was to move and was the player's: now it is the bot's side, and the bot moves at once from the position.
        expect(bodiesOf(fetchMock, '/bots/move')[1]?.fen).toBe(AFTER_E4_E5);
        expect(pieceAt('f3')).toBe('white knight');
        expect(firstSquare()).toBe('h1');
        // The status line, a live region, says it for a screen reader as much as for the eye.
        expect(screen.getByTestId('board-status-live')).toHaveTextContent('You now play Black from this position.');
        await playMove('b8', 'c6');
        expect(pieceAt('c6')).toBe('black knight');
    });

    it('a bot reply asked for before the switch is not played after it', async () => {
        // The bot (Black) thinks for three seconds; the player takes Black before its reply lands.
        await startBotGame([{uci: 'e7e5', san: 'e5', thinkingMs: 3000}, {uci: 'g1f3', san: 'Nf3'}]);
        await playMove('e2', 'e4');
        await switchSides();
        await act(async () => {
            await vi.advanceTimersByTimeAsync(4000);
        });

        expect(pieceAt('e5')).toBeNull();
        expect(pieceAt('e7')).toBe('black pawn');
        await playMove('c7', 'c5');
        expect(pieceAt('c5')).toBe('black pawn');
    });

    it('only the new game is saved: from the switch position, with the other colour and the moves after the switch', async () => {
        const fetchMock = await startBotGame([{uci: 'e7e5', san: 'e5'}, {uci: 'g1f3', san: 'Nf3'}, {uci: 'f1b5', san: 'Bb5'}]);
        await playMove('e2', 'e4');
        await botReplies();
        await switchSides();
        await botReplies();
        await playMove('b8', 'c6');
        await botReplies();

        vi.spyOn(window, 'confirm').mockReturnValue(true);
        await act(async () => {
            fireEvent.click(screen.getByRole('button', {name: /Resign/}));
        });

        const saves = bodiesOf(fetchMock, '/bots/save-game');
        expect(saves).toHaveLength(1);
        expect(saves[0]).toMatchObject({player_color: 'black', start_fen: AFTER_E4_E5, moves_uci: ['g1f3', 'b8c6', 'f1b5']});
    });

    it('a cancelled confirmation keeps the game and the side', async () => {
        await startBotGame([{uci: 'e7e5', san: 'e5'}, {uci: 'g1f3', san: 'Nf3'}]);
        await playMove('e2', 'e4');
        await botReplies();

        await switchSides(false);
        await botReplies();

        expect(firstSquare()).toBe('a8');
        expect(pieceAt('f3')).toBeNull();
        await playMove('g1', 'f3');
        expect(pieceAt('f3')).toBe('white knight');
    });

    it('a draw answer the bot gives after the switch does not end the new game (F2)', async () => {
        let answer: (value: unknown) => void = () => undefined;
        const fetchMock = await startBotGame([{uci: 'e7e5', san: 'e5'}, {uci: 'g1f3', san: 'Nf3'}, {uci: 'f1b5', san: 'Bb5'}],
            {'/bots/draw-offer': () => new Promise((resolve) => { answer = resolve; })});
        await playMove('e2', 'e4');
        await botReplies();
        await act(async () => {
            fireEvent.click(screen.getByTestId('bot-offer-draw'));     // the offer goes out; the bot has not answered yet
        });
        expect(screen.getByTestId('board-status-live')).toHaveTextContent(/You offered a draw/);

        await switchSides();
        await botReplies();
        await act(async () => {
            answer({accepted: true, comment: null});
            await vi.advanceTimersByTimeAsync(100);
        });

        // The offer was the old game's: its "yes" neither ends nor saves the new one, which goes on.
        expect(screen.getByTestId('board-status-live')).not.toHaveTextContent(/accepted the draw|offered a draw/);
        expect(bodiesOf(fetchMock, '/bots/save-game')).toHaveLength(0);
        await playMove('b8', 'c6');
        expect(pieceAt('c6')).toBe('black knight');
    });

    it('a premove set before the switch goes with the old game (F3)', async () => {
        await startBotGame([{uci: 'e7e5', san: 'e5', thinkingMs: 3000}, {uci: 'g1f3', san: 'Nf3'}]);
        await playMove('e2', 'e4');
        await playMove('d2', 'd4');                                     // the bot is thinking: the clicks set a premove
        expect(screen.getByText(/Premove: d2 → d4/)).toBeInTheDocument();

        await switchSides();
        await act(async () => {
            await vi.advanceTimersByTimeAsync(4000);
        });

        expect(screen.queryByText(/Premove:/)).toBeNull();
        expect(pieceAt('d2')).toBe('white pawn');
        await playMove('c7', 'c5');
        expect(pieceAt('c5')).toBe('black pawn');
    });

    it('the stored game is the new one at once, so a reload right after the switch resumes it (F4)', async () => {
        await startBotGame([{uci: 'e7e5', san: 'e5'}, {uci: 'g1f3', san: 'Nf3', thinkingMs: 3000}]);
        await playMove('e2', 'e4');
        await botReplies();
        await waitFor(() => expect(loadBotGameSnapshot('TestPlayer')?.pgn).toContain('e5'));

        await switchSides();

        // The bot, now White, is still thinking: the new game has no move yet, and the snapshot already holds it.
        await waitFor(() => expect(loadBotGameSnapshot('TestPlayer')?.color).toBe('black'));
        const stored = new Chess();
        stored.loadPgn(loadBotGameSnapshot('TestPlayer')?.pgn ?? '');
        expect(stored.fen()).toBe(AFTER_E4_E5);
        expect(stored.history()).toEqual([]);
    });

    it('two quick clicks start one new game, not a second one that swaps the sides back (F6)', async () => {
        const fetchMock = await startBotGame([{uci: 'e7e5', san: 'e5'}, {uci: 'g1f3', san: 'Nf3'}, {uci: 'f1b5', san: 'Bb5'}]);
        await playMove('e2', 'e4');
        await botReplies();
        vi.spyOn(window, 'confirm').mockReturnValue(true);
        const button = screen.getByRole('button', {name: SWITCH});
        await act(async () => {
            fireEvent.click(button);
            fireEvent.click(button);
        });
        await botReplies();

        expect(firstSquare()).toBe('h1');
        expect(pieceAt('f3')).toBe('white knight');
        expect(bodiesOf(fetchMock, '/bots/move')).toHaveLength(2);
    });

    it('a game that ends while the question is open stays over: the yes changes nothing (F7)', async () => {
        let reply: (yes: boolean) => void = () => undefined;
        setConfirmAsker(() => new Promise<boolean>((resolve) => { reply = resolve; }));
        const fetchMock = await startBotGame([{uci: 'e7e5', san: 'e5'}, {uci: 'd8h4', san: 'Qh4#', thinkingMs: 3000}]);
        await playMove('f2', 'f3');
        await botReplies();
        await playMove('g2', 'g4');
        await act(async () => {
            fireEvent.click(screen.getByRole('button', {name: SWITCH}));   // the question opens while the bot thinks
        });
        await act(async () => {
            await vi.advanceTimersByTimeAsync(4000);                       // the bot mates meanwhile
        });
        expect(pieceAt('h4')).toBe('black queen');

        await act(async () => {
            reply(true);
        });

        expect(firstSquare()).toBe('a8');
        const saves = bodiesOf(fetchMock, '/bots/save-game');
        expect(saves).toHaveLength(1);
        expect(saves[0]).toMatchObject({result: '0-1', player_color: 'white'});
        expect(bodiesOf(fetchMock, '/bots/move')).toHaveLength(2);
    });

    it('a game resumed after a reload keeps its handicap in the new game: the bot still gives time', async () => {
        // The bot gives time odds (3+2: the giver plays on a minute); the player, White, is to move after 1.e4 e5.
        const fetchMock = mockFetchRouter({...PLAYER_ROUTES, '/bots/move': () => new Promise(() => {})});
        vi.stubGlobal('fetch', fetchMock);
        saveBotGameSnapshot({
            username: 'TestPlayer', botId: 'philidor', custom: null, color: 'white', pgn: '1. e4 e5',
            whiteTimeMs: 175000, blackTimeMs: 58000, baseMinutes: 3, incrementSeconds: 2,
            odds: {kind: 'time', giver: 'opponent'}, ladder: false, tournamentGameId: null, tournamentId: null,
        });
        render(
            <MemoryRouter initialEntries={['/']}>
                <Chessboard/>
            </MemoryRouter>,
        );
        await waitFor(() => expect(pieceAt('e5')).toBe('black pawn'));

        await switchSides();

        // The bot, now White and to move, asks with the giver's clock of the same control, not with plain clocks.
        await waitFor(() => expect(bodiesOf(fetchMock, '/bots/move')).toHaveLength(1));
        expect(bodiesOf(fetchMock, '/bots/move')[0].clock).toMatchObject({base_ms: 60_000, increment_ms: 2_000});
    });

    it('a paused game goes on unpaused after the switch: the bot moves for its new side at once', async () => {
        await startBotGame([{uci: 'e7e5', san: 'e5'}, {uci: 'g1f3', san: 'Nf3'}, {uci: 'f1b5', san: 'Bb5'}]);
        await playMove('e2', 'e4');
        await botReplies();
        await act(async () => {
            fireEvent.click(screen.getByTestId('bot-pause'));
        });
        expect(screen.getByTestId('bot-paused-overlay')).toBeInTheDocument();

        await switchSides();
        await botReplies();

        expect(screen.queryByTestId('bot-paused-overlay')).toBeNull();
        expect(pieceAt('f3')).toBe('white knight');
    });

    it.each([
        ['a casual game offers the switch', null, true],
        ['a tournament game does not: its result counts, and the tournament set the colour', 7, false],
    ] as const)('resumed after a reload, %s', async (_kind, tournamentGameId, offered) => {
        vi.stubGlobal('fetch', mockFetchRouter({...PLAYER_ROUTES, '/bots/move': () => new Promise(() => {})}));
        saveBotGameSnapshot({
            username: 'TestPlayer', botId: 'philidor', custom: null, color: 'white', pgn: '1. e4 e5',
            whiteTimeMs: 300000, blackTimeMs: 300000, baseMinutes: 5, incrementSeconds: 0, odds: null,
            ladder: false, tournamentGameId, tournamentId: tournamentGameId === null ? null : 3,
        });
        render(
            <MemoryRouter initialEntries={['/']}>
                <Chessboard/>
            </MemoryRouter>,
        );
        await waitFor(() => expect(pieceAt('e5')).toBe('black pawn'));

        expect(screen.getByRole('button', {name: /Resign/})).toBeInTheDocument();
        expect(screen.queryByRole('button', {name: SWITCH}) !== null).toBe(offered);
    });

    it('is not offered in a ladder game, whose result counts and whose session keeps the colour', async () => {
        vi.stubGlobal('fetch', mockFetchRouter({
            '/profile/me': () => ({id: 1, username: 'TestPlayer', blitz_rating: 1500}),
            '/profile/matchmaking/queue': () => [],
            '/profile/games/live': () => [],
            '/profile/games/my-active': () => ({active: false}),
            '/bots/catalog': () => ({calibration: null, historical: [], archetypes: []}),
            '/bots/ladder/start': () => ({
                opponent: {key: 'morphy', kind: 'historical', id: 'morphy', rating: 2050, bot_id: 'morphy', config: null},
                color: 'white', step: 0, forfeited: null, session_id: '0123456789abcdef0123456789abcdef',
            }),
            '/bots/ladder': () => ({
                rating: 1000, games: 0, step: 0, total: 1, active_opponent: null,
                rungs: [{key: 'morphy', kind: 'historical', id: 'morphy', rating: 2050, measured: true, status: 'current'}],
            }),
            '/bots/move': () => new Promise(() => {}),
        }));
        render(
            <MemoryRouter initialEntries={['/']}>
                <Chessboard/>
            </MemoryRouter>,
        );
        await openBots();
        fireEvent.click(await screen.findByRole('tab', {name: 'Ladder'}));
        // Found outside act: the button comes with the ladder's answer, which act would hold back until it ends.
        const white = await screen.findByRole('button', {name: /White/});
        await act(async () => {
            fireEvent.click(white);
        });
        await playMove('e2', 'e4');

        // The ladder game is on (the move stands, Resign is offered), and the switch is not.
        expect(pieceAt('e4')).toBe('white pawn');
        expect(screen.getByRole('button', {name: /Resign/})).toBeInTheDocument();
        expect(screen.queryByRole('button', {name: SWITCH})).toBeNull();
    });

    it('is not offered once the game is over', async () => {
        await startBotGame([{uci: 'f7f6', san: 'f6'}, {uci: 'g7g5', san: 'g5'}]);
        await playMove('e2', 'e4');
        await botReplies();
        expect(screen.getByRole('button', {name: SWITCH})).toBeInTheDocument();
        await playMove('d2', 'd4');
        await botReplies();
        await playMove('d1', 'h5');

        expect(screen.queryByRole('button', {name: SWITCH})).toBeNull();
    });
});

describe('switchSidesAllowed: one rule for the button and the hook', () => {
    const casual = {bot: 'philidor', over: false, ladder: false, tournament: false} as const;
    it.each([
        ['a casual game in progress allows it', casual, true],
        ['no bot game does not', {...casual, bot: null}, false],
        ['a finished game does not', {...casual, over: true}, false],
        ['a ladder game does not', {...casual, ladder: true}, false],
        ['a tournament game does not', {...casual, tournament: true}, false],
    ] as const)('%s', (_name, game, allowed) => {
        expect(switchSidesAllowed(game)).toBe(allowed);
    });
});
