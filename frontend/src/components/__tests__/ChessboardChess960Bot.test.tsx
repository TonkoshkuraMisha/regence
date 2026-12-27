// --- FILE: frontend/src/components/__tests__/ChessboardChess960Bot.test.tsx ---
// Chess960 against a bot on the main board (task 48.35): the variant is chosen in the bot panel (odds and a custom start
// hide), the setup comes from GET /chess960/new, the board keeps it in Shredder-FEN and asks /bots/move with it like any
// bot game; the bot's castling reply (king takes rook) and the player's own castling by a click on the rook are played
// by the Fischer rules; /play/960 opens the New game window at that choice. The server is a fetch stub, time is fake.

import {act, fireEvent, render, screen} from '@testing-library/react';
import {MemoryRouter, Navigate, Route, Routes} from 'react-router-dom';
import {afterEach, beforeEach, describe, expect, it, vi} from 'vitest';
import Chessboard from '../Chessboard';
import {resetBotCatalogCache} from '../../services/botCatalog';
import {setToken} from '../../services/authToken';
import {openBots} from '../../test/newGame';
import {boardCell} from '../../test/boardMoves';
import {SLOW_FLOW_TIMEOUT_MS} from '../../test/timeouts';

vi.mock('../../services/gameSocket', () => ({
    gameSocket: {connect: vi.fn(), setBoard: vi.fn(), setLiveGame: vi.fn(), disconnect: vi.fn(), send: vi.fn(), on: vi.fn(), off: vi.fn()},
}));

// The server's setup in X-FEN (python-chess board.fen() of a 960 board): KQkq name the outermost rooks.
const SETUP_XFEN = 'rk5r/pppppppp/8/8/8/8/PPPPPPPP/RK5R w KQkq - 0 1';

const json = (body: unknown, status = 200) =>
    ({ok: status < 400, status, json: async () => body, text: async () => JSON.stringify(body)}) as Response;

/** The fetch stub: the setup, the bot's replies in turn, and the bodies of the bot move requests. */
function stubServer(replies: Array<{uci: string; san: string}>) {
    const botBodies: Array<{fen: string}> = [];
    let call = 0;
    vi.stubGlobal('fetch', vi.fn(async (input: string | URL | Request, init?: RequestInit) => {
        const url = String(input);
        if (url.includes('/chess960/new')) return json({number: 0, fen: SETUP_XFEN, moves: [], sans: [], result: null,
            termination: null, bot_move: null, check: false});
        if (url.includes('/bots/move')) {
            botBodies.push(JSON.parse(String(init?.body)));
            const reply = replies[Math.min(call, replies.length - 1)];
            call += 1;
            return json({...reply, fen_after: '', source: 'engine', comment: '', thinking_time_ms: 10});
        }
        if (url.includes('/profile/me')) return json({id: 1, username: 'TestPlayer', blitz_rating: 1500});
        if (url.includes('/profile/matchmaking/queue') || url.includes('/profile/games/live')) return json([]);
        if (url.includes('/profile/games/my-active')) return json({active: false});
        return json({}, 404);
    }));
    return botBodies;
}

const pieceOn = (square: string) => boardCell(square).querySelector('img')?.getAttribute('alt') ?? null;

beforeEach(() => {
    resetBotCatalogCache();
    setToken('test-token');
    vi.useFakeTimers({shouldAdvanceTime: true});
});

afterEach(() => {
    vi.useRealTimers();
    vi.unstubAllGlobals();
    vi.restoreAllMocks();
    localStorage.clear();
});

describe('Chess960 against a bot on the main board', {timeout: SLOW_FLOW_TIMEOUT_MS}, () => {
    it('the variant hides odds, the game starts from the server setup, both sides castle by the Fischer rules', async () => {
        const botBodies = stubServer([{uci: 'b8h8', san: 'O-O'}]);
        render(<MemoryRouter initialEntries={['/']}><Chessboard/></MemoryRouter>);
        await openBots();
        expect(await screen.findByTestId('odds-picker')).toBeInTheDocument();
        fireEvent.change(screen.getByTestId('bot-variant-select'), {target: {value: 'chess960'}});
        expect(screen.queryByTestId('odds-picker')).toBeNull();
        await act(async () => {
            fireEvent.click(await screen.findByRole('button', {name: /White/}));
        });
        expect(pieceOn('b1')).toBe('white king');

        // The player castles by the king onto its own rook; the bot is asked with the position in Shredder-FEN.
        await act(async () => { fireEvent.click(boardCell('b1')); });
        await act(async () => { fireEvent.click(boardCell('h1')); });
        await act(async () => { await vi.advanceTimersByTimeAsync(500); });
        expect(botBodies[0].fen).toBe('rk5r/pppppppp/8/8/8/8/PPPPPPPP/R4RK1 b ha - 1 1');
        // The bot's castling reply (king takes rook) is played by the Fischer rules: king g8, rook f8.
        expect([pieceOn('g1'), pieceOn('f1'), pieceOn('g8'), pieceOn('f8'), pieceOn('h8')])
            .toEqual(['white king', 'white rook', 'black king', 'black rook', null]);
        expect(screen.getAllByText('O-O').length).toBe(2);
    });

    it('a typed setup number asks the server for that setup', async () => {
        stubServer([{uci: 'a7a6', san: 'a6'}]);
        render(<MemoryRouter initialEntries={['/']}><Chessboard/></MemoryRouter>);
        await openBots();
        fireEvent.change(await screen.findByTestId('bot-variant-select'), {target: {value: 'chess960'}});
        fireEvent.change(screen.getByTestId('bot-960-number'), {target: {value: '518'}});
        await act(async () => {
            fireEvent.click(screen.getByTestId('bot-start-white'));
        });
        const asked = vi.mocked(fetch).mock.calls.map(([input]) => String(input)).filter((url) => url.includes('/chess960/new'));
        expect(asked).toHaveLength(1);
        expect(asked[0]).toContain('/chess960/new?number=518');
    });

    it('a second click while the setup is on its way starts no second game', async () => {
        stubServer([{uci: 'a7a6', san: 'a6'}]);
        render(<MemoryRouter initialEntries={['/']}><Chessboard/></MemoryRouter>);
        await openBots();
        fireEvent.change(await screen.findByTestId('bot-variant-select'), {target: {value: 'chess960'}});
        await act(async () => {
            fireEvent.click(screen.getByTestId('bot-start-white'));
            fireEvent.click(screen.getByTestId('bot-start-white'));
        });
        const asked = vi.mocked(fetch).mock.calls.filter(([input]) => String(input).includes('/chess960/new'));
        expect(asked).toHaveLength(1);
    });

    it('/play/960 opens the New game window at a bot game with Chess960 chosen', async () => {
        stubServer([]);
        render(
            <MemoryRouter initialEntries={['/play/960']}>
                <Routes>
                    <Route path="/" element={<Chessboard/>}/>
                    <Route path="/play/960" element={<Navigate to="/" replace state={{chess960: true}}/>}/>
                </Routes>
            </MemoryRouter>,
        );
        const select = await screen.findByTestId('bot-variant-select');
        expect((select as HTMLSelectElement).value).toBe('chess960');
    });
});
