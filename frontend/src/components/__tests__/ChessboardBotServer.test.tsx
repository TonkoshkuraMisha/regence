// --- FILE: frontend/src/components/__tests__/ChessboardBotServer.test.tsx ---
// Server answers in a game with a bot (useBotGame.ts through Chessboard.tsx): a game result that the server judged differently,
// a refusal and a failure to save the game, a refusal and a failure of a draw offer; the pure functions ladderOutcomeMessage and
// botCommentMessage (a ladder result message by code, a bot remark by catalogue key). The server is a fetch stub
// with response codes, the bot answers with prepared moves, time is fake timers. A resignation confirmed after the game
// already ended changes nothing (task 39.68), and so does a draw the bot accepts after it (task 39.74). The bot's move
// request carries its clock, and a thinking time past that clock loses the game on time (task 39.134).

import {act, fireEvent, render, screen, waitFor} from '@testing-library/react';
import {MemoryRouter} from 'react-router-dom';
import {afterEach, beforeEach, describe, expect, it, vi} from 'vitest';
import Chessboard from '../Chessboard';
import {botCommentMessage, ladderOutcomeMessage} from '../chessboard/hooks/useBotGame';
import {resetBotCatalogCache} from '../../services/botCatalog';
import {setToken} from '../../services/authToken';
import {openBots} from '../../test/newGame';
import {boardCell, playMove} from '../../test/boardMoves';
import {SLOW_FLOW_TIMEOUT_MS} from '../../test/timeouts';
import {fastSaveRetries} from '../../test/fastSaveRetries';
import {setConfirmAsker} from '../../services/confirm';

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

const FOOLS_MATE_REPLIES = [{uci: 'f7f6', san: 'f6'}, {uci: 'g7g5', san: 'g5'}];

interface ServerStub {
    /** The thinking time the server names with each bot move, ms (10 by default). */
    thinkingMs?: number;
    /** Runs while a bot move request is being answered (task 39.148: the wall clock is set back meanwhile). */
    duringMove?: () => void;
    saveGame?: () => Response | Promise<Response>;
    drawOffer?: () => Response | Promise<Response>;
}

const json = (body: unknown, status = 200) =>
    ({ok: status < 400, status, json: async () => body, text: async () => JSON.stringify(body)}) as Response;

/** A game as White against the bot; the answers of /bots/save-game and /bots/draw-offer are set by the test. */
async function startBotGame(replies: Array<{ uci: string; san: string }>, server: ServerStub = {},
                            beforeStart?: () => void) {
    let call = 0;
    vi.stubGlobal('fetch', vi.fn(async (input: string | URL | Request) => {
        const url = String(input);
        if (url.includes('/bots/save-game')) return server.saveGame ? server.saveGame() : json({game_id: 999, status: 'finished'});
        if (url.includes('/bots/draw-offer')) return server.drawOffer ? server.drawOffer() : json({accepted: false, comment: null});
        if (url.includes('/bots/move')) {
            const reply = replies[Math.min(call, replies.length - 1)];
            call += 1;
            server.duringMove?.();
            return json({...reply, fen_after: '', source: 'book', comment: '', thinking_time_ms: server.thinkingMs ?? 10});
        }
        if (url.includes('/profile/me')) return json({id: 1, username: 'TestPlayer', blitz_rating: 1500});
        if (url.includes('/profile/matchmaking/queue') || url.includes('/profile/games/live')) return json([]);
        if (url.includes('/profile/games/my-active')) return json({active: false});
        return json({}, 404);
    }));
    render(
        <MemoryRouter initialEntries={['/']}>
            <Chessboard/>
        </MemoryRouter>,
    );
    await openBots();
    if (beforeStart) {
        await screen.findByRole('button', {name: /White/});
        beforeStart();
    }
    await act(async () => {
        fireEvent.click(await screen.findByRole('button', {name: /White/}));
    });
}

async function botReplies() {
    await act(async () => {
        await vi.advanceTimersByTimeAsync(500);
    });
}

async function playFoolsMate() {
    await playMove('e2', 'e4');
    await botReplies();
    await playMove('d2', 'd4');
    await botReplies();
    await playMove('d1', 'h5');
}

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

describe('game result by the server answer', {timeout: SLOW_FLOW_TIMEOUT_MS}, () => {
    it('if the server judged differently, its result stays on the screen', async () => {
        await startBotGame(FOOLS_MATE_REPLIES, {saveGame: () => json({game_id: 999, status: 'finished', result: '1/2-1/2'})});
        await playFoolsMate();
        await waitFor(() => expect(screen.getByText('Result under FIDE rules: 1/2-1/2')).toBeInTheDocument());
    });

    it('a failure to save the game is written to the log, said on the board (41.41) and does not break the board', async () => {
        const errors = vi.spyOn(console, 'error').mockImplementation(() => undefined);
        const restore = fastSaveRetries();
        try {
            await startBotGame(FOOLS_MATE_REPLIES, {saveGame: () => Promise.reject(new Error('offline'))});
            await playFoolsMate();
            await waitFor(() => expect(errors).toHaveBeenCalledWith('Failed to save the bot game:', expect.any(Error)));
            expect(await screen.findByText(/could not be saved yet: no connection to the server/)).toBeInTheDocument();
            expect(document.querySelector('[data-square="e4"]')).not.toBeNull();
        } finally {
            restore();
            localStorage.clear();
        }
    });
});

describe('a resignation confirmed after the game ended (task 39.68)', {timeout: SLOW_FLOW_TIMEOUT_MS}, () => {
    afterEach(() => setConfirmAsker(null));

    it('the bot mates while the question is open: "Yes" changes nothing, the mate stays and is saved once', async () => {
        let answer: (yes: boolean) => void = () => undefined;
        setConfirmAsker(() => new Promise<boolean>((resolve) => { answer = resolve; }));
        await startBotGame([{uci: 'e7e5', san: 'e5'}, {uci: 'd8h4', san: 'Qh4#'}]);
        await playMove('f2', 'f3');
        await botReplies();
        await playMove('g2', 'g4');                           // the bot now thinks about its mate
        await act(async () => {
            fireEvent.click(screen.getByRole('button', {name: 'Resign'}));
        });
        await botReplies();                                    // Qh4# lands while the window is still open
        await act(async () => {
            answer(true);
            await vi.advanceTimersByTimeAsync(100);
        });
        expect(screen.queryByText(/You resigned/)).toBeNull();
        const saves = vi.mocked(fetch).mock.calls.filter(([url]) => String(url).includes('/bots/save-game'));
        expect(saves).toHaveLength(1);
        const body = JSON.parse(String((saves[0][1] as RequestInit).body));
        expect(body).toMatchObject({result: '0-1', termination: null});
        expect(body.moves_uci).toEqual(['f2f3', 'e7e5', 'g2g4', 'd8h4']);
    });

    it('the game still runs when the player answers: the resignation goes through with the position as it is now', async () => {
        let answer: (yes: boolean) => void = () => undefined;
        setConfirmAsker(() => new Promise<boolean>((resolve) => { answer = resolve; }));
        await startBotGame([{uci: 'e7e5', san: 'e5'}, {uci: 'b8c6', san: 'Nc6'}]);
        await playMove('e2', 'e4');
        await botReplies();
        await playMove('g1', 'f3');
        await act(async () => {
            fireEvent.click(screen.getByRole('button', {name: 'Resign'}));
        });
        await botReplies();                                    // the bot's reply lands while the window is open
        await act(async () => {
            answer(true);
            await vi.advanceTimersByTimeAsync(100);
        });
        expect(screen.getByText(/You resigned/)).toBeInTheDocument();
        const saves = vi.mocked(fetch).mock.calls.filter(([url]) => String(url).includes('/bots/save-game'));
        expect(saves).toHaveLength(1);
        const body = JSON.parse(String((saves[0][1] as RequestInit).body));
        expect(body).toMatchObject({result: '0-1', termination: 'resignation'});
        expect(body.moves_uci).toEqual(['e2e4', 'e7e5', 'g1f3', 'b8c6']);
    });
});

describe('a draw the bot accepts after the game ended (task 39.74)', {timeout: SLOW_FLOW_TIMEOUT_MS}, () => {
    it('the bot mates while the offer is on its way: its "yes" changes nothing, the mate is saved once', async () => {
        let answer: (r: Response) => void = () => undefined;
        await startBotGame([{uci: 'e7e5', san: 'e5'}, {uci: 'd8h4', san: 'Qh4#'}],
            {drawOffer: () => new Promise<Response>((resolve) => { answer = resolve; })});
        await playMove('f2', 'f3');
        await botReplies();
        await act(async () => {
            fireEvent.click(screen.getByTestId('bot-offer-draw'));   // the offer goes out; the game goes on meanwhile
        });
        await playMove('g2', 'g4');
        await botReplies();                                    // Qh4# lands while the offer is on its way
        expect(vi.mocked(fetch).mock.calls.some(([url]) => String(url).includes('/bots/draw-offer'))).toBe(true);
        await act(async () => {
            answer(json({accepted: true, comment: null}));
            await vi.advanceTimersByTimeAsync(100);
        });
        expect(screen.queryByText(/accepted the draw/i)).toBeNull();
        const saves = vi.mocked(fetch).mock.calls.filter(([url]) => String(url).includes('/bots/save-game'));
        expect(saves).toHaveLength(1);
        expect(JSON.parse(String((saves[0][1] as RequestInit).body))).toMatchObject({result: '0-1', termination: null});
    });
});

describe('a draw offer to the bot', {timeout: SLOW_FLOW_TIMEOUT_MS}, () => {
    async function offerDraw() {
        await playMove('e2', 'e4');
        await botReplies();
        await playMove('d2', 'd4');
        await botReplies();
        await act(async () => {
            fireEvent.click(screen.getByTestId('bot-offer-draw'));
        });
    }

    it('a server refusal — a message, the game continues', async () => {
        await startBotGame(FOOLS_MATE_REPLIES, {drawOffer: () => json({}, 500)});
        await offerDraw();
        await waitFor(() => expect(screen.getByText(/could not answer the draw offer/)).toBeInTheDocument());
        expect(screen.getByTestId('bot-offer-draw')).toBeInTheDocument();
    });

    it('a network failure — the same message', async () => {
        await startBotGame(FOOLS_MATE_REPLIES, {drawOffer: () => Promise.reject(new Error('offline'))});
        await offerDraw();
        await waitFor(() => expect(screen.getByText(/could not answer the draw offer/)).toBeInTheDocument());
    });
});

describe("the bot's clock (task 39.134)", {timeout: SLOW_FLOW_TIMEOUT_MS}, () => {
    /** The bodies the board sent to one endpoint, parsed. */
    const sentTo = (endpoint: string) => vi.mocked(fetch).mock.calls
        .filter(([url]) => String(url).includes(endpoint))
        .map(([, init]) => JSON.parse(String((init as RequestInit).body)) as Record<string, unknown>);

    it('the move request carries the game control and the time the bot has left', async () => {
        await startBotGame(FOOLS_MATE_REPLIES);
        await playMove('e2', 'e4');
        await botReplies();
        const [first] = sentTo('/bots/move');
        expect(first.clock).toEqual({base_ms: 180_000, increment_ms: 2_000, bot_ms: expect.any(Number)});
        const botMs = (first.clock as {bot_ms: number}).bot_ms;
        expect(botMs).toBeGreaterThan(170_000);
        expect(botMs).toBeLessThanOrEqual(180_000);
    });

    it('a bot that gives a time handicap asks with its own shorter clock as the base', async () => {
        await startBotGame(FOOLS_MATE_REPLIES, {}, () => {
            fireEvent.change(screen.getByTestId('odds-kind'), {target: {value: 'time'}});
            expect(screen.getByTestId('odds-giver')).toHaveValue('opponent');
        });
        await playMove('e2', 'e4');
        await botReplies();
        const [first] = sentTo('/bots/move');
        // 3+2 with the bot giving time: its clock starts at a third of the base (odds.ts, oddsTimes) - 60 s.
        expect(first.clock).toMatchObject({base_ms: 60_000, increment_ms: 2_000});
        expect((first.clock as {bot_ms: number}).bot_ms).toBeLessThanOrEqual(60_000);
        expect((first.clock as {bot_ms: number}).bot_ms).toBeGreaterThan(50_000);
    });

    it('a thinking time past its clock loses the game on time: the player wins, the save says so', async () => {
        await startBotGame(FOOLS_MATE_REPLIES, {thinkingMs: 181_000 + 1_000});
        await playMove('e2', 'e4');
        await act(async () => {
            await vi.advanceTimersByTimeAsync(181_000);
        });
        await waitFor(() => expect(screen.getByText(/Flag fell! The game against .+ ended on time \(1-0\)\./))
            .toBeInTheDocument());
        const [saved] = sentTo('/bots/save-game');
        expect(saved).toMatchObject({termination: 'timeout', result: '1-0'});
        expect(sentTo('/bots/move')).toHaveLength(1);       // the late move never lands
    });
});

describe('ladderOutcomeMessage and botCommentMessage', () => {
    const paramsOf = (m: ReturnType<typeof ladderOutcomeMessage>) => (m as {params?: Record<string, unknown>}).params;
    const base = {counted: true, reason: null, delta: 12, rating: 1512, step: 3, promoted: false, opponent: 'x'};

    it('not counted: the reason is from the catalogue by code, an unknown one as is, an empty one — empty', () => {
        // A known code is not a string but a reference to a catalogue message (the client assembles the text in the player\'s language).
        expect(typeof paramsOf(ladderOutcomeMessage({...base, counted: false, reason: 'takeback'}))?.reason).toBe('object');
        expect(paramsOf(ladderOutcomeMessage({...base, counted: false, reason: 'new_reason'}))).toEqual({reason: 'new_reason'});
        expect(paramsOf(ladderOutcomeMessage({...base, counted: false, reason: null}))).toEqual({reason: ''});
        expect(ladderOutcomeMessage({...base, counted: false, reason: 'takeback'}).key).toBe('ladder.notCounted');
    });

    it('counted: the sign of the change and the promotion', () => {
        expect(ladderOutcomeMessage(base)).toMatchObject({key: 'ladder.result', params: {rating: 1512, delta: '+12'}});
        expect(ladderOutcomeMessage({...base, delta: -8, promoted: true}))
            .toMatchObject({key: 'ladder.resultPromoted', params: {delta: '-8'}});
    });

    it('bot remark: an unknown key and a non-object — no remark', () => {
        expect(botCommentMessage(null)).toBeNull();
        expect(botCommentMessage('text')).toBeNull();
        expect(botCommentMessage({key: 'no_such_key_at_all', params: {}})).toBeNull();
        expect(botCommentMessage({key: 7, params: {}})).toBeNull();
    });
});

describe('the bot\'s "thinking" mark (task 45.19, E-8)', {timeout: SLOW_FLOW_TIMEOUT_MS}, () => {
    it('resigning while the bot thinks clears the mark and frees the buttons', async () => {
        vi.stubGlobal('fetch', vi.fn(async (input: string | URL | Request) => {
            const url = String(input);
            if (url.includes('/bots/move')) return new Promise<Response>(() => undefined);   // the bot never answers
            if (url.includes('/bots/save-game')) return json({game_id: 999, status: 'finished'});
            if (url.includes('/profile/me')) return json({id: 1, username: 'TestPlayer', blitz_rating: 1500});
            if (url.includes('/profile/matchmaking/queue') || url.includes('/profile/games/live')) return json([]);
            if (url.includes('/profile/games/my-active')) return json({active: false});
            return json({}, 404);
        }));
        render(<MemoryRouter initialEntries={['/']}><Chessboard/></MemoryRouter>);
        await openBots();
        await act(async () => {
            fireEvent.click(await screen.findByRole('button', {name: /White/}));
        });
        await playMove('e2', 'e4');
        expect(await screen.findByText('thinking about the move…')).toBeInTheDocument();
        vi.spyOn(window, 'confirm').mockReturnValue(true);
        await act(async () => {
            fireEvent.click(screen.getByRole('button', {name: 'Resign'}));
        });
        await act(async () => {
            await vi.advanceTimersByTimeAsync(100);
        });
        expect(screen.queryByText('thinking about the move…')).toBeNull();
    });
    it('a bot move the board cannot play clears the mark and keeps the position (48.13 step 94)', async () => {
        // A move from the server that is not legal in the shown position used to throw inside the reply timer: the mark
        // stayed on and the buttons stayed disabled for good.
        await startBotGame([{uci: 'e2e4', san: 'e4'}]);
        await playMove('d2', 'd4');
        expect(await screen.findByText('thinking about the move…')).toBeInTheDocument();
        await botReplies();
        expect(screen.queryByText('thinking about the move…')).toBeNull();
        expect(screen.getByRole('button', {name: 'Resign'})).toBeEnabled();
        // The position stays: the player's d4 is on the board, Black's pawns did not move.
        const pieceAt = (square: string) => boardCell(square).querySelector('img')?.getAttribute('alt') ?? null;
        expect(pieceAt('d4')).not.toBeNull();
        expect(pieceAt('d2')).toBeNull();
        expect(pieceAt('e7')).not.toBeNull();
    });
});

describe('the bot\'s pause and the wall clock (task 39.148)', {timeout: SLOW_FLOW_TIMEOUT_MS}, () => {
    it('a system clock set back during the request does not stretch the bot\'s pause', async () => {
        // The pause is the server's thinking time less the request's own time. Measured by the wall clock, a clock set
        // back 20 s during the request made it 21 s instead of 1 s - while the bot's own clock kept running.
        await startBotGame(FOOLS_MATE_REPLIES, {thinkingMs: 1_000, duringMove: () => vi.setSystemTime(Date.now() - 20_000)});
        await playMove('e2', 'e4');
        await act(async () => {
            await vi.advanceTimersByTimeAsync(1_500);
        });
        const pieceAt = (square: string) => boardCell(square).querySelector('img')?.getAttribute('alt') ?? null;
        expect(screen.queryByText('thinking about the move…')).toBeNull();
        expect(pieceAt('f6')).not.toBeNull();
        expect(pieceAt('f7')).toBeNull();
    });
});
