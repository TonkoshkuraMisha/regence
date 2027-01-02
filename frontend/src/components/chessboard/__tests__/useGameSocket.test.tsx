// The useGameSocket hook (a game with a person over WebSocket, the lobby, spectating, chat) on a replaced gameSocket and a fetch stub:
// server events (match_found, move_made, game_over, berserk, draw, rematch, invitation, spectating, chat, errors), polling
// of my-active and the lobby lists, catching up the result of a missed game, searching for an opponent and accepting a challenge (WebSocket + HTTP),
// player actions (draw, rematch, chat, berserk, an invitation link) and an invitation by the address /challenge/{code}.

import {act, renderHook} from '@testing-library/react';
import {afterEach, beforeEach, describe, expect, it, vi} from 'vitest';
import {
    CLOCK_RECONCILE_MS, DRAIN_PATIENCE, DRAIN_REJOIN_MS, IDLE_POLL_EVERY_MS, opponentGoneOnDrop, POLL_TIMEOUT_MS,
    reconciledClock, useGameSocket,
} from '../hooks/useGameSocket';
import type {UseGameSocketOptions} from '../hooks/useGameSocket';
import {setToken} from '../../../services/authToken';
import {status} from '../status';

const socket = vi.hoisted(() => {
    // Every subscriber of an event, like the real socket: two hooks mounted at once are two tabs of one player (51.3).
    const handlers = new Map<string, Set<(data: any) => void>>();
    return {
        handlers,
        on: vi.fn((event: string, cb: (data: any) => void) => {
            if (!handlers.has(event)) handlers.set(event, new Set());
            handlers.get(event)!.add(cb);
        }),
        off: vi.fn((event: string, cb: (data: any) => void) => {
            const listeners = handlers.get(event);
            listeners?.delete(cb);
            if (listeners && listeners.size === 0) handlers.delete(event);
        }),
        send: vi.fn(),
        connect: vi.fn(),
        setBoard: vi.fn(),
        setLiveGame: vi.fn(),
        isOnline: vi.fn(() => true),
        hasUnansweredMove: vi.fn((_gameId: number) => false),
        hasKeptAction: vi.fn((_gameId: number, _action: string) => false),
        wasResentDrawOffer: vi.fn((_gameId: number) => false),
        wasRefused: vi.fn((_commandId: unknown) => false),
    };
});

vi.mock('../../../services/gameSocket', () => ({gameSocket: socket}));

const START_FEN = 'rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1';
const AFTER_E4 = 'rnbqkbnr/pppppppp/8/8/4P3/8/PPPP1PPP/RNBQKBNR b KQkq e3 0 1';

function makeOptions(over: Partial<UseGameSocketOptions> = {}) {
    const fn = () => vi.fn();
    const opts = {
        gameId: null, gameIdRef: {current: null}, myColorRef: {current: 'white'}, spectatingGameId: null,
        stateVersionRef: {current: 0}, gameOverResult: null, gameOverResultRef: {current: null}, activeBot: null,
        currentUsernameRef: {current: 'me'}, inviteCode: undefined, navigate: fn(), effectiveWhiteBaseMinutes: 3,
        effectiveIncSeconds: 2, inviteColorPref: 'random', ratedChoice: true, setIsRatedGame: fn(), setHourglass: fn(),
        setGame: fn(), setHistory: fn(), setViewIndex: fn(), setGameId: fn(), setMyColor: fn(), setSpectatingGameId: fn(),
        setActiveBot: fn(), setWhitePlayer: fn(), setBlackPlayer: fn(), setRatingInfo: fn(),
        setGameOverResult: fn(), setDrawOfferStatus: fn(), setRematchStatus: fn(), isSearching: false,
        setIsSearching: fn(), setIsManualFlip: fn(), setSelectedSquare: fn(), setPendingPromotion: fn(), clearPremove: fn(),
        setWhiteTimeMs: fn(), setBlackTimeMs: fn(), setLobbyTab: fn(), setShowInvitePanel: fn(),
        moveStartTime: {current: 0}, resetLowTimeWarning: fn(), exitBotGame: fn(), playAudio: fn(), playOutcomeSound: fn(),
        updateSessionStats: fn(), ...over,
    };
    return opts as unknown as Record<string, any>;
}

type Route = (url: string, init?: RequestInit) => unknown;

function stubFetch(route: Route = () => undefined) {
    const fetchMock = vi.fn(async (url: string, init?: RequestInit) => {
        const body = route(String(url), init);
        if (body === 'fail') return {ok: false, status: 500, json: async () => ({})} as Response;
        const fallback = String(url).includes('/my-active') ? {active: false}
            : String(url).includes('matchmaking/queue') || String(url).endsWith('/live') ? [] : {};
        return {ok: true, status: 200, json: async () => (body !== undefined ? body : fallback)} as Response;
    });
    vi.stubGlobal('fetch', fetchMock);
    return fetchMock;
}

const emit = (event: string, data: any = {}) => act(() => {
    for (const cb of [...(socket.handlers.get(event) ?? [])]) cb(data);
});
const flush = () => act(async () => {
    await Promise.resolve();
    await Promise.resolve();
});

function mount(over: Partial<UseGameSocketOptions> = {}) {
    const opts = makeOptions(over);
    const view = renderHook(() => useGameSocket(opts as unknown as UseGameSocketOptions));
    return {opts, ...view};
}

const MATCH = {game_id: 5, color: 'black', state_version: 2, white_username: 'A', white_rating: 1500, black_username: 'B',
    black_rating: 1400, white_time_ms: 100000, black_time_ms: 90000, fen: AFTER_E4, is_rated: false, berserk_allowed: true,
    hourglass: true, opponent_id: 9, draw_offer_from: 9};

// The refusal of spectate_game exactly as the server sends it (websockets._spectate_game, task 51.3: it names the game).
const SPECTATE_REFUSED = (gameId: number) => ({event: 'error', code: 'spectate_unavailable', params: {},
    message: 'The game is already over or was not found', game_id: gameId});

beforeEach(() => {
    socket.handlers.clear();
    socket.on.mockClear();
    socket.send.mockClear();
    socket.connect.mockClear();
    // A test that took the socket offline and failed before putting it back must not leave the next ones offline
    // (restoreAllMocks does not reset a vi.fn's return value; review of 39.123).
    socket.isOnline.mockReturnValue(true);
    socket.wasRefused.mockImplementation(() => false);
    setToken('jwt');
    stubFetch();
    vi.spyOn(console, 'warn').mockImplementation(() => undefined);
    vi.spyOn(console, 'error').mockImplementation(() => undefined);
});
afterEach(() => {
    setToken(null);
    vi.unstubAllGlobals();
    vi.restoreAllMocks();
    vi.useRealTimers();
});


/** A lobby challenge and a game in progress as the server builds them (src/api/profile.py). */
const QUEUE_ROW = {user_id: 1, ticket: 't1', username: 'X', rating: 1, base_time_ms: 1, increment_ms: 0};
const LIVE_ROW = {game_id: 3, white_username: 'A', white_rating: 1500, black_username: 'B', black_rating: 1490,
    base_time_ms: 180000, increment_ms: 2000, spectators_count: 0};
describe('opponentGoneOnDrop (48.13 step 65)', () => {
    it("starts the waiting now, with the server's waits (0 when absent)", () => {
        expect(opponentGoneOnDrop({game_id: '7', claim_after_ms: 30000, max_wait_ms: 120000}, 5000))
            .toEqual({gameId: 7, since: 5000, claimAfterMs: 30000, maxWaitMs: 120000});
        expect(opponentGoneOnDrop({game_id: 7}, 10)).toEqual({gameId: 7, since: 10, claimAfterMs: 0, maxWaitMs: 0});
        expect(opponentGoneOnDrop({game_id: 7, claim_after_ms: null, max_wait_ms: null}, 10).claimAfterMs).toBe(0);
    });

    it('keeps Number() on the game id as the handler did: null is 0, absent is NaN', () => {
        expect(opponentGoneOnDrop({game_id: null}, 0).gameId).toBe(0);
        expect(Number.isNaN(opponentGoneOnDrop({}, 0).gameId)).toBe(true);
    });
});

describe('useGameSocket: connection', () => {
    it('with a token it connects and subscribes, without a token — no', async () => {
        const {unmount} = mount();
        await flush();
        expect(socket.connect).toHaveBeenCalledWith('jwt');
        // chat_history joined in task 44.8, move_ack in task 51.3, clock_sync in 42.17, action_expired in 39.71,
        // server_drain_ended in 39.130, challenge_withdrawn in 39.189
        expect(socket.handlers.size).toBe(22);
        unmount();
        expect(socket.handlers.size).toBe(0);
        setToken(null);
        mount();
        expect(socket.connect).toHaveBeenCalledTimes(1);
    });
});

describe('useGameSocket: game events', () => {
    it('match_found carries the marks of the players: sponsor badges (task 25.4) and the cups of the day', async () => {
        const {opts} = mount();
        await flush();
        await emit('match_found', {...MATCH, white_sponsor: true, black_podium: 2});
        expect(opts.setWhitePlayer).toHaveBeenCalledWith({username: 'A', rating: '1500', sponsor: true, podium: null, bot: false});
        expect(opts.setBlackPlayer).toHaveBeenCalledWith({username: 'B', rating: '1400', sponsor: false, podium: 2, bot: false});
    });

    it('match_found marks a bot opponent (house bots in arenas, task 41.36)', async () => {
        const {opts} = mount();
        await flush();
        await emit('match_found', {...MATCH, black_bot: true});
        expect(opts.setBlackPlayer).toHaveBeenCalledWith({username: 'B', rating: '1400', sponsor: false, podium: null, bot: true});
    });

    it('match_found carries the arena early-draw threshold; a snapshot without it keeps it; a new game resets it (46.6)', async () => {
        const {result} = mount();
        await flush();
        await emit('match_found', {...MATCH, early_draw_plies: 20});
        expect(result.current.earlyDrawPlies).toBe(20);
        await emit('match_found', MATCH);                 // the same game again, without the field: kept
        expect(result.current.earlyDrawPlies).toBe(20);
        await emit('match_found', {...MATCH, game_id: 6});
        expect(result.current.earlyDrawPlies).toBe(0);
    });

    it('match_found: berserk and the hourglass of the game shown stay when a snapshot does not name them; a new game resets them (48.13 step 102)', async () => {
        const {opts, result} = mount();
        await flush();
        await emit('match_found', {...MATCH, white_berserk: true});
        expect(result.current.berserk).toEqual({allowed: true, white: true, black: false});
        opts.setHourglass.mockClear();
        const bare = {game_id: 5, color: 'black', state_version: 3, fen: AFTER_E4};  // a poll's snapshot: no marks
        await emit('match_found', bare);
        expect(result.current.berserk).toEqual({allowed: true, white: true, black: false});
        expect(opts.setHourglass).not.toHaveBeenCalled();
        expect(opts.setIsRatedGame).toHaveBeenLastCalledWith(true);             // rated unless the server says it is not
        await emit('match_found', {...bare, game_id: 6});                        // a new game without them: none
        expect(result.current.berserk).toEqual({allowed: false, white: false, black: false});
        expect(opts.setHourglass).toHaveBeenLastCalledWith(false);
        expect(result.current.earlyDrawPlies).toBe(0);
    });

    it('match_found of a fresh game: the start line of the player\'s colour goes after three seconds, unless another replaced it (48.13 step 102)', async () => {
        vi.useFakeTimers();
        vi.stubGlobal('fetch', vi.fn(() => new Promise(() => undefined)));  // no poll answers: only the event writes
        const {opts} = mount();
        await flush();
        await emit('match_found', {...MATCH, color: 'white', draw_offer_from: null});
        const shown = opts.setDrawOfferStatus.mock.lastCall?.[0];
        expect(shown).toEqual(status('status.gameStartedWhite'));
        expect(opts.playAudio).toHaveBeenCalledWith('start');
        const calls = opts.setDrawOfferStatus.mock.calls.length;
        await act(async () => {
            await vi.advanceTimersByTimeAsync(2999);
        });
        expect(opts.setDrawOfferStatus).toHaveBeenCalledTimes(calls);
        await act(async () => {
            await vi.advanceTimersByTimeAsync(1);
        });
        const clear = opts.setDrawOfferStatus.mock.lastCall?.[0] as (prev: unknown) => unknown;
        expect(clear(shown)).toBeNull();                                         // still shown: it goes
        const other = status('status.drawOffered');
        expect(clear(other)).toBe(other);                                        // another line took its place: it stays
    });

    it('match_found of a fresh game with the opponent\'s standing offer shows the offer, still with the start sound (48.13 step 102)', async () => {
        const {opts} = mount();
        await flush();
        await emit('match_found', MATCH);                                        // black, no move yet, offer from 9 = the opponent
        expect(opts.setDrawOfferStatus).toHaveBeenLastCalledWith(status('status.drawOffered'));
        expect(opts.playAudio).toHaveBeenCalledWith('start');
    });

    it('match_found of a game in progress: a standing offer is shown, and an offer that no longer stands is taken away (48.13 step 102)', async () => {
        const {opts} = mount();
        await flush();
        const inProgress = {...MATCH, pgn: '1. e4 e5', fen: undefined};
        await emit('match_found', inProgress);
        expect(opts.setDrawOfferStatus).toHaveBeenLastCalledWith(status('status.drawOffered'));
        expect(opts.playAudio).not.toHaveBeenCalledWith('start');
        await emit('match_found', {...inProgress, draw_offer_from: null, state_version: 3});
        const update = opts.setDrawOfferStatus.mock.lastCall?.[0] as (prev: unknown) => unknown;
        expect(update(status('status.drawOffered'))).toBeNull();                 // the offer no longer stands
        const other = status('status.gameStartedBlack');
        expect(update(other)).toBe(other);                                       // any other line stays
    });

    it("the reconnect snapshot: an own offer it does not show is no longer 'sent', unless the socket still carries it (task 39.188)", async () => {
        const {opts} = mount();
        await flush();
        const inProgress = {...MATCH, pgn: '1. e4 e5', fen: undefined, draw_offer_from: null};
        const sent = status('status.drawOfferSent');
        await emit('match_found', inProgress);
        let update = opts.setDrawOfferStatus.mock.lastCall?.[0] as (prev: unknown) => unknown;
        expect(update(sent)).toBeNull();                       // lost with a dead socket, or declined meanwhile
        socket.hasKeptAction.mockImplementation((gameId: number, action: string) => gameId === 5 && action === 'offer_draw');
        await emit('match_found', {...inProgress, state_version: 3});
        update = opts.setDrawOfferStatus.mock.lastCall?.[0] as (prev: unknown) => unknown;
        expect(update(sent)).toBe(sent);                       // sent again after this snapshot: still on its way
        socket.hasKeptAction.mockImplementation(() => false);
    });

    it('match_found puts the game on the board: colour, clocks, players, position, draw offer', async () => {
        const {opts, result} = mount();
        await flush();
        await emit('match_found', MATCH);
        expect(opts.setGameId).toHaveBeenCalledWith(5);
        expect(opts.setMyColor).toHaveBeenCalledWith('black');
        expect(opts.setWhiteTimeMs).toHaveBeenCalledWith(100000);
        expect(opts.setWhitePlayer).toHaveBeenCalledWith({username: 'A', rating: '1500', sponsor: false, podium: null, bot: false});
        expect(opts.setBlackPlayer).toHaveBeenCalledWith({username: 'B', rating: '1400', sponsor: false, podium: null, bot: false});
        expect(opts.setIsRatedGame).toHaveBeenCalledWith(false);
        expect(opts.setHourglass).toHaveBeenCalledWith(true);
        expect(opts.playAudio).toHaveBeenCalledWith('start');
        expect(opts.setGame).toHaveBeenCalled();
        expect(result.current.berserk.allowed).toBe(true);
    });

    it('a game already in progress put on a fresh page does not sound like a new start (task 39.60)', async () => {
        // After a page reload the game is new to this page; its moves say it is not a new game (owner report 09.12).
        const {opts} = mount();
        await flush();
        await emit('match_found', {...MATCH, pgn: '1. e4 e5 2. Nf3 Nc6', fen: undefined, draw_offer_from: null});
        expect(opts.setGameId).toHaveBeenCalledWith(5);
        expect(opts.playAudio).not.toHaveBeenCalledWith('start');
    });

    it('match_found: a Fischer game is played on this board with its history (48.35), a snapshot without game_id is ignored', async () => {
        const {opts} = mount();
        await flush();
        await emit('match_found', {});
        expect(opts.setGameId).not.toHaveBeenCalled();
        // Both sides castled and White played a4 (positions checked against python-chess, the server's rules).
        const start = 'rk5r/pppppppp/8/8/8/8/PPPPPPPP/RK5R w HAha - 0 1';
        const header = `[Variant "Chess960"]\n[SetUp "1"]\n[FEN "${start}"]`;
        await emit('match_found', {game_id: 6, variant: 'chess960', fen: 'r4rk1/pppppppp/8/8/P7/8/1PPPPPPP/R4RK1 b - - 0 2',
            pgn: `${header}\n\n1. O-O O-O 2. a4`, color: 'black'});
        expect(opts.navigate).not.toHaveBeenCalled();
        expect(opts.setGameId).toHaveBeenCalledWith(6);
        const shown = opts.setGame.mock.calls.at(-1)?.[0];
        expect(shown.fen()).toBe('r4rk1/pppppppp/8/8/P7/8/1PPPPPPP/R4RK1 b - - 0 2');
        expect(shown.history()).toEqual(['O-O', 'O-O', 'a4']);
        expect(opts.setHistory.mock.calls.at(-1)?.[0].map((move: {lan: string}) => move.lan)).toEqual(['b1h1', 'b8h8', 'a2a4']);
    });

    it('match_found: restoring by PGN, with a broken PGN — by FEN; the same game without a new start mark', async () => {
        const {opts} = mount();
        await flush();
        await emit('match_found', {game_id: 5, pgn: '1. e4 e5', fen: START_FEN});
        expect(opts.setHistory).toHaveBeenLastCalledWith([expect.anything(), expect.anything()]);
        await emit('match_found', {game_id: 5, pgn: '1. zz9', fen: START_FEN, color: 'white'});
        await emit('match_found', {game_id: 5, color: 'white'});
        opts.playAudio.mockClear();
        opts.gameIdRef.current = 5;
        await emit('match_found', {game_id: 5, color: 'white', draw_offer_from: 9, opponent_id: 9});
        expect(opts.playAudio).not.toHaveBeenCalled();
        expect(opts.setDrawOfferStatus).toHaveBeenCalled();
        await emit('match_found', {game_id: 5, color: 'white'});
    });

    it('match_found with a position that does not load still puts the game on the board, at the start (48.13 step 92)', async () => {
        // A broken PGN and a broken FEN used to throw half-way through the handler: the game id and colour were set,
        // the board, its history and the status were not (the spectator's twin was fixed in task 42.16).
        const {opts} = mount();
        await flush();
        await emit('match_found', {game_id: 5, color: 'white', pgn: '1. zz9', fen: 'not a position'});
        expect(opts.setGameId).toHaveBeenCalledWith(5);
        expect(opts.setGame.mock.lastCall?.[0].fen()).toBe(START_FEN);
        expect(opts.setHistory).toHaveBeenLastCalledWith([]);
        expect(opts.setViewIndex).toHaveBeenLastCalledWith(-1);
        expect(opts.playAudio).toHaveBeenCalledWith('start');
        expect(opts.setDrawOfferStatus).toHaveBeenCalled();
    });

    it('an older snapshot of the game on the board does not take it back (task 43.13, P2-08)', async () => {
        const {opts} = mount();
        await flush();
        await emit('match_found', {...MATCH, state_version: 2});
        await emit('move_made', {game_id: 5, state_version: 3, san: 'e5', fen: AFTER_E4});
        opts.setGame.mockClear();
        await emit('match_found', {...MATCH, state_version: 2});        // the reconnect snapshot, late
        expect(opts.setGame).not.toHaveBeenCalled();
        expect(opts.stateVersionRef.current).toBe(3);
        await emit('match_found', {...MATCH, state_version: 4});        // a newer one is applied
        expect(opts.stateVersionRef.current).toBe(4);
    });

    it('a snapshot of the same version keeps an own move that waits for its answer on the board (task 39.67)', async () => {
        const {opts} = mount();
        await flush();
        await emit('match_found', {...MATCH, state_version: 2});
        opts.setGame.mockClear();
        opts.setHistory.mockClear();
        opts.setWhiteTimeMs.mockClear();
        // The reconnect snapshot comes before the server reads the move resent with the reconnection: it does not have it.
        socket.hasUnansweredMove.mockImplementation((gameId: number) => gameId === 5);
        await emit('match_found', {...MATCH, state_version: 2, white_time_ms: 95000});
        expect(opts.setGame).not.toHaveBeenCalled();
        expect(opts.setHistory).not.toHaveBeenCalled();
        expect(opts.setWhiteTimeMs).toHaveBeenCalledWith(95000);          // the clocks are the server's all the same
        await emit('match_found', {...MATCH, state_version: 3});          // the move went in: a newer snapshot applies
        expect(opts.setGame).toHaveBeenCalledTimes(1);
        socket.hasUnansweredMove.mockImplementation(() => false);
        await emit('match_found', {...MATCH, state_version: 3});          // nothing waits: the same version applies
        expect(opts.setGame).toHaveBeenCalledTimes(2);
    });

    it('match_found while spectating leaves the spectating', async () => {
        mount({spectatingGameId: 8});
        await flush();
        await emit('match_found', MATCH);
        expect(socket.send).toHaveBeenCalledWith('leave_spectate', {game_id: 8});
    });

    it('move_made: position, clocks and version; another game is ignored; a move with the game over — the result', async () => {
        const {opts} = mount();
        await flush();
        opts.gameIdRef.current = 5;
        await emit('move_made', {game_id: 99, fen: AFTER_E4});
        expect(opts.setGame).not.toHaveBeenCalled();
        await emit('move_made', {game_id: 5, state_version: 4, white_time_ms: 1, black_time_ms: 2, san: 'e4', fen: AFTER_E4});
        expect(opts.stateVersionRef.current).toBe(4);
        expect(opts.setWhiteTimeMs).toHaveBeenCalledWith(1);
        expect(opts.playAudio).toHaveBeenCalledWith('move');
        await emit('move_made', {game_id: 5, pgn: '1. e4', game_over: true, result: '1-0'});
        expect(opts.setGameOverResult).toHaveBeenCalledWith('1-0');
        expect(opts.playOutcomeSound).toHaveBeenCalledWith('1-0');
        expect(opts.updateSessionStats).toHaveBeenCalledWith('1-0');
        // A repeated result is not sounded a second time.
        await emit('game_over', {game_id: 5, result: '1-0', reason: 'checkmate', white_time_ms: 3, black_time_ms: 4});
        expect(opts.playOutcomeSound).toHaveBeenCalledTimes(1);
    });

    it('an arena no-show is said as a win or a loss by no-show, not as "aborted" (task 46.5)', async () => {
        const {opts} = mount();
        await flush();
        opts.gameIdRef.current = 5;
        opts.myColorRef.current = 'black';
        await emit('game_over', {game_id: 5, result: '*', reason: 'aborted', no_show: 'white'});
        expect(opts.setDrawOfferStatus).toHaveBeenLastCalledWith(expect.objectContaining({key: 'status.noShowWin'}));
        opts.setGameOverResult.mockClear();
        opts.gameOverResultRef.current = null;
        opts.gameIdRef.current = 6;
        await emit('game_over', {game_id: 6, result: '*', reason: 'aborted', no_show: 'black'});
        expect(opts.setDrawOfferStatus).toHaveBeenLastCalledWith(expect.objectContaining({key: 'status.noShowLoss'}));
        opts.gameIdRef.current = 7;
        opts.gameOverResultRef.current = null;
        await emit('game_over', {game_id: 7, result: '*', reason: 'aborted'});      // outside an arena: an abort
        expect(opts.setDrawOfferStatus).toHaveBeenLastCalledWith(expect.objectContaining({key: 'status.aborted'}));
    });

    it('move_made: broken PGN and FEN do not break the board', async () => {
        const {opts} = mount();
        await flush();
        await emit('move_made', {pgn: '1. zz9', fen: 'not a fen'});
        expect(opts.setGame).not.toHaveBeenCalled();
        await emit('move_made', {pgn: '1. zz9', fen: AFTER_E4});
        expect(opts.setGame).toHaveBeenCalled();
    });

    it('a move clears the draw offer: one\'s own move answers an incoming one, the opponent\'s move an outgoing one', async () => {
        const {opts} = mount();
        await flush();
        opts.myColorRef.current = 'white';
        await emit('move_made', {fen: AFTER_E4, san: 'e4'});
        const updater = opts.setDrawOfferStatus.mock.calls.at(-1)![0] as (prev: any) => any;
        expect(typeof updater).toBe('function');
        expect(updater({key: 'status.drawOffered'})).toBeDefined();
        expect(updater(null)).toBeNull();
    });

    it('spectator: the result of another game sounds like a draw and does not go to the statistics', async () => {
        const {opts} = mount({spectatingGameId: 8});
        await flush();
        await emit('game_over', {game_id: 8, result: '0-1', reason: 'resignation'});
        expect(opts.playAudio).toHaveBeenCalledWith('draw');
        expect(opts.updateSessionStats).not.toHaveBeenCalled();
    });

    it('berserk: clocks and a mark; ignored after the game ends', async () => {
        const {opts, result} = mount();
        await flush();
        await emit('berserk', {white_time_ms: 5, black_time_ms: 6, berserk_allowed: false, white_berserk: true});
        expect(opts.setWhiteTimeMs).toHaveBeenCalledWith(5);
        expect(result.current.berserk.white).toBe(true);
        opts.setWhiteTimeMs.mockClear();
        opts.gameOverResultRef.current = '1-0';
        await emit('berserk', {white_time_ms: 7});
        expect(opts.setWhiteTimeMs).not.toHaveBeenCalled();
    });

    it('an event with one side\'s clock sets only that side (applyEventClocks, 48.13 step 68)', async () => {
        const {opts} = mount();
        await flush();
        await emit('berserk', {white_time_ms: 8});
        expect(opts.setWhiteTimeMs).toHaveBeenCalledWith(8);
        expect(opts.setBlackTimeMs).not.toHaveBeenCalled();
    });

    it('clock_sync after an outage: the clocks of the shown position; another game or version, or a finished game — no (42.17)', async () => {
        const {opts} = mount();
        await flush();
        opts.gameIdRef.current = 5;
        opts.stateVersionRef.current = 3;
        await emit('clock_sync', {game_id: 5, state_version: 3, white_time_ms: 41000, black_time_ms: 52000});
        expect(opts.setWhiteTimeMs).toHaveBeenCalledWith(41000);
        expect(opts.setBlackTimeMs).toHaveBeenCalledWith(52000);
        opts.setWhiteTimeMs.mockClear();
        await emit('clock_sync', {game_id: 6, state_version: 3, white_time_ms: 1, black_time_ms: 1});   // not this board
        await emit('clock_sync', {game_id: 5, state_version: 2, white_time_ms: 1, black_time_ms: 1});   // an older position
        await emit('clock_sync', {game_id: 5, state_version: 4, white_time_ms: 1, black_time_ms: 1});   // a move not shown yet
        opts.gameOverResultRef.current = '1-0';
        await emit('clock_sync', {game_id: 5, state_version: 3, white_time_ms: 1, black_time_ms: 1});   // the game is over
        expect(opts.setWhiteTimeMs).not.toHaveBeenCalled();
    });

    it('draw and rematch: events of one\'s own game change the status and sound; foreign ones and those after the result — no', async () => {
        const {opts} = mount();
        await flush();
        await emit('draw_offered', {game_id: 5});
        expect(opts.setDrawOfferStatus).not.toHaveBeenCalled();  // there is no game on the board yet
        opts.gameIdRef.current = 5;
        await emit('draw_offered', {game_id: 5});
        expect(opts.playAudio).toHaveBeenCalledWith('offer');
        await emit('draw_declined', {game_id: 5});
        expect(opts.playAudio).toHaveBeenCalledWith('decline');
        await emit('rematch_offered', {game_id: 5});
        expect(opts.setRematchStatus).toHaveBeenCalledWith('offered_by_opponent');
        await emit('rematch_declined', {});
        expect(opts.setRematchStatus).toHaveBeenCalledWith('declined');
        opts.gameOverResultRef.current = '1-0';
        opts.setDrawOfferStatus.mockClear();
        await emit('draw_offered', {game_id: 5});
        await emit('draw_declined', {game_id: 5});
        expect(opts.setDrawOfferStatus).not.toHaveBeenCalled();
    });

    it('a declined draw is a passing notice: three seconds later it clears, unless another line replaced it (48.13 step 100)', async () => {
        vi.useFakeTimers();
        vi.stubGlobal('fetch', vi.fn(() => new Promise(() => undefined)));  // no poll answers: only the event writes
        const {opts} = mount({gameIdRef: {current: 5}});
        await flush();
        opts.setDrawOfferStatus.mockClear();
        await emit('draw_declined', {game_id: 5});
        expect(opts.setDrawOfferStatus).toHaveBeenCalledTimes(1);
        expect(opts.setDrawOfferStatus.mock.calls[0][0]).toMatchObject({key: 'status.drawDeclined'});
        expect(opts.playAudio).toHaveBeenCalledWith('decline');
        await act(async () => {
            await vi.advanceTimersByTimeAsync(2999);
        });
        expect(opts.setDrawOfferStatus).toHaveBeenCalledTimes(1);
        await act(async () => {
            await vi.advanceTimersByTimeAsync(1);
        });
        expect(opts.setDrawOfferStatus).toHaveBeenCalledTimes(2);
        const clear = opts.setDrawOfferStatus.mock.calls[1][0] as (shown: unknown) => unknown;
        expect(clear({key: 'status.drawDeclined'})).toBeNull();          // still shown: cleared
        const offered = {key: 'status.drawOffered'};
        expect(clear(offered)).toBe(offered);                             // a new offer came meanwhile: kept
        expect(clear(null)).toBeNull();
    });

    it('connected returns the challenge to the lobby if a search is on', async () => {
        const {opts, result} = mount();
        await flush();
        await emit('connected');
        expect(socket.send).not.toHaveBeenCalledWith('join_queue', expect.anything());
        await act(async () => result.current.startMatchmaking());
        socket.send.mockClear();
        opts.gameIdRef.current = null;
        await emit('connected');
        expect(socket.send).toHaveBeenCalledWith('join_queue', {base_time_ms: 180000, increment_ms: 2000, rated: true});
    });

    it('invite_created: the code, copying to the clipboard and a "copied" mark', async () => {
        const writeText = vi.fn(async () => undefined);
        Object.defineProperty(navigator, 'clipboard', {value: {writeText}, configurable: true});
        const {result} = mount();
        await flush();
        await emit('invite_created', {});
        expect(result.current.createdInviteCode).toBeNull();
        await emit('invite_created', {code: 'abc'});
        expect(result.current.createdInviteCode).toBe('abc');
        expect(result.current.inviteCopied).toBe(true);
        expect(writeText).toHaveBeenCalledWith(expect.stringMatching(/\/challenge\/abc$/));
        act(() => result.current.handleCopyInviteLink());
        expect(writeText).toHaveBeenCalledTimes(2);
    });

    it('cancelPrivateInvite withdraws the link on the server and drops it at once (owner, 11.12.2026)', async () => {
        const fetchMock = stubFetch();
        const {result} = mount();
        await flush();
        await emit('invite_created', {code: 'abc'});
        await act(async () => result.current.cancelPrivateInvite());
        expect(result.current.createdInviteCode).toBeNull();
        const cancel = fetchMock.mock.calls.find(([url]) => String(url).includes('/profile/matchmaking/invite/abc/cancel'));
        expect(cancel?.[1]?.method).toBe('POST');
        // Nothing to withdraw: no second request.
        await act(async () => result.current.cancelPrivateInvite());
        expect(fetchMock.mock.calls.filter(([url]) => String(url).includes('/cancel'))).toHaveLength(1);
    });

    it('cancelPrivateInvite(code) withdraws a sent challenge even after the panel link was cleared (review of #848)', async () => {
        const fetchMock = stubFetch();
        const {result} = mount();
        await flush();
        expect(result.current.createdInviteCode).toBeNull();  // e.g. the game type changed after the challenge was sent
        await act(async () => result.current.cancelPrivateInvite('sent123'));
        expect(fetchMock.mock.calls.some(([url]) => String(url).includes('/profile/matchmaking/invite/sent123/cancel'))).toBe(true);
    });

    it('spectate_started: the board switches to another game; during one\'s own — a refusal', async () => {
        const {opts, result} = mount();
        await flush();
        act(() => result.current.handleSpectateGame(8));
        opts.gameIdRef.current = 5;                          // one's own game started while the answer was pending
        await emit('spectate_started', {game_id: 8});
        expect(socket.send).toHaveBeenCalledWith('leave_spectate', {game_id: 8});
        expect(opts.setSpectatingGameId).not.toHaveBeenCalled();

        opts.gameIdRef.current = null;
        act(() => result.current.handleSpectateGame(8));
        await emit('spectate_started', {game_id: 8, white_username: 'W', black_username: '', pgn: '1. e4 e5', is_rated: false});
        expect(opts.setSpectatingGameId).toHaveBeenCalledWith(8);
        expect(opts.setMyColor).toHaveBeenCalledWith('white');
        expect(opts.setBlackPlayer).toHaveBeenCalledWith({username: '', rating: '1200', sponsor: false, podium: null, bot: false});
        act(() => result.current.handleSpectateGame(9));
        await emit('spectate_started', {game_id: 9, pgn: '1. zz9', fen: START_FEN});
        act(() => result.current.handleSpectateGame(9));
        await emit('spectate_started', {game_id: 9, fen: START_FEN});
        expect(opts.playAudio).toHaveBeenCalledWith('start');
    });

    it('spectate_started puts the watched game\'s own version, clocks, marks and players on the board (48.13 step 101)', async () => {
        const {opts, result} = mount();
        await flush();
        act(() => result.current.handleSpectateGame(8));
        await emit('spectate_started', {game_id: 8, state_version: 12, white_username: 'W', white_rating: 1800,
            black_username: 'B', black_rating: 1750, white_time_ms: 61000, black_time_ms: 0, base_time_ms: 180000,
            hourglass: true, berserk_allowed: true, black_berserk: true, fen: START_FEN});
        expect(opts.stateVersionRef.current).toBe(12);
        expect(opts.setWhiteTimeMs).toHaveBeenCalledWith(61000);
        expect(opts.setBlackTimeMs).toHaveBeenCalledWith(0);          // a clock at zero stays at zero
        expect(opts.setIsRatedGame).toHaveBeenCalledWith(true);       // rated unless the server says it is not
        expect(opts.setHourglass).toHaveBeenCalledWith(true);
        expect(opts.setWhitePlayer).toHaveBeenCalledWith(expect.objectContaining({username: 'W', rating: '1800'}));
        expect(opts.setBlackPlayer).toHaveBeenCalledWith(expect.objectContaining({username: 'B', rating: '1750'}));
        expect(result.current.berserk).toEqual({allowed: true, white: false, black: true});
        expect(opts.setDrawOfferStatus).toHaveBeenLastCalledWith(status('status.spectating', {white: 'W', black: 'B'}));
    });

    it('spectate_started asked for by another tab of the player leaves this tab alone (task 39.99)', async () => {
        // The server sends spectate_started to every tab of the player. A tab that did not ask used to drop its bot
        // game and become the spectator, or - in its own live game - send leave_spectate, which the server applies by
        // user_id, so the asking tab kept showing "watching" without receiving a move.
        const {opts, result} = mount();
        await flush();
        await emit('spectate_started', {game_id: 7, white_username: 'W', black_username: 'B', fen: START_FEN});
        expect(opts.exitBotGame).not.toHaveBeenCalled();
        expect(opts.setSpectatingGameId).not.toHaveBeenCalled();
        expect(opts.setGame).not.toHaveBeenCalled();

        opts.gameIdRef.current = 5;                          // this tab plays its own game
        await emit('spectate_started', {game_id: 7});
        expect(socket.send).not.toHaveBeenCalledWith('leave_spectate', {game_id: 7});

        opts.gameIdRef.current = null;                       // this tab asks for game 8: an answer about 7 passes it by
        act(() => result.current.handleSpectateGame(8));
        await emit('spectate_started', {game_id: 7});
        expect(opts.setSpectatingGameId).not.toHaveBeenCalled();
        await emit('spectate_started', {game_id: 8, white_username: 'W', black_username: 'B', fen: START_FEN});
        expect(opts.exitBotGame).toHaveBeenCalledTimes(1);
        expect(opts.setSpectatingGameId).toHaveBeenCalledWith(8);

        opts.setSpectatingGameId.mockClear();                // the answer is taken once: a repeat is another tab's
        await emit('spectate_started', {game_id: 8, white_username: 'W', black_username: 'B', fen: START_FEN});
        expect(opts.setSpectatingGameId).not.toHaveBeenCalled();
    });

    it('spectate_started of a Chess960 game: the position is shown and followed, the handler does not crash (task 42.16)', async () => {
        // The server sends the position in Shredder-FEN ("GEge"), which chess.js refuses: the spectator's board used to
        // throw and keep a half-set state. Now it plays by the Fischer rules (48.35), castling rights and all.
        const {opts, result} = mount();
        await flush();
        const start = 'bqnbrkrn/pppppppp/8/8/8/8/PPPPPPPP/BQNBRKRN w GEge - 0 1';
        act(() => result.current.handleSpectateGame(12));
        await emit('spectate_started', {game_id: 12, variant: 'chess960', fen: start, state_version: 0,
            pgn: `[Variant "Chess960"]\n[SetUp "1"]\n[FEN "${start}"]\n\n*`});
        expect(opts.setSpectatingGameId).toHaveBeenCalledWith(12);
        const shown = opts.setGame.mock.calls.at(-1)?.[0];
        expect(shown.fen()).toBe(start);
        expect(opts.playAudio).toHaveBeenCalledWith('start');

        const after = 'bqnbrkrn/pppppppp/8/8/4P3/8/PPPP1PPP/BQNBRKRN b GEge - 0 1';
        await emit('move_made', {game_id: 12, state_version: 1, fen: after, san: 'e4', uci: 'e2e4'});
        expect(opts.setGame.mock.calls.at(-1)?.[0].fen().split(' ')[0]).toBe('bqnbrkrn/pppppppp/8/8/4P3/8/PPPP1PPP/BQNBRKRN');
    });

    it('spectate_unavailable while watching: the board leaves the watched game instead of freezing (task 45.19, A-6)', async () => {
        // The server ends watching (the game is gone, or a child the viewer may not see joined - kid_watchers.py): the
        // client used to keep the frozen board under the error text, still "watching".
        const {opts, result} = mount();
        await flush();
        act(() => result.current.handleSpectateGame(12));
        await emit('spectate_started', {game_id: 12, white_username: 'W', black_username: 'B', fen: START_FEN});
        opts.setSpectatingGameId.mockClear();
        opts.setGame.mockClear();
        await emit('error', SPECTATE_REFUSED(12));
        expect(opts.setSpectatingGameId).toHaveBeenCalledWith(null);
        expect(opts.setGame).toHaveBeenCalledTimes(1);
        expect(opts.setDrawOfferStatus).toHaveBeenCalled();     // the reason stays on screen
    });

    it('draw_offer_too_soon for an offer the socket sent again after a reconnect shows no error and takes the offer away (task 39.188)', async () => {
        const {opts} = mount();
        await flush();
        await emit('match_found', {...MATCH, pgn: '1. e4 e5', fen: undefined, draw_offer_from: null});
        const sent = status('status.drawOfferSent');
        socket.wasResentDrawOffer.mockImplementation((gameId: number) => gameId === 5);
        opts.setDrawOfferStatus.mockClear();
        await emit('error', {event: 'error', game_id: 5, code: 'draw_offer_too_soon'});
        expect(opts.setDrawOfferStatus).toHaveBeenCalledTimes(1);
        const update = opts.setDrawOfferStatus.mock.lastCall?.[0] as (prev: unknown) => unknown;
        expect(update(sent)).toBeNull();
        socket.wasResentDrawOffer.mockImplementation(() => false);
        opts.setDrawOfferStatus.mockClear();
        await emit('error', {event: 'error', game_id: 5, code: 'draw_offer_too_soon'});   // an offer sent once: the usual text
        expect(opts.setDrawOfferStatus).toHaveBeenLastCalledWith(expect.objectContaining({key: expect.anything()}));
    });

    it('a spectator asks for its game again after a reconnect and gets the fresh state (audit 39.253)', async () => {
        // The server drops a spectator whose last board was gone over 2 s and sends no snapshot of a watched game on
        // connect: the board froze and the clock ran to zero until a new click.
        const {opts, result} = mount();
        await flush();
        act(() => result.current.handleSpectateGame(12));
        await emit('spectate_started', {game_id: 12, white_username: 'W', black_username: 'B', fen: START_FEN});
        socket.send.mockClear();
        opts.setSpectatingGameId.mockClear();
        await emit('connected', {});
        expect(socket.send).toHaveBeenCalledWith('spectate_game', {game_id: 12});
        await emit('spectate_started', {game_id: 12, state_version: 30, white_username: 'W', black_username: 'B',
            pgn: '1. e4 e5 2. Nf3', white_time_ms: 41000, black_time_ms: 52000});
        expect(opts.setSpectatingGameId).not.toHaveBeenCalled();   // the same watch renewed, not a new one
        expect(opts.stateVersionRef.current).toBe(30);
        expect(opts.setWhiteTimeMs).toHaveBeenLastCalledWith(41000);
        expect(opts.setGame.mock.calls.at(-1)?.[0].history()).toEqual(['e4', 'e5', 'Nf3']);
        // The game ended while the socket was away: the refusal takes it off the board instead of freezing it.
        await emit('connected', {});
        opts.setSpectatingGameId.mockClear();
        await emit('error', SPECTATE_REFUSED(12));
        expect(opts.setSpectatingGameId).toHaveBeenCalledWith(null);
    });

    it('a renewed watch keeps the spectator\'s chat and ignores a snapshot older than the shown move (audit 39.253)', async () => {
        // Review of the fix: the same game's spectate_started used to reset the board as for a new game - the chat, which
        // a spectator cannot ask for again (chat_history is the players'), was wiped on every blip.
        const {opts, result} = mount();
        await flush();
        act(() => result.current.handleSpectateGame(12));
        await emit('spectate_started', {game_id: 12, state_version: 4, white_username: 'W', black_username: 'B',
            pgn: '1. e4 e5'});
        await emit('chat_message', {game_id: 12, sender: 'W', text: 'gl'});
        await emit('connected', {});
        opts.setGame.mockClear();
        opts.setWhiteTimeMs.mockClear();
        await emit('spectate_started', {game_id: 12, state_version: 3, white_username: 'W', black_username: 'B',
            pgn: '1. e4', white_time_ms: 1000});                  // older than the shown move: nothing changes
        expect(opts.setGame).not.toHaveBeenCalled();
        expect(opts.setWhiteTimeMs).not.toHaveBeenCalled();
        expect(opts.stateVersionRef.current).toBe(4);
        // A blip with no move meanwhile (the usual case): the clocks follow, the position and the move in view stay.
        await emit('connected', {});
        opts.setViewIndex.mockClear();
        await emit('spectate_started', {game_id: 12, state_version: 4, white_username: 'W', black_username: 'B',
            pgn: '1. e4 e5', white_time_ms: 30000});
        expect(opts.setWhiteTimeMs).toHaveBeenLastCalledWith(30000);
        expect(opts.setGame).not.toHaveBeenCalled();
        expect(opts.setViewIndex).not.toHaveBeenCalled();
        await emit('connected', {});
        await emit('spectate_started', {game_id: 12, state_version: 5, white_username: 'W', black_username: 'B',
            pgn: '1. e4 e5 2. Nf3'});
        expect(opts.stateVersionRef.current).toBe(5);
        expect(opts.setGame).toHaveBeenCalledTimes(1);
        expect(result.current.chatMessages.map((m) => m.text)).toEqual(['gl']);
    });

    it('a reconnect asks for no watch over a finished watched game or during one\'s own live game (audit 39.253)', async () => {
        const {opts, result} = mount();
        await flush();
        act(() => result.current.handleSpectateGame(12));
        await emit('spectate_started', {game_id: 12, white_username: 'W', black_username: 'B', fen: START_FEN});
        opts.gameOverResultRef.current = '1-0';                  // the spectator saw the result
        socket.send.mockClear();
        await emit('connected', {});
        expect(socket.send).not.toHaveBeenCalledWith('spectate_game', expect.anything());
        opts.gameOverResultRef.current = null;
        await emit('match_found', MATCH);                        // the player's own game started
        socket.send.mockClear();
        await emit('connected', {});
        expect(socket.send).not.toHaveBeenCalledWith('spectate_game', expect.anything());
    });

    it('a refused request to watch game B never kicks the spectator of game A (task 51.3)', async () => {
        // The spectator of 12 clicks the finished game 14 in the Live list: the refusal names 14. It used to carry no
        // id, and the client took "no id" for "about my watch" and reset the board.
        const {opts, result} = mount();
        await flush();
        act(() => result.current.handleSpectateGame(12));
        await emit('spectate_started', {game_id: 12, white_username: 'W', black_username: 'B', fen: START_FEN});
        act(() => result.current.handleSpectateGame(14));
        opts.setSpectatingGameId.mockClear();
        opts.setGame.mockClear();
        opts.setDrawOfferStatus.mockClear();
        await emit('error', SPECTATE_REFUSED(14));
        expect(opts.setSpectatingGameId).not.toHaveBeenCalled();
        expect(opts.setGame).not.toHaveBeenCalled();
        expect(opts.setDrawOfferStatus).toHaveBeenCalledTimes(1);   // the tab that asked is told why
        // A refusal for a game this tab neither watches nor asked for (another tab asked): nothing at all.
        opts.setDrawOfferStatus.mockClear();
        await emit('error', SPECTATE_REFUSED(15));
        expect(opts.setDrawOfferStatus).not.toHaveBeenCalled();
        expect(opts.setSpectatingGameId).not.toHaveBeenCalled();
    });

    it('chat: a message goes to the feed, a foreign one sounds, one\'s own — no, empty and another game\'s are ignored', async () => {
        const {opts, result} = mount();
        await flush();
        opts.gameIdRef.current = 5;
        await emit('chat_message', {game_id: 5, sender: 'other', text: 'hello'});
        await emit('chat_message', {game_id: 5, sender: 'me', text: 'reply'});
        await emit('chat_message', {game_id: 5, sender: '', text: ''});
        await emit('chat_message', {game_id: 77, sender: 'other', text: 'miss'});
        expect(result.current.chatMessages.map((m) => m.text)).toEqual(['hello', 'reply']);
        expect(opts.playAudio).toHaveBeenCalledTimes(1);
        expect(opts.playAudio).toHaveBeenCalledWith('chat');
    });

    it('chat after a reload (44.8, 39.59): a game that opens asks for its chat so far; history and live messages merge once each', async () => {
        const hello = {sender: 'alice', text: 'hello', timestamp: 10};
        const late = {sender: 'alice', text: 'still here', timestamp: 30};
        const {result} = mount();
        await flush();
        await emit('match_found', {...MATCH, game_id: 42});
        expect(socket.send).toHaveBeenCalledWith('chat_history', {game_id: 42});
        await emit('chat_history', {game_id: 7, messages: [late]});          // another game's history: ignored
        // The server kept `late`, answered the history with it, and only then the live event of `late` arrived.
        await emit('chat_history', {game_id: 42, messages: [hello, late]});
        await emit('chat_message', {game_id: 42, ...late});
        expect(result.current.chatMessages.map((m) => m.text)).toEqual(['hello', 'still here']);
        // The same words said again are a new message (a new server stamp).
        await emit('chat_message', {game_id: 42, ...late, timestamp: 31});
        expect(result.current.chatMessages).toHaveLength(3);
    });

    it('an unrelated refusal leaves the challenge in the lobby; only a refusal of the challenge itself ends it (task 41.26)', async () => {
        vi.useFakeTimers({shouldAdvanceTime: true});
        stubFetch();
        const {opts, result} = mount();
        await flush();
        for (const code of ['internal_error', 'invalid_message', 'unknown_action', 'chat_kid_mode', 'db_busy', 'players_busy']) {
            await emit('error', {code});
        }
        await act(async () => {
            vi.advanceTimersByTime(5 * 60_000);         // minute 5: the search is still on
        });
        expect(opts.setIsSearching).not.toHaveBeenCalledWith(false);
        expect(socket.send).not.toHaveBeenCalledWith('leave_queue', expect.anything());
        // server_draining only pauses the search since 39.130 (owner decision of 22.12.2026: an update must not make
        // players wait); its own tests are under "player actions".
        await emit('error', {code: 'server_draining'});
        expect(opts.setIsSearching).not.toHaveBeenCalledWith(false);
        // A refusal of the challenge itself answers the join this tab sent (task 39.132: the refusal names no action and
        // reaches every tab of the player).
        for (const code of ['invalid_time_control', 'self_in_game']) {
            await act(async () => result.current.startMatchmaking());
            opts.setIsSearching.mockClear();
            await emit('error', {code});
            expect(opts.setIsSearching).toHaveBeenCalledWith(false);
        }
    });

    it('server errors: a code leaves the search, "you are already playing" during a game is not an error, a move with a position returns the board', async () => {
        stubFetch();
        const {opts, result} = mount();
        await flush();
        await act(async () => result.current.startMatchmaking());
        await emit('error', {code: 'self_in_game'});
        expect(opts.setIsSearching).toHaveBeenCalledWith(false);
        opts.setIsSearching.mockClear();
        opts.gameIdRef.current = 5;
        await emit('error', {code: 'self_in_game'});
        expect(opts.setIsSearching).not.toHaveBeenCalled();
        await emit('error', {code: 'rate_limited'});
        expect(opts.setIsSearching).not.toHaveBeenCalled();
        expect(opts.playAudio).not.toHaveBeenCalledWith('illegal');

        // The shapes the server sends (websockets._reject and ActionContext.reject_move): each names its game.
        await emit('error', {event: 'error', action: 'make_move', code: 'rate_limited', params: {}, message: 'Too many',
            game_id: 5, pgn: '1. e4', state_version: 9});
        expect(opts.playAudio).toHaveBeenCalledWith('illegal');
        expect(opts.stateVersionRef.current).toBe(9);
        expect(opts.clearPremove).toHaveBeenCalled();
        await emit('error', {event: 'error', game_id: 5, reason: 'illegal_move', message: 'illegal_move', fen: AFTER_E4,
            state_version: 9});
        await emit('error', {event: 'error', game_id: 5, reason: 'version_mismatch', message: 'version_mismatch',
            pgn: '1. zz9', fen: START_FEN, state_version: 9});
        expect(opts.setGame).toHaveBeenCalledTimes(3);
    });

    it('a refusal without a position (game_inactive from reject_move) plays no sound and keeps the premoves (task 39.71)', async () => {
        const {opts} = mount();
        await flush();
        opts.gameIdRef.current = 5;
        await emit('error', {event: 'error', game_id: 5, reason: 'game_inactive', message: 'game_inactive'});
        expect(opts.playAudio).not.toHaveBeenCalledWith('illegal');
        expect(opts.clearPremove).not.toHaveBeenCalled();
        expect(opts.setGame).not.toHaveBeenCalled();
    });

    // A move the server failed without sending a position back (task 39.185: internal_error or db_busy from
    // websockets._process_message, exactly as ctx.error sends them): the board, which showed the move at once, goes back
    // to the last position the server gave it - otherwise it shows the opponent to move while the server runs the
    // player's clock, and the player loses on time.
    const FAILED_MOVE = (code: string) => ({event: 'error', code, params: {}, message: 'failed', game_id: 5, command_id: 'c1'});
    const shownMoves = (opts: Record<string, any>) => opts.setGame.mock.calls.at(-1)?.[0].history();
    // gameSocket remembered that this tab's waiting move 'c1' was refused (wasRefused; its own test: gameSocketResend).
    const refusedHere = () => socket.wasRefused.mockImplementation((commandId: unknown) => commandId === 'c1');

    it('a coded refusal of the own move with no position returns the board to the last server position (task 39.185)', async () => {
        const {opts} = mount();
        await flush();
        await emit('match_found', {...MATCH, pgn: '1. e4'});        // the server's position: black to move, version 2
        opts.gameIdRef.current = 5;
        refusedHere();
        for (const code of ['internal_error', 'db_busy']) {
            opts.setGame.mockClear();
            opts.playAudio.mockClear();
            opts.clearPremove.mockClear();
            opts.setDrawOfferStatus.mockClear();
            await emit('error', FAILED_MOVE(code));
            expect(shownMoves(opts)).toEqual(['e4']);
            expect(opts.setViewIndex).toHaveBeenLastCalledWith(-1);
            expect(opts.playAudio).toHaveBeenCalledWith('illegal');
            expect(opts.clearPremove).toHaveBeenCalled();
            expect(opts.setDrawOfferStatus).toHaveBeenCalledTimes(1);     // the refusal's own text
            expect(opts.stateVersionRef.current).toBe(2);                 // the next move goes from the same version
        }
    });

    it('a late refusal without a position never takes the board past a move the server confirmed (task 39.185)', async () => {
        const {opts} = mount();
        await flush();
        await emit('match_found', {...MATCH, pgn: '1. e4'});
        opts.gameIdRef.current = 5;
        await emit('move_made', {game_id: 5, state_version: 3, san: 'e5', pgn: '1. e4 e5'});
        refusedHere();
        await emit('error', FAILED_MOVE('internal_error'));
        expect(shownMoves(opts)).toEqual(['e4', 'e5']);
    });

    it("another tab's refused move, or a late refusal of a move already answered, leaves this tab's board alone (task 39.185)", async () => {
        const {opts} = mount();
        await flush();
        await emit('match_found', {...MATCH, pgn: '1. e4'});
        opts.gameIdRef.current = 5;
        for (const spy of [opts.setGame, opts.setViewIndex, opts.playAudio, opts.clearPremove]) spy.mockClear();
        await emit('error', FAILED_MOVE('internal_error'));               // wasRefused('c1') is false on this tab
        expect(opts.setGame).not.toHaveBeenCalled();
        expect(opts.playAudio).not.toHaveBeenCalledWith('illegal');
        expect(opts.clearPremove).not.toHaveBeenCalled();
        expect(opts.setViewIndex).not.toHaveBeenCalled();
    });

    it('a refusal without a position while a move of the game still waits for its answer leaves the board to that answer (task 39.185)', async () => {
        const {opts} = mount();
        await flush();
        await emit('match_found', {...MATCH, pgn: '1. e4'});
        opts.gameIdRef.current = 5;
        opts.setGame.mockClear();
        refusedHere();
        socket.hasUnansweredMove.mockImplementation((gameId: number) => gameId === 5);
        await emit('error', FAILED_MOVE('internal_error'));
        socket.hasUnansweredMove.mockImplementation(() => false);
        expect(opts.setGame).not.toHaveBeenCalled();
        expect(opts.playAudio).not.toHaveBeenCalledWith('illegal');
    });

    it('a refused move the server applied after all comes back with the next poll (task 39.185)', async () => {
        vi.useFakeTimers();
        let applied = false;
        stubFetch((url) => (url.includes('/my-active')
            ? {...MATCH, active: true, game_id: 5, ...(applied ? {state_version: 3, pgn: '1. e4 e5'} : {pgn: '1. e4'})}
            : undefined));
        const {opts} = mount({gameIdRef: {current: 5}});
        await emit('match_found', {...MATCH, pgn: '1. e4'});
        refusedHere();
        await emit('error', FAILED_MOVE('internal_error'));
        expect(shownMoves(opts)).toEqual(['e4']);
        applied = true;                         // the move went in; only its answer failed
        await act(async () => {
            await vi.advanceTimersByTimeAsync(1600);
        });
        expect(shownMoves(opts)).toEqual(['e4', 'e5']);
        expect(opts.stateVersionRef.current).toBe(3);
    });

    it('an expired lobby action undoes what it started and says so: the seek ends the search, a rematch offer stops waiting (task 39.71)', async () => {
        const {opts} = mount();
        await flush();
        await emit('action_expired', {event: 'action_expired', action: 'join_queue'});
        expect(opts.setIsSearching).toHaveBeenCalledWith(false);
        expect(opts.setDrawOfferStatus).toHaveBeenLastCalledWith({key: 'board.connection.actionExpired'});
        opts.setIsSearching.mockClear();
        await emit('action_expired', {event: 'action_expired', action: 'spectate_game'});
        expect(opts.setIsSearching).not.toHaveBeenCalled();
        // A rematch offer stops waiting; an accept of a challenge only says it - the search is left alone.
        await emit('action_expired', {event: 'action_expired', action: 'offer_rematch'});
        expect(opts.setRematchStatus).toHaveBeenLastCalledWith('none');
        await emit('action_expired', {event: 'action_expired', action: 'accept_challenge'});
        expect(opts.setIsSearching).not.toHaveBeenCalled();
        expect(opts.setDrawOfferStatus).toHaveBeenCalledTimes(4);
    });
});

describe('useGameSocket: server polling', () => {
    it('reconciledClock: only a drift over the threshold, and only from a fast answer (task 39.71, item 2)', () => {
        expect(reconciledClock(50000, 41000, 200)).toBe(41000);                          // a lost event: corrected
        expect(reconciledClock(41500, 41000, 200)).toBe(41500);                          // network delay: kept
        expect(reconciledClock(50000, 41000, CLOCK_RECONCILE_MS)).toBe(50000);           // the answer itself too old
        expect(reconciledClock(41000, 41000 + CLOCK_RECONCILE_MS + 1, 10)).toBe(41000 + CLOCK_RECONCILE_MS + 1);
    });

    it('a my-active answer of the shown position corrects a drifted clock; a move on its way or a finished game - no', async () => {
        vi.useFakeTimers();
        stubFetch((url) => (url.includes('/my-active')
            ? {...MATCH, active: true, game_id: 5, state_version: 3, white_time_ms: 41000, black_time_ms: 52000}
            : undefined));
        const {opts} = mount({gameIdRef: {current: 5}, stateVersionRef: {current: 3}});
        await act(async () => {
            await vi.advanceTimersByTimeAsync(1600);
        });
        const updater = (setter: any) => setter.mock.calls.at(-1)?.[0] as ((shown: number) => number) | undefined;
        expect(updater(opts.setWhiteTimeMs)?.(50000)).toBe(41000);
        expect(updater(opts.setBlackTimeMs)?.(52300)).toBe(52300);
        expect(opts.setGameId).not.toHaveBeenCalled();                    // the same game: not put on the board again

        opts.setWhiteTimeMs.mockClear();
        socket.hasUnansweredMove.mockImplementation((gameId: number) => gameId === 5);
        await act(async () => {
            await vi.advanceTimersByTimeAsync(1600);
        });
        expect(opts.setWhiteTimeMs).not.toHaveBeenCalled();
        socket.hasUnansweredMove.mockImplementation(() => false);
        opts.gameOverResultRef.current = '1-0';
        await act(async () => {
            await vi.advanceTimersByTimeAsync(IDLE_POLL_EVERY_MS + 100);
        });
        expect(opts.setWhiteTimeMs).not.toHaveBeenCalled();
    });

    it('a late my-active answer about the game the board has left does not put it back (task 39.29)', async () => {
        vi.useFakeTimers();
        let answer: (body: unknown) => void = () => undefined;
        vi.stubGlobal('fetch', vi.fn((url: string) => (String(url).includes('/my-active')
            ? new Promise((resolve) => {
                answer = (body) => resolve({ok: true, status: 200, json: async () => body} as Response);
            })
            : Promise.resolve({ok: true, status: 200, json: async () => []} as Response))));
        const gameIdRef = {current: 5 as number | null};
        const {opts} = mount({gameIdRef, gameOverResultRef: {current: '1-0'}});
        await flush();                       // asked while game 5 (finished) was on the board
        gameIdRef.current = 6;               // a rematch arrived meanwhile
        await act(async () => {
            answer({...MATCH, active: true, game_id: 5});
            await Promise.resolve();
            await Promise.resolve();
        });
        expect(opts.setGameId).not.toHaveBeenCalledWith(5);
    });

    it('a hung summary of a vanished game does not stop the polling (task 39.29, review)', async () => {
        vi.useFakeTimers();
        vi.spyOn(console, 'error').mockImplementation(() => undefined);
        const fetchMock = vi.fn((url: string, init?: RequestInit) => (String(url).includes('/summary')
            ? new Promise((_resolve, reject) => {
                init?.signal?.addEventListener('abort', () => reject(init.signal?.reason));
            })
            : Promise.resolve({ok: true, status: 200,
                json: async () => (String(url).includes('/my-active') ? {active: false} : [])} as Response)));
        vi.stubGlobal('fetch', fetchMock);
        mount({gameIdRef: {current: 5}});   // a game on the board the server no longer has: its summary is asked
        const asks = () => fetchMock.mock.calls.filter(([url]) => String(url).includes('/my-active')).length;
        await act(async () => {
            await vi.advanceTimersByTimeAsync(1600 + POLL_TIMEOUT_MS + 1600);
        });
        expect(fetchMock.mock.calls.some(([url]) => String(url).includes('/summary'))).toBe(true);
        expect(asks()).toBeGreaterThanOrEqual(3);   // polling went on after the hung summary was cut off
    });

    it('an answer to a poll begun before a bot game started is not applied (task 39.29, review)', async () => {
        let answer: (body: unknown) => void = () => undefined;
        vi.stubGlobal('fetch', vi.fn((url: string, init?: RequestInit) => (String(url).includes('/my-active')
            ? new Promise((resolve, reject) => {
                answer = (body) => resolve({ok: true, status: 200, json: async () => body} as Response);
                init?.signal?.addEventListener('abort', () => reject(init.signal?.reason));
            })
            : Promise.resolve({ok: true, status: 200, json: async () => []} as Response))));
        const opts = makeOptions();
        const view = renderHook(({bot}: {bot: string | null}) => useGameSocket(
            {...opts, activeBot: bot} as unknown as UseGameSocketOptions), {initialProps: {bot: null as string | null}});
        await flush();
        view.rerender({bot: 'philidor'});   // a bot game started while my-active was being asked
        await act(async () => {
            answer({...MATCH, active: true});
            await Promise.resolve();
            await Promise.resolve();
        });
        expect(opts.setGameId).not.toHaveBeenCalledWith(5);
    });

    it('one poll at a time: a hung request blocks no queue of others and is cut off (task 39.29)', async () => {
        vi.useFakeTimers();
        vi.spyOn(console, 'error').mockImplementation(() => undefined);
        const fetchMock = vi.fn((url: string, init?: RequestInit) => (String(url).includes('/my-active')
            ? new Promise((_resolve, reject) => {
                init?.signal?.addEventListener('abort', () => reject(init.signal?.reason));
            })
            : Promise.resolve({ok: true, status: 200, json: async () => []} as Response)));
        vi.stubGlobal('fetch', fetchMock);
        mount();
        const asks = () => fetchMock.mock.calls.filter(([url]) => String(url).includes('/my-active')).length;
        await act(async () => {
            await vi.advanceTimersByTimeAsync(POLL_TIMEOUT_MS - 100);   // three more 1.5 s ticks pass
        });
        expect(asks()).toBe(1);
        await act(async () => {
            await vi.advanceTimersByTimeAsync(1600);                    // cut off, the next tick asks again
        });
        expect(asks()).toBe(2);
    });

    it('one\'s own game in progress from the server is put on the board; a fresher version is caught up', async () => {
        const active = {...MATCH, active: true, state_version: 7};
        stubFetch((url) => (url.includes('/my-active') ? active : undefined));
        const {opts} = mount();
        await flush();
        await flush();
        expect(opts.setGameId).toHaveBeenCalledWith(5);

        opts.gameIdRef.current = 5;
        opts.stateVersionRef.current = 3;
        vi.useFakeTimers();
        const {opts: opts2} = mount({gameIdRef: {current: 5}, stateVersionRef: {current: 3}});
        await act(async () => {
            await vi.advanceTimersByTimeAsync(1600);
        });
        expect(opts2.stateVersionRef.current).toBe(7);
    });

    it('the active game disappeared: after two polls the result is taken by summary; an unfinished one — waits', async () => {
        vi.useFakeTimers();
        let summary: any = {status: 'IN_PROGRESS'};
        stubFetch((url) => (url.includes('/summary') ? summary : undefined));
        const {opts} = mount({gameIdRef: {current: 5}});
        await act(async () => {
            await vi.advanceTimersByTimeAsync(1600);
        });
        expect(opts.setGameOverResult).not.toHaveBeenCalled();
        summary = {status: 'COMPLETED', result: '1-0', termination: 'timeout'};
        await act(async () => {
            await vi.advanceTimersByTimeAsync(1600);
        });
        expect(opts.setGameOverResult).toHaveBeenCalledWith('1-0');
        expect(opts.setDrawOfferStatus).toHaveBeenCalled();
    });

    it('a cancelled game ends with the result "*"; a summary error is ignored', async () => {
        vi.useFakeTimers();
        let summaryReply: any = 'fail';
        stubFetch((url) => (url.includes('/summary') ? summaryReply : undefined));
        const {opts} = mount({gameIdRef: {current: 5}});
        await act(async () => {
            await vi.advanceTimersByTimeAsync(3200);
        });
        expect(opts.setGameOverResult).not.toHaveBeenCalled();
        summaryReply = {status: 'ABORTED'};
        await act(async () => {
            await vi.advanceTimersByTimeAsync(1600);
        });
        expect(opts.setGameOverResult).toHaveBeenCalledWith('*');
    });

    it('the lobby and Live lists are read when there is no own game; during a game the challenges are cleared', async () => {
        stubFetch((url) => {
            if (url.includes('matchmaking/queue')) return [QUEUE_ROW];
            if (url.endsWith('/live')) return [LIVE_ROW];
            return undefined;
        });
        const {result} = mount();
        await flush();
        await flush();
        expect(result.current.queuePlayers).toHaveLength(1);
        expect(result.current.liveGames).toHaveLength(1);
        const during = mount({gameIdRef: {current: 5}});
        await flush();
        expect(during.result.current.queuePlayers).toEqual([]);
    });

    it('a broken lobby or Live answer keeps the last lists instead of breaking the lobby (task 48.16)', async () => {
        vi.useFakeTimers();
        let broken = false;
        stubFetch((url) => {
            if (url.includes('matchmaking/queue')) return broken ? {detail: 'x'} : [QUEUE_ROW];
            if (url.endsWith('/live')) return broken ? [{game_id: 3}] : [LIVE_ROW];
            return undefined;
        });
        const {result} = mount();
        await flush();
        await flush();
        expect(result.current.queuePlayers).toEqual([QUEUE_ROW]);
        broken = true;
        await act(async () => {
            await vi.advanceTimersByTimeAsync(6000);
        });
        expect(result.current.queuePlayers).toEqual([QUEUE_ROW]);
        expect(result.current.liveGames).toEqual([LIVE_ROW]);
    });

    it('a network failure during polling is written to the console', async () => {
        vi.stubGlobal('fetch', vi.fn(async () => {
            throw new TypeError('offline');
        }));
        mount();
        await flush();
        await flush();
        expect(console.error).toHaveBeenCalled();
    });

    it('during a game with a bot my-active is not polled', async () => {
        const fetchMock = stubFetch();
        mount({activeBot: 'morphy' as any});
        await flush();
        await flush();
        expect(fetchMock.mock.calls.some(([url]) => String(url).includes('/my-active'))).toBe(false);
    });
});

describe('useGameSocket: player actions', () => {
    it('opponent search online: only the WebSocket queue, no HTTP request racing it (review 2, C-15)', async () => {
        const fetchMock = stubFetch();
        const {opts, result} = mount({spectatingGameId: 8});
        await flush();
        fetchMock.mockClear();
        await act(async () => result.current.startMatchmaking());
        expect(socket.send).toHaveBeenCalledWith('leave_spectate', {game_id: 8});
        expect(socket.send).toHaveBeenCalledWith('join_queue', {base_time_ms: 180000, increment_ms: 2000, rated: true});
        expect(opts.setIsSearching).toHaveBeenCalledWith(true);
        expect(fetchMock.mock.calls.some(([url]) => String(url).endsWith('/matchmaking/join'))).toBe(false);
    });

    it('opponent search without a connection: only HTTP, and a snapshot of the active game from the answer is applied', async () => {
        const fetchMock = stubFetch((url, init) => (url.endsWith('/matchmaking/join') && init?.method === 'POST' ? {...MATCH, active: true} : undefined));
        socket.isOnline.mockReturnValue(false);
        const {opts, result} = mount();
        await flush();
        await act(async () => result.current.startMatchmaking());
        expect(socket.send).not.toHaveBeenCalledWith('join_queue', expect.anything());
        expect(opts.setGameId).toHaveBeenCalledWith(5);
        expect(fetchMock.mock.calls.some(([url]) => String(url).endsWith('/matchmaking/join'))).toBe(true);
        socket.isOnline.mockReturnValue(true);
    });

    it("offline, the HTTP join's own refusal of the challenge ends the search with its text; a drain's leaves it on (39.132)", async () => {
        // The join endpoint answers a refusal of the join as 409 {detail: {code, params, message}} (src/api/profile.py).
        let refusal = 'invalid_time_control';
        vi.stubGlobal('fetch', vi.fn(async (url: string, init?: RequestInit) => {
            if (String(url).endsWith('/matchmaking/join') && init?.method === 'POST') {
                return {ok: false, status: 409, json: async () => ({detail: {code: refusal, params: {}, message: 'x'}})} as Response;
            }
            const body = String(url).includes('/my-active') ? {active: false} : String(url).includes('matchmaking/queue') ? [] : {};
            return {ok: true, status: 200, json: async () => body} as Response;
        }));
        socket.isOnline.mockReturnValue(false);
        const {opts, result} = mount();
        await flush();
        await act(async () => result.current.startMatchmaking());
        expect(opts.setIsSearching).toHaveBeenLastCalledWith(false);
        expect(opts.setDrawOfferStatus).toHaveBeenLastCalledWith(expect.objectContaining({key: 'serverErrors.invalid_time_control'}));

        refusal = 'server_draining';                           // the socket's reconnect joins again after the drain
        await act(async () => result.current.startMatchmaking());
        expect(opts.setIsSearching).toHaveBeenLastCalledWith(true);
        socket.isOnline.mockReturnValue(true);
    });

    it('a search without minutes of increment and a casual one; offline, an HTTP failure is ignored', async () => {
        const {opts, result} = mount({effectiveIncSeconds: 0, ratedChoice: false});
        await flush();
        await act(async () => result.current.startMatchmaking());
        expect(socket.send).toHaveBeenCalledWith('join_queue', {base_time_ms: 180000, increment_ms: 0, rated: false});
        socket.isOnline.mockReturnValue(false);
        vi.stubGlobal('fetch', vi.fn(async () => {
            throw new TypeError('offline');
        }));
        await act(async () => result.current.startMatchmaking());
        expect(opts.setIsSearching).toHaveBeenCalledWith(true);
        socket.isOnline.mockReturnValue(true);
    });

    it('cancelling the search: WebSocket and HTTP leave', async () => {
        const fetchMock = stubFetch();
        const {opts, result} = mount();
        await flush();
        await act(async () => result.current.cancelMatchmaking());
        expect(socket.send).toHaveBeenCalledWith('leave_queue', {});
        expect(opts.setIsSearching).toHaveBeenCalledWith(false);
        expect(fetchMock.mock.calls.some(([url]) => String(url).endsWith('/matchmaking/leave'))).toBe(true);
    });

    it('a queue join the socket delivered (queue_joined) is not repeated over HTTP; an unanswered one is, once', async () => {
        vi.useFakeTimers();
        const fetchMock = stubFetch();
        const {result} = mount();
        await act(async () => {
            await vi.advanceTimersByTimeAsync(0);
        });
        fetchMock.mockClear();
        await act(async () => result.current.startMatchmaking());
        await emit('queue_joined', {});
        await act(async () => {
            await vi.advanceTimersByTimeAsync(6000);
        });
        expect(fetchMock.mock.calls.some(([url]) => String(url).endsWith('/matchmaking/join'))).toBe(false);

        await act(async () => result.current.startMatchmaking());  // no answer this time: a half-open socket
        await act(async () => {
            await vi.advanceTimersByTimeAsync(6000);
        });
        expect(fetchMock.mock.calls.filter(([url]) => String(url).endsWith('/matchmaking/join'))).toHaveLength(1);
        vi.useRealTimers();
    });

    it('a search the server refused is not joined again over HTTP by the socket fallback (48.13 step 96)', async () => {
        // The refusal ends the search at once for the fallback too: it used to read a ref that only followed the screen
        // after a render, and put the player back in the queue the server had just refused.
        vi.useFakeTimers();
        const fetchMock = stubFetch();
        const {result} = mount();
        await act(async () => {
            await vi.advanceTimersByTimeAsync(0);
        });
        fetchMock.mockClear();
        await act(async () => result.current.startMatchmaking());
        await emit('error', {event: 'error', code: 'invalid_time_control', params: {}, message: 'Invalid time control'});
        await act(async () => {
            await vi.advanceTimersByTimeAsync(6000);
        });
        expect(fetchMock.mock.calls.some(([url]) => String(url).endsWith('/matchmaking/join'))).toBe(false);
        vi.useRealTimers();
    });

    // An update's handover (39.129) pauses new games for a few seconds while the old API stops; the player's socket comes back
    // on the new API and puts the challenge back (connected) during that pause. The refusal used to end the search. It is
    // sent exactly so (websockets.ActionContext.error): no action, no game - every tab of the player gets it.
    const SEARCH_TERMS = {base_time_ms: 180000, increment_ms: 2000, rated: true};
    const DRAINING = {event: 'error', code: 'server_draining', params: {},
        message: 'The server is restarting - new games start again shortly'};
    const joinsSent = () => socket.send.mock.calls.filter(([action]) => action === 'join_queue').length;
    const searchHeldInQueue = async (result: {current: ReturnType<typeof useGameSocket>}) => {
        await act(async () => {
            await vi.advanceTimersByTimeAsync(0);
        });
        await act(async () => result.current.startMatchmaking());
        await emit('queue_joined', {});
        socket.send.mockClear();
    };

    const joinedTerms = () => {
        const join = socket.send.mock.calls.find(([action]: [string]) => action === 'join_queue');
        return join?.[1] as {base_time_ms: number; increment_ms: number; rated: boolean};
    };

    it('the server withdrawing this rated search (the fair-play flag) ends it like a cancel; other terms stay (39.189)', async () => {
        vi.useFakeTimers();
        stubFetch();
        const {opts, result} = mount();
        await act(async () => {
            await vi.advanceTimersByTimeAsync(0);
        });
        await act(async () => result.current.startMatchmaking());
        await emit('queue_joined', {});
        const terms = joinedTerms();
        expect(terms.rated).toBe(true);
        opts.setIsSearching.mockClear();
        await emit('challenge_withdrawn', {rated: true, base_time_ms: terms.base_time_ms + 60_000,
            increment_ms: terms.increment_ms});                // a challenge on other terms: not this search
        expect(opts.setIsSearching).not.toHaveBeenCalledWith(false);
        socket.send.mockClear();
        await emit('challenge_withdrawn', {rated: true, base_time_ms: terms.base_time_ms, increment_ms: terms.increment_ms});
        expect(opts.setIsSearching).toHaveBeenCalledWith(false);
        // The join was answered: the server holds nothing more to leave.
        expect(socket.send).not.toHaveBeenCalledWith('leave_queue', expect.anything());
        // A lobby poll that still lists the withdrawn challenge does not bring the search back, and nothing re-joins.
        opts.setIsSearching.mockClear();
        socket.send.mockClear();
        act(() => result.current.resumeSearch({...terms}));
        await emit('connected', {});
        expect(opts.setIsSearching).not.toHaveBeenCalledWith(true);
        expect(socket.send).not.toHaveBeenCalledWith('join_queue', expect.anything());
        vi.useRealTimers();
    });

    it('a withdrawal while this tab\'s join is still on its way also leaves the challenge that join will publish (39.189)', async () => {
        vi.useFakeTimers();
        stubFetch();
        const {opts, result} = mount();
        await act(async () => {
            await vi.advanceTimersByTimeAsync(0);
        });
        await act(async () => result.current.startMatchmaking());   // no queue_joined: the join is on its way
        const terms = joinedTerms();
        socket.send.mockClear();
        await emit('challenge_withdrawn', {rated: true, base_time_ms: terms.base_time_ms, increment_ms: terms.increment_ms});
        expect(opts.setIsSearching).toHaveBeenCalledWith(false);
        expect(socket.send).toHaveBeenCalledWith('leave_queue', {});
        vi.useRealTimers();
    });

    it('a casual search on the same terms is not the withdrawn rated challenge: it stays (39.189)', async () => {
        vi.useFakeTimers();
        stubFetch();
        const {opts, result} = mount({ratedChoice: false});
        await act(async () => {
            await vi.advanceTimersByTimeAsync(0);
        });
        await act(async () => result.current.startMatchmaking());
        await emit('queue_joined', {});
        const terms = joinedTerms();
        expect(terms.rated).toBe(false);
        opts.setIsSearching.mockClear();
        await emit('challenge_withdrawn', {rated: true, base_time_ms: terms.base_time_ms, increment_ms: terms.increment_ms});
        expect(opts.setIsSearching).not.toHaveBeenCalledWith(false);
        vi.useRealTimers();
    });

    it("a search-ending refusal of another request leaves a held search on; the refusal of this tab's join ends it (39.132)", async () => {
        vi.useFakeTimers();
        stubFetch();
        const {opts, result} = mount();
        await searchHeldInQueue(result);                       // this tab's challenge waits in the lobby
        opts.setIsSearching.mockClear();
        // Another tab's join refused, an invitation refused, an accept refused for the rating range: the shape
        // ActionContext.error sends to every tab of the player, with no action named.
        for (const code of ['invalid_time_control', 'self_in_game', 'rating_out_of_range']) {
            await emit('error', {event: 'error', code, params: {}, message: 'x'});
        }
        expect(opts.setIsSearching).not.toHaveBeenCalledWith(false);
        expect(socket.send).not.toHaveBeenCalledWith('leave_queue', expect.anything());
        expect(opts.setDrawOfferStatus).toHaveBeenLastCalledWith(expect.objectContaining({key: 'serverErrors.rating_out_of_range'}));

        await emit('connected', {});                           // a reconnect joins again: now this tab's join waits
        expect(joinsSent()).toBe(1);
        await emit('error', {event: 'error', code: 'rating_out_of_range', params: {}, message: 'x'});
        expect(opts.setIsSearching).not.toHaveBeenCalledWith(false);   // an accept's refusal, still not the join's
        await emit('error', {event: 'error', code: 'invalid_time_control', params: {}, message: 'x'});
        expect(opts.setIsSearching).toHaveBeenCalledWith(false);
        vi.useRealTimers();
    });

    it('a search outlasts an update: refused for the drain it stays on and joins again when the drain ends (39.130)', async () => {
        vi.useFakeTimers();
        stubFetch();
        const {opts, result} = mount();
        await searchHeldInQueue(result);
        opts.setIsSearching.mockClear();
        await emit('connected', {});                           // the socket is back, on the new API
        expect(socket.send).toHaveBeenCalledWith('join_queue', SEARCH_TERMS);
        await emit('error', DRAINING);
        expect(opts.setIsSearching).not.toHaveBeenCalledWith(false);
        expect(opts.setDrawOfferStatus).toHaveBeenLastCalledWith(expect.objectContaining({key: 'serverErrors.server_draining'}));
        socket.send.mockClear();
        await emit('server_drain_ended', {event: 'server_drain_ended'});
        expect(socket.send).toHaveBeenCalledWith('join_queue', SEARCH_TERMS);
        expect(joinsSent()).toBe(1);
        await emit('queue_joined', {});
        await act(async () => {
            await vi.advanceTimersByTimeAsync(60_000);         // the queue took it: nothing is repeated
        });
        expect(joinsSent()).toBe(1);
        expect(opts.setIsSearching).not.toHaveBeenCalledWith(false);
        vi.useRealTimers();
    });

    it('Play pressed during the pause: the search waits and its join is repeated 2 s later (39.130)', async () => {
        vi.useFakeTimers();
        stubFetch();
        const {opts, result} = mount();
        await act(async () => {
            await vi.advanceTimersByTimeAsync(0);
        });
        await act(async () => result.current.startMatchmaking());
        expect(joinsSent()).toBe(1);
        await emit('error', DRAINING);                         // the answer to that very join
        expect(opts.setIsSearching).not.toHaveBeenCalledWith(false);
        await act(async () => {
            await vi.advanceTimersByTimeAsync(DRAIN_REJOIN_MS);
        });
        expect(joinsSent()).toBe(2);
        vi.useRealTimers();
    });

    it('the end of the drain heard before the refusal: the join is repeated 2 s after the refusal (39.130)', async () => {
        vi.useFakeTimers();
        stubFetch();
        const {result} = mount();
        await searchHeldInQueue(result);
        await emit('connected', {});
        await emit('server_drain_ended', {event: 'server_drain_ended'});   // the broadcast overtook the join's answer
        await emit('error', DRAINING);
        expect(joinsSent()).toBe(1);                           // the reconnect's own
        await act(async () => {
            await vi.advanceTimersByTimeAsync(DRAIN_REJOIN_MS);
        });
        expect(joinsSent()).toBe(2);
        vi.useRealTimers();
    });

    it('a drain whose end never arrives: the join is repeated every 2 s for a minute, then the search ends like a cancel (39.130)', async () => {
        vi.useFakeTimers();
        stubFetch();
        const {opts, result} = mount();
        await searchHeldInQueue(result);
        opts.setIsSearching.mockClear();
        await emit('connected', {});
        socket.send.mockClear();
        await emit('error', DRAINING);
        await act(async () => {
            await vi.advanceTimersByTimeAsync(DRAIN_REJOIN_MS - 1);
        });
        expect(joinsSent()).toBe(0);
        await act(async () => {
            await vi.advanceTimersByTimeAsync(1);
        });
        expect(joinsSent()).toBe(1);                           // the end was missed (a socket that came back after it)
        for (let refusal = 2; refusal <= DRAIN_PATIENCE; refusal++) {
            await emit('error', DRAINING);
            await act(async () => {
                await vi.advanceTimersByTimeAsync(DRAIN_REJOIN_MS);
            });
        }
        expect(joinsSent()).toBe(DRAIN_PATIENCE);
        expect(opts.setIsSearching).not.toHaveBeenCalledWith(false);
        await emit('error', DRAINING);                         // longer than an update drains: the whole site is stopping
        expect(opts.setIsSearching).toHaveBeenCalledWith(false);
        expect(socket.send).toHaveBeenCalledWith('leave_queue', {});
        await act(async () => {
            await vi.advanceTimersByTimeAsync(10 * DRAIN_REJOIN_MS);
        });
        expect(joinsSent()).toBe(DRAIN_PATIENCE);
        vi.useRealTimers();
    });

    it('a drain refusal of something else leaves a held search alone, in this tab and in another (39.130)', async () => {
        // The search is in the queue (no join waits for an answer) and the player accepts a challenge, or another tab
        // joins: the drain refusal of that reaches this tab too and must neither pause nor end its search.
        vi.useFakeTimers();
        stubFetch();
        const {opts, result} = mount();
        await searchHeldInQueue(result);
        opts.setIsSearching.mockClear();
        await emit('error', DRAINING);
        await emit('server_drain_ended', {event: 'server_drain_ended'});
        await act(async () => {
            await vi.advanceTimersByTimeAsync(10 * DRAIN_REJOIN_MS);
        });
        expect(joinsSent()).toBe(0);
        expect(opts.setIsSearching).not.toHaveBeenCalledWith(false);
        expect(opts.setDrawOfferStatus).toHaveBeenLastCalledWith(expect.objectContaining({key: 'serverErrors.server_draining'}));

        // This tab's join is refused and its repeat is due; another tab's drain refusal a second later is not this
        // tab's answer and does not put the repeat off.
        await emit('connected', {});
        await emit('error', DRAINING);
        socket.send.mockClear();
        await act(async () => {
            await vi.advanceTimersByTimeAsync(DRAIN_REJOIN_MS / 2);
        });
        await emit('error', DRAINING);
        await act(async () => {
            await vi.advanceTimersByTimeAsync(DRAIN_REJOIN_MS / 2);
        });
        expect(joinsSent()).toBe(1);
        vi.useRealTimers();
    });

    it('a search the queue holds is not joined again: neither by a pending repeat nor by the end of a drain (39.130)', async () => {
        vi.useFakeTimers();
        stubFetch();
        const {result} = mount();
        await searchHeldInQueue(result);
        await emit('server_drain_ended', {event: 'server_drain_ended'});   // a search that was never refused
        expect(joinsSent()).toBe(0);
        await emit('connected', {});
        await emit('error', DRAINING);                         // a repeat is due in 2 s...
        await emit('connected', {});                           // ...but another reconnect's join lands after the drain
        await emit('queue_joined', {});
        await act(async () => {
            await vi.advanceTimersByTimeAsync(5 * DRAIN_REJOIN_MS);
        });
        await emit('server_drain_ended', {event: 'server_drain_ended'});
        expect(joinsSent()).toBe(2);                           // only the two reconnects'
        vi.useRealTimers();
    });

    it('a search cancelled or matched during the pause is not joined again (39.130)', async () => {
        vi.useFakeTimers();
        stubFetch();
        const {result} = mount();
        await act(async () => {
            await vi.advanceTimersByTimeAsync(0);
        });
        await act(async () => result.current.startMatchmaking());   // its join waits for an answer
        await emit('error', DRAINING);
        await act(async () => result.current.cancelMatchmaking());
        socket.send.mockClear();
        await emit('server_drain_ended', {event: 'server_drain_ended'});
        await act(async () => {
            await vi.advanceTimersByTimeAsync(5 * DRAIN_REJOIN_MS);
        });
        expect(joinsSent()).toBe(0);

        await act(async () => result.current.startMatchmaking());
        await emit('error', DRAINING);
        await emit('match_found', MATCH);                      // a challenge accepted on the old API just before it stopped
        socket.send.mockClear();
        await emit('server_drain_ended', {event: 'server_drain_ended'});
        await act(async () => {
            await vi.advanceTimersByTimeAsync(5 * DRAIN_REJOIN_MS);
        });
        expect(joinsSent()).toBe(0);
        vi.useRealTimers();
    });

    it('the HTTP fallback of a cancelled search never joins with its terms over a newer search (task 39.123)', async () => {
        // Cold audit 22.12: search A went into a socket that looked open but was dead; the player cancelled, the socket was
        // seen offline, and search B with other terms went over HTTP. A's fallback timer still fired, found a search on with
        // no socket answer and joined with A's terms - the server keeps one entry per player, so B was replaced.
        vi.useFakeTimers();
        const fetchMock = stubFetch();
        const {opts, result, rerender} = mount();
        await act(async () => {
            await vi.advanceTimersByTimeAsync(0);
        });
        fetchMock.mockClear();
        await act(async () => result.current.startMatchmaking());  // A: 3+2 rated, into a half-open socket
        await act(async () => result.current.cancelMatchmaking());
        socket.isOnline.mockReturnValue(false);
        opts.effectiveIncSeconds = 0;
        opts.ratedChoice = false;
        rerender();
        await act(async () => result.current.startMatchmaking());  // B: 3+0 casual, over HTTP
        await act(async () => {
            await vi.advanceTimersByTimeAsync(6000);
        });
        const joins = fetchMock.mock.calls.filter(([url]) => String(url).endsWith('/matchmaking/join'));
        expect(joins.map(([, init]) => JSON.parse(String((init as RequestInit).body))))
            .toEqual([{base_time_ms: 180000, increment_ms: 0, rated: false}]);
        socket.isOnline.mockReturnValue(true);
        vi.useRealTimers();
    });

    it('accepting a challenge offline: HTTP; an answer with a snapshot puts the game, an HTTP failure is written to the console', async () => {
        stubFetch((url) => (url.includes('/matchmaking/accept-ticket/') ? {...MATCH} : undefined));
        socket.isOnline.mockReturnValue(false);
        const {opts, result} = mount();
        await flush();
        await act(async () => result.current.acceptChallenge('t9'));
        expect(socket.send).not.toHaveBeenCalledWith('accept_challenge', expect.anything());
        expect(opts.setGameId).toHaveBeenCalledWith(5);

        vi.stubGlobal('fetch', vi.fn(async () => {
            throw new TypeError('offline');
        }));
        await act(async () => result.current.acceptChallenge('t9'));
        expect(console.error).toHaveBeenCalled();
        socket.isOnline.mockReturnValue(true);
    });

    it('accepting a challenge after a finished game: a lost WebSocket message falls back to HTTP (task 39.100)', async () => {
        // gameIdRef keeps the finished game's id: the fallback used to ask "no game?" and so never ran after any game,
        // while the half-open socket watchdog is off (setLiveGame(false)) - "Accept" was lost on a dead socket.
        vi.useFakeTimers();
        const fetchMock = stubFetch();
        const {opts, result} = mount({gameIdRef: {current: 5}, gameOverResultRef: {current: '1-0'}});
        await flush();
        await act(async () => result.current.acceptChallenge('t9'));
        expect(socket.send).toHaveBeenCalledWith('accept_challenge', {ticket: 't9'});
        fetchMock.mockClear();
        await act(async () => {
            await vi.advanceTimersByTimeAsync(5100);                     // SOCKET_FALLBACK_MS: no match_found came
        });
        expect(fetchMock.mock.calls.some(([url]) => String(url).includes('/matchmaking/accept-ticket/t9'))).toBe(true);

        fetchMock.mockClear();                                         // the new game did start: no HTTP repeat
        await act(async () => result.current.acceptChallenge('t9'));
        opts.gameIdRef.current = 6;
        opts.gameOverResultRef.current = null;
        await act(async () => {
            await vi.advanceTimersByTimeAsync(5100);
        });
        expect(fetchMock.mock.calls.some(([url]) => String(url).includes('/matchmaking/accept-ticket/'))).toBe(false);
    });

    it('the HTTP fallback of an accept never acts after the player moved on: another accept or an own search (task 39.128)', async () => {
        // Found with 39.123: the accept of X went into a half-open socket; the socket was seen offline, and within
        // SOCKET_FALLBACK_MS the player accepted Y over HTTP (Y was gone) or started a search of their own. X's timer
        // asked only "no game yet?" and accepted X over HTTP - an action the player had left behind.
        vi.useFakeTimers();
        const fetchMock = stubFetch();
        const {result} = mount();
        await act(async () => {
            await vi.advanceTimersByTimeAsync(0);
        });
        const accepts = (id: number) => fetchMock.mock.calls.filter(([url]) => String(url).includes(`/matchmaking/accept-ticket/t${id}`));

        await act(async () => result.current.acceptChallenge('t9'));    // X, into a half-open socket
        socket.isOnline.mockReturnValue(false);
        await act(async () => result.current.acceptChallenge('t10'));   // Y over HTTP: gone, the answer has no game
        await act(async () => {
            await vi.advanceTimersByTimeAsync(6000);
        });
        expect(accepts(9)).toHaveLength(0);
        expect(accepts(10)).toHaveLength(1);

        socket.isOnline.mockReturnValue(true);
        await act(async () => result.current.acceptChallenge('t9'));    // X again, into a half-open socket
        socket.isOnline.mockReturnValue(false);
        await act(async () => result.current.startMatchmaking());    // a search of one's own, over HTTP
        await act(async () => {
            await vi.advanceTimersByTimeAsync(6000);
        });
        expect(accepts(9)).toHaveLength(0);
    });

    it('an accept is left behind by an invitation, a watched game or a bot game too (review of 39.128)', async () => {
        vi.useFakeTimers();
        const fetchMock = stubFetch();
        const {opts, result, rerender} = mount();
        await act(async () => {
            await vi.advanceTimersByTimeAsync(0);
        });
        const acceptsOfX = () => fetchMock.mock.calls.filter(([url]) => String(url).includes('/matchmaking/accept-ticket/t9'));
        const acceptX = () => act(async () => result.current.acceptChallenge('t9'));  // into a half-open socket
        const waitPastTheFallback = () => act(async () => {
            await vi.advanceTimersByTimeAsync(6000);
        });

        await acceptX();
        opts.inviteCode = 'INVITE42';                                  // the player opens an invitation link
        rerender();
        await waitPastTheFallback();
        expect(socket.send).toHaveBeenCalledWith('accept_invite', {code: 'INVITE42'});
        expect(acceptsOfX(), 'an invitation').toHaveLength(0);

        await acceptX();
        await act(async () => result.current.handleSpectateGame(7));  // the player starts watching a game
        await waitPastTheFallback();
        expect(acceptsOfX(), 'a watched game').toHaveLength(0);

        await acceptX();
        opts.activeBot = 'capablanca';                                // the player starts a bot game
        rerender();
        await waitPastTheFallback();
        expect(acceptsOfX(), 'a bot game').toHaveLength(0);
    });

    it('accepting a challenge online sends only the WebSocket message (review 2, C-15)', async () => {
        const fetchMock = stubFetch();
        const {result} = mount();
        await flush();
        fetchMock.mockClear();
        await act(async () => result.current.acceptChallenge('t9'));
        expect(socket.send).toHaveBeenCalledWith('accept_challenge', {ticket: 't9'});
        expect(fetchMock).not.toHaveBeenCalled();
    });

    it('a late or repeated move event never takes the board back (review 2, C-15)', async () => {
        const {opts} = mount({gameId: 5});
        await flush();
        await emit('match_found', {...MATCH, state_version: 3});
        await emit('move_made', {game_id: 5, state_version: 4, fen: AFTER_E4, white_time_ms: 1000, black_time_ms: 1000});
        opts.setWhiteTimeMs?.mockClear?.();
        await emit('move_made', {game_id: 5, state_version: 4, fen: START_FEN, white_time_ms: 9, black_time_ms: 9});
        expect(opts.setWhiteTimeMs).not.toHaveBeenCalledWith(9);
    });

    it('a draw offer, accepting and declining, a rematch, berserk, spectating', async () => {
        const {opts, result} = mount({gameId: 5});
        await flush();
        act(() => result.current.handleOfferDraw());
        expect(socket.send).toHaveBeenCalledWith('offer_draw', {game_id: 5});
        act(() => result.current.acceptDraw());
        act(() => result.current.declineDraw());
        act(() => result.current.handleAcceptRematch());
        act(() => result.current.handleDeclineRematch());
        act(() => result.current.handleBerserk());
        act(() => result.current.handleSpectateGame(12));
        for (const [action, payload] of [['accept_draw', {game_id: 5}], ['decline_draw', {game_id: 5}],
            ['accept_rematch', {game_id: 5}], ['decline_rematch', {game_id: 5}], ['berserk', {game_id: 5}],
            ['spectate_game', {game_id: 12}]] as const) {
            expect(socket.send).toHaveBeenCalledWith(action, payload);
        }
        expect(opts.setRematchStatus).toHaveBeenCalledWith('none');
    });

    it('without a game or after the result the actions send nothing', async () => {
        const {result} = mount({gameId: null});
        await flush();
        act(() => {
            result.current.handleOfferDraw();
            result.current.acceptDraw();
            result.current.declineDraw();
            result.current.handleAcceptRematch();
            result.current.handleDeclineRematch();
            result.current.handleBerserk();
            result.current.handleCopyInviteLink();
        });
        expect(socket.send).not.toHaveBeenCalled();
        const over = mount({gameId: 5, gameOverResult: '1-0'});
        act(() => {
            over.result.current.handleOfferDraw();
            over.result.current.handleBerserk();
        });
        expect(socket.send).not.toHaveBeenCalled();
    });

    it('an invitation link: ordinary, Fischer and with a handicap', async () => {
        const {result} = mount();
        await flush();
        act(() => result.current.handleCreatePrivateInvite());
        expect(socket.send).toHaveBeenLastCalledWith('create_invite', {
            base_time_ms: 180000, increment_ms: 2000, color_pref: 'random', rated: true,
        });
        const fischer = mount({inviteVariant: 'chess960'});
        act(() => fischer.result.current.handleCreatePrivateInvite());
        expect(socket.send).toHaveBeenLastCalledWith('create_invite', expect.objectContaining({variant: 'chess960'}));
        const odds = mount({inviteOdds: {kind: 'time', ratio: 2} as any});
        act(() => odds.result.current.handleCreatePrivateInvite());
        expect(socket.send).toHaveBeenCalledTimes(3);
    });

    it('chat: text and a quick phrase go to the active game; empty text is not sent', async () => {
        const {result} = mount({gameId: null, spectatingGameId: 8});
        await flush();
        act(() => result.current.handleSendChatMessage());
        expect(socket.send).not.toHaveBeenCalled();
        act(() => result.current.setChatInput('  hello '));
        act(() => result.current.handleSendChatMessage());
        expect(socket.send).toHaveBeenCalledWith('chat_message', {game_id: 8, text: 'hello'});
        expect(result.current.chatInput).toBe('');
        act(() => result.current.handleSendChatPreset('gg' as any));
        expect(socket.send).toHaveBeenLastCalledWith('chat_message', {game_id: 8, preset: 'gg'});
        const idle = mount();
        act(() => idle.result.current.handleSendChatPreset('gg' as any));
        expect(socket.send).toHaveBeenCalledTimes(2);
    });
});

describe('useGameSocket: invitation by address', () => {
    it('after 450 ms it accepts the invitation and removes the code from the address; without a login — no', async () => {
        vi.useFakeTimers();
        const {opts} = mount({inviteCode: 'xyz'});
        await act(async () => {
            await vi.advanceTimersByTimeAsync(500);
        });
        expect(socket.send).toHaveBeenCalledWith('accept_invite', {code: 'xyz'});
        expect(opts.navigate).toHaveBeenCalledWith('/', {replace: true});
        socket.send.mockClear();
        setToken(null);
        mount({inviteCode: 'xyz'});
        await act(async () => {
            await vi.advanceTimersByTimeAsync(500);
        });
        expect(socket.send).not.toHaveBeenCalled();
    });
});

describe('useGameSocket: the opponent left (task 41.4)', () => {
    it('opponent_disconnected of one\'s own game opens the panel data, a return or the result closes it', async () => {
        const {opts, result} = mount({gameId: 5, gameIdRef: {current: 5}} as Partial<UseGameSocketOptions>);
        await flush();
        await emit('opponent_disconnected', {game_id: 6, claim_after_ms: 30000, max_wait_ms: 180000});
        expect(result.current.opponentGone).toBeNull();  // another game
        await emit('opponent_disconnected', {game_id: 5, claim_after_ms: 30000, max_wait_ms: 180000});
        expect(result.current.opponentGone).toMatchObject({gameId: 5, claimAfterMs: 30000, maxWaitMs: 180000});
        await emit('opponent_reconnected', {game_id: 5});
        expect(result.current.opponentGone).toBeNull();
        await emit('opponent_disconnected', {game_id: 5, claim_after_ms: 60000, max_wait_ms: 180000});
        await emit('game_over', {game_id: 5, result: '1-0', reason: 'abandoned'});
        expect(result.current.opponentGone).toBeNull();
        expect(opts.setGameOverResult).toHaveBeenCalled();
    });

    it('a reconnect snapshot of a game whose opponent is gone brings the panel back; a plain one clears it', async () => {
        const {result} = mount({gameId: 5, gameIdRef: {current: 5}} as Partial<UseGameSocketOptions>);
        await flush();
        const before = performance.now();                              // the monotonic clock (task 39.100)
        vi.spyOn(Date, 'now').mockReturnValue(Date.now() + 3_600_000);  // a device clock an hour ahead changes nothing
        await emit('match_found', {...MATCH, opponent_gone_ms: 40000, claim_after_ms: 30000, max_wait_ms: 140000});
        expect(result.current.opponentGone).toMatchObject({gameId: 5, claimAfterMs: 30000, maxWaitMs: 180000});
        expect(result.current.opponentGone!.since).toBeLessThanOrEqual(before - 40000 + 50);
        await emit('match_found', MATCH);
        expect(result.current.opponentGone).toBeNull();
    });

    it('a claim goes to the server with the game and the choice', async () => {
        const {result} = mount({gameId: 5, gameIdRef: {current: 5}} as Partial<UseGameSocketOptions>);
        await flush();
        act(() => result.current.claimAbandoned('draw'));
        expect(socket.send).toHaveBeenCalledWith('claim_abandoned', {game_id: 5, claim: 'draw'});
    });
});

describe('useGameSocket: errors and acks name their game (task 51.3)', () => {
    // The shapes the server sends to every tab of the player (src/api/websockets.py).
    const refusedMove = (gameId: number, version: number) => ({event: 'error', game_id: gameId, reason: 'version_mismatch',
        message: 'version_mismatch', fen: START_FEN, pgn: '', state_version: version});
    const ack = (gameId: number, version: number) => ({event: 'move_ack', game_id: gameId, command_id: 'c1',
        fen: AFTER_E4, pgn: '1. e4', state_version: version});

    it('two tabs: a refused move of the game in one tab never touches the bot game or the watched game in the others', async () => {
        // Tab 1 plays game 5 at version 4, tab 2 plays a bot (no game id), tab 3 watches game 8; the refusal reaches all.
        const playing = mount({gameId: 5, gameIdRef: {current: 5}, stateVersionRef: {current: 4}});
        const botTab = mount({activeBot: 'bot-a' as any});
        const watching = mount({spectatingGameId: 8});
        await flush();
        await emit('error', refusedMove(5, 4));
        expect(playing.opts.setGame).toHaveBeenCalledTimes(1);           // the move it showed is taken back
        expect(playing.opts.playAudio).toHaveBeenCalledWith('illegal');
        for (const other of [botTab, watching]) {
            expect(other.opts.setGame).not.toHaveBeenCalled();
            expect(other.opts.clearPremove).not.toHaveBeenCalled();
            expect(other.opts.playAudio).not.toHaveBeenCalledWith('illegal');
            expect(other.opts.stateVersionRef.current).toBe(0);
        }
    });

    it('a refusal naming another game leaves the board, sound and status alone', async () => {
        const {opts} = mount({gameId: 5, gameIdRef: {current: 5}, stateVersionRef: {current: 4}});
        await flush();
        await emit('error', refusedMove(6, 9));                                         // the player's other game
        await emit('error', {event: 'error', code: 'chat_closed', params: {}, message: 'x', game_id: 6});
        expect(opts.setGame).not.toHaveBeenCalled();
        expect(opts.setDrawOfferStatus).not.toHaveBeenCalled();
        expect(opts.playAudio).not.toHaveBeenCalled();
        expect(opts.stateVersionRef.current).toBe(4);
        await emit('error', {event: 'error', code: 'claim_too_early', params: {}, message: 'x', game_id: 5});
        expect(opts.setDrawOfferStatus).toHaveBeenCalledTimes(1);                      // one's own game: shown
    });

    it('a late refusal older than the board never takes it back; one without a position keeps the version', async () => {
        const {opts} = mount({gameId: 5, gameIdRef: {current: 5}, stateVersionRef: {current: 6}});
        await flush();
        await emit('error', refusedMove(5, 4));                 // answered before two moves the board already shows
        expect(opts.setGame).not.toHaveBeenCalled();
        expect(opts.stateVersionRef.current).toBe(6);
        // game_inactive: no position, no version (it used to come as state_version null and reset the version to 0).
        await emit('error', {event: 'error', game_id: 5, reason: 'game_inactive', message: 'game_inactive'});
        expect(opts.stateVersionRef.current).toBe(6);
        expect(opts.setGame).not.toHaveBeenCalled();
    });

    it('a spectator never takes a refused move onto the watched board', async () => {
        const {opts} = mount({gameId: null, gameIdRef: {current: null}, spectatingGameId: 8});
        await flush();
        await emit('error', refusedMove(8, 3));
        expect(opts.setGame).not.toHaveBeenCalled();
    });

    it('move_ack: a newer position of one\'s own game is caught up at once; a stale or foreign one is ignored', async () => {
        const {opts} = mount({gameId: 5, gameIdRef: {current: 5}, stateVersionRef: {current: 2}});
        const botTab = mount({activeBot: 'bot-a' as any});
        await flush();
        await emit('move_ack', ack(5, 3));
        expect(opts.setGame).toHaveBeenCalledTimes(1);           // the pieces are shown at once
        expect(botTab.opts.setGame).not.toHaveBeenCalled();
        await emit('move_ack', ack(5, 1));                       // older
        await emit('move_ack', ack(9, 7));                       // another game
        expect(opts.setGame).toHaveBeenCalledTimes(1);
        expect(opts.playAudio).not.toHaveBeenCalled();           // the move already sounded when it was made
    });

    it('move_ack does not advance the version: the move_made of that version still brings clocks, sound and the result', async () => {
        // Review of #863: the ack has no clocks, san or game_over; had it taken the version, the move_made of the same
        // version would be dropped as a repeat - stale clocks, no sound, a mating move never concluded.
        const {opts} = mount({gameId: 5, gameIdRef: {current: 5}, stateVersionRef: {current: 2}});
        await flush();
        await emit('move_ack', ack(5, 3));
        expect(opts.stateVersionRef.current).toBe(2);
        await emit('move_made', {game_id: 5, state_version: 3, fen: AFTER_E4, san: 'e4', white_time_ms: 111,
            black_time_ms: 222});
        expect(opts.stateVersionRef.current).toBe(3);
        expect(opts.setWhiteTimeMs).toHaveBeenCalledWith(111);
        expect(opts.playAudio).toHaveBeenCalled();               // the move's sound
        await emit('move_ack', ack(5, 4));
        await emit('move_made', {game_id: 5, state_version: 4, pgn: '1. e4', game_over: true, result: '1-0'});
        expect(opts.setGameOverResult).toHaveBeenCalledWith('1-0');
    });

    it('an HTTP snapshot of a game whose opponent is gone brings the claim panel (task 41.4 over polling)', async () => {
        stubFetch((url) => (url.includes('/my-active')
            ? {...MATCH, active: true, opponent_gone_ms: 40000, claim_after_ms: 30000, max_wait_ms: 140000} : undefined));
        const {result, rerender, opts} = mount();
        await flush();
        await flush();
        expect(opts.setGameId).toHaveBeenCalledWith(5);
        opts.gameId = 5;
        rerender();
        expect(result.current.opponentGone).toMatchObject({gameId: 5, claimAfterMs: 30000, maxWaitMs: 180000});
    });

    it('an HTTP snapshot computed before opponent_disconnected never clears the claim panel (review of #863)', async () => {
        const {result} = mount({gameId: 5, gameIdRef: {current: 5}} as Partial<UseGameSocketOptions>);
        await flush();
        await emit('match_found', MATCH);
        await emit('opponent_disconnected', {game_id: 5, claim_after_ms: 30000, max_wait_ms: 180000});
        act(() => result.current.applyMatchFoundSnapshot({...MATCH, active: true}));   // the late HTTP answer
        expect(result.current.opponentGone).toMatchObject({gameId: 5, claimAfterMs: 30000});
        await emit('opponent_reconnected', {game_id: 5});                                  // the socket clears it
        expect(result.current.opponentGone).toBeNull();
    });
});

describe('useGameSocket: the board the server counts the player at (cold audit 27.12, task 39.199)', () => {
    it('a correspondence game or simul board on the board is not a live game board: the live opponent sees the player left', async () => {
        socket.setBoard.mockClear();
        const opts = makeOptions();
        const view = renderHook(({held}: {held: boolean}) => useGameSocket(
            {...opts, boardHeld: held} as unknown as UseGameSocketOptions), {initialProps: {held: true}});
        expect(socket.setBoard).not.toHaveBeenCalled();
        view.rerender({held: false});                 // back on the main board: counted at the game again
        expect(socket.setBoard.mock.calls).toEqual([[true]]);
        view.rerender({held: true});                  // onto a correspondence game again: the live board is left
        expect(socket.setBoard.mock.calls).toEqual([[true], [false]]);
        view.unmount();
        expect(socket.setBoard.mock.calls).toEqual([[true], [false]]);
    });
});
