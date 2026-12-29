// --- FILE: frontend/src/components/chessboard/hooks/__tests__/useBotGameStarts.test.ts ---
// How a bot game starts (task 48.13, step 14): a Fischer setup that arrives after another game began is dropped and only
// one setup request is on its way; a game from the free board's position gets no handicap; a ladder start reports the
// forfeited previous game. Two of these were not caught by the board tests when the code moved out of Chessboard.tsx.

import {act, renderHook} from '@testing-library/react';
import {afterEach, describe, expect, it, vi} from 'vitest';
import {newRules} from '../../rules';
import type {BotGameStartsInput} from '../useBotGameStarts';

const setup = vi.hoisted(() => ({resolve: (_fen: string) => {}, reject: (_error: Error) => {}, calls: 0}));
vi.mock('../../../../services/chess960', async (importOriginal) => ({
    ...(await importOriginal<object>()),
    chess960Call: () => {
        setup.calls += 1;
        return new Promise((resolve, reject) => {
            setup.resolve = (fen) => resolve({fen});
            setup.reject = reject;
        });
    },
}));

const {useBotGameStarts} = await import('../useBotGameStarts');

const FISCHER_XFEN = 'bqnbrkrn/pppppppp/8/8/8/8/PPPPPPPP/BQNBRKRN w KQkq - 0 1';
const SANDBOX_FEN = 'rnbqkbnr/pppp1ppp/8/4p3/4P3/8/PPPP1PPP/RNBQKBNR w KQkq - 0 2';

function input(overrides: Partial<BotGameStartsInput> = {}): BotGameStartsInput {
    return {
        game: newRules(false), gameOnBoard: false, gameRunning: false, activeBot: null, gameOverResult: null,
        myColor: 'white', isRatedBotGame: false, botCatalog: null, measuredBotRatings: {}, botVariant: 'standard',
        botSetupNumber: '', oddsChoice: {kind: 'none', giver: 'opponent'}, startFromPosition: false,
        startHistoricalBotGame: vi.fn(), startCustomBotGame: vi.fn(), customArchetypeId: () => null,
        botProfileFor: vi.fn(), setActiveOdds: vi.fn(), setDrawOfferStatus: vi.fn(),
        ...overrides,
    } as BotGameStartsInput;
}

vi.mock('../../../../services/failures', () => ({showFailure: () => () => {}}));

afterEach(() => { setup.calls = 0; });

describe('useBotGameStarts', () => {
    it('a Fischer setup starts the game, one request at a time', async () => {
        const props = input({botVariant: 'chess960'});
        const hook = renderHook((p: BotGameStartsInput) => useBotGameStarts(p), {initialProps: props});
        act(() => hook.result.current.handleStartBotGame('capablanca', 'white'));
        act(() => hook.result.current.handleStartBotGame('capablanca', 'white'));
        expect(setup.calls).toBe(1);
        await act(async () => setup.resolve(FISCHER_XFEN));
        expect(props.startHistoricalBotGame).toHaveBeenCalledTimes(1);
        expect(vi.mocked(props.startHistoricalBotGame).mock.calls[0].slice(0, 2)).toEqual(['capablanca', 'white']);
    });

    it('a Fischer setup that arrives after another game began is dropped', async () => {
        const props = input({botVariant: 'chess960'});
        const hook = renderHook((p: BotGameStartsInput) => useBotGameStarts(p), {initialProps: props});
        act(() => hook.result.current.handleStartBotGame('capablanca', 'white'));
        hook.rerender({...props, gameRunning: true});           // a match was found meanwhile
        await act(async () => setup.resolve(FISCHER_XFEN));
        expect(props.startHistoricalBotGame).not.toHaveBeenCalled();
    });

    it('a refused setup request lets the player start again', async () => {
        const props = input({botVariant: 'chess960'});
        const {result} = renderHook(() => useBotGameStarts(props));
        act(() => result.current.handleStartBotGame('capablanca', 'white'));
        await act(async () => setup.reject(new Error('busy')));
        act(() => result.current.handleStartBotGame('capablanca', 'white'));
        expect(setup.calls).toBe(2);
        expect(props.startHistoricalBotGame).not.toHaveBeenCalled();
    });

    it('the free board position: the game starts from it, without a handicap', () => {
        const props = input({game: newRules(false, SANDBOX_FEN), startFromPosition: true,
            oddsChoice: {kind: 'knight', giver: 'opponent'} as BotGameStartsInput['oddsChoice']});
        const {result} = renderHook(() => useBotGameStarts(props));
        expect(result.current.canStartFromPosition).toBe(true);
        act(() => result.current.handleStartBotGame('capablanca', 'black'));
        expect(props.startHistoricalBotGame).toHaveBeenCalledWith('capablanca', 'black', SANDBOX_FEN, {});
        expect(props.setActiveOdds).toHaveBeenCalledWith(null);
        // A game on the board is not a free board: nothing starts from its position.
        expect(renderHook(() => useBotGameStarts(input({game: newRules(false, SANDBOX_FEN), gameOnBoard: true})))
            .result.current.canStartFromPosition).toBe(false);
    });

    it('a ladder start plays the server\'s opponent and reports the forfeited previous game', () => {
        const props = input();
        const {result} = renderHook(() => useBotGameStarts(props));
        act(() => result.current.handleLadderStart({
            opponent: {key: 'capablanca', kind: 'historical', id: 'capablanca', rating: 1800, bot_id: 'capablanca', config: null},
            color: 'black', step: 3, session_id: 's-1',
            forfeited: {counted: true, reason: null, delta: -12, rating: 1500, step: 3, promoted: false},
        } as Parameters<typeof result.current.handleLadderStart>[0]));
        expect(props.startHistoricalBotGame).toHaveBeenCalledWith('capablanca', 'black', null, {ladder: true, ladderSessionId: 's-1'});
        expect(vi.mocked(props.setDrawOfferStatus).mock.calls[0][0]).toMatchObject({key: 'ladder.forfeited'});
    });
});
