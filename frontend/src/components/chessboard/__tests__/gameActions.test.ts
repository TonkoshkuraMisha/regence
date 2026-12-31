// --- FILE: frontend/src/components/chessboard/__tests__/gameActions.test.ts ---
// The pure rules of where a game control goes (chessboard/gameActions.ts, task 48.13 step 109): cancelling, a rematch,
// withdrawing a pending rematch, a take-back and the increments a coach's take-back removes.

import {describe, expect, it} from 'vitest';

import {
    abortRoute, canTakeBack, type GameActionState, rematchRoute, SERVER_ABORT_PLIES, takeBackIncrements, withdrawsRematch,
} from '../gameActions';

const BOT: GameActionState = {botGame: true, serverGame: false, over: false, plies: 0};
const PERSON: GameActionState = {botGame: false, serverGame: true, over: false, plies: 0};
const FREE: GameActionState = {botGame: false, serverGame: false, over: false, plies: 3};
const QUIET = {spectating: false, botThinking: false, counted: false};

describe('abortRoute', () => {
    it('a bot game is cancelled here only while botGameControls allows it', () => {
        expect(abortRoute(BOT, true)).toBe('bot');
        expect(abortRoute({...BOT, plies: 5}, false)).toBeNull();
    });

    it('a game against a person goes to the server before its second ply, not after or once over', () => {
        expect(abortRoute({...PERSON, plies: SERVER_ABORT_PLIES - 1}, false)).toBe('server');
        expect(abortRoute({...PERSON, plies: SERVER_ABORT_PLIES}, false)).toBeNull();
        expect(abortRoute({...PERSON, over: true}, false)).toBeNull();
    });

    it('the free board has nothing to cancel', () => {
        expect(abortRoute(FREE, true)).toBeNull();
    });
});

describe('rematchRoute', () => {
    it('only once the game is over: an offer to a person, a new game against a bot', () => {
        expect(rematchRoute(PERSON)).toBeNull();
        expect(rematchRoute({...PERSON, over: true})).toBe('offer');
        expect(rematchRoute({...BOT, over: true})).toBe('bot');
        expect(rematchRoute({...FREE, over: true})).toBeNull();
    });
});

describe('withdrawsRematch', () => {
    it.each([['offered_by_me', true], ['offered_by_opponent', true], ['none', false], ['declined', false]] as const)(
        'a rematch %s is withdrawn on leaving: %s', (rematch, withdrawn) => {
            expect(withdrawsRematch(rematch)).toBe(withdrawn);
        });
});

describe('canTakeBack', () => {
    it('on the free board and in a friendly bot game after a move', () => {
        expect(canTakeBack(FREE, QUIET)).toBe(true);
        expect(canTakeBack({...BOT, plies: 2}, QUIET)).toBe(true);
    });

    it.each([
        ['a server game', {...FREE, serverGame: true}, QUIET],
        ['no move yet', {...FREE, plies: 0}, QUIET],
        ['a result', {...FREE, over: true}, QUIET],
        ['spectating', FREE, {...QUIET, spectating: true}],
        ['the bot thinking', FREE, {...QUIET, botThinking: true}],
        ['a counted bot game', {...BOT, plies: 2}, {...QUIET, counted: true}],
    ])('not with %s', (_, state, extra) => {
        expect(canTakeBack(state, extra)).toBe(false);
    });
});

describe('takeBackIncrements', () => {
    it("the player's own increment always, the bot's too when its reply came before the advice", () => {
        expect(takeBackIncrements(true, 1)).toEqual({mine: 1, theirs: 0});
        expect(takeBackIncrements(true, 2)).toEqual({mine: 1, theirs: 1});
    });

    it('the free board has no clock', () => {
        expect(takeBackIncrements(false, 2)).toEqual({mine: 0, theirs: 0});
    });
});
