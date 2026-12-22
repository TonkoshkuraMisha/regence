// --- FILE: frontend/src/components/chessboard/__tests__/watchStart.test.ts ---
// The pure rules of the start of watching a game (watchStart.ts, task 48.13 step 101): what a spectate_started answer
// sets on the board. The hook's own tests (useGameSocket.test.tsx) prove the same answer through the socket.

import {describe, expect, it} from 'vitest';
import {FALLBACK_BASE_TIME_MS, FALLBACK_RATING} from '../gameSnapshot';
import {messageParam, status} from '../status';
import {watchStart} from '../watchStart';

describe('watchStart (48.13 step 101)', () => {
    it('takes the watched game, its version and its marks as the server names them', () => {
        const start = watchStart({game_id: '8', state_version: '12', is_rated: false, hourglass: true,
            berserk_allowed: true, white_berserk: true, variant: 'chess960'});
        expect(start).toMatchObject({gameId: 8, stateVersion: 12, rated: false, hourglass: true, chess960: true,
            berserk: {allowed: true, white: true, black: false}});
    });

    it('an answer that names little is a rated, standard game at version 0 without berserk or hourglass', () => {
        expect(watchStart({game_id: 8})).toMatchObject({gameId: 8, stateVersion: 0, rated: true, hourglass: false,
            chess960: false, berserk: {allowed: false, white: false, black: false}});
    });

    it('each clock is its own time, else the base time, else the fallback; only a missing value falls back', () => {
        expect(watchStart({white_time_ms: 61000, black_time_ms: 0, base_time_ms: 300000}))
            .toMatchObject({whiteTimeMs: 61000, blackTimeMs: 0});
        expect(watchStart({black_time_ms: '45000', base_time_ms: 300000})).toMatchObject({whiteTimeMs: 300000, blackTimeMs: 45000});
        expect(watchStart({})).toMatchObject({whiteTimeMs: FALLBACK_BASE_TIME_MS, blackTimeMs: FALLBACK_BASE_TIME_MS});
    });

    it('the player bars are the event\'s, with the fallback rating for a side named without one', () => {
        const start = watchStart({white_username: 'W', white_rating: 1800, white_bot: true, black_username: 'B'});
        expect(start.white).toEqual({username: 'W', rating: '1800', sponsor: false, podium: null, bot: true});
        expect(start.black).toEqual({username: 'B', rating: FALLBACK_RATING, sponsor: false, podium: null, bot: false});
    });

    it('the line under the board names both players, or the colour of a side without a name', () => {
        expect(watchStart({white_username: 'W', black_username: 'B'}).status)
            .toEqual(status('status.spectating', {white: 'W', black: 'B'}));
        expect(watchStart({white_username: 'W', black_username: ''}).status)
            .toEqual(status('status.spectating', {white: 'W', black: messageParam('common.black')}));
    });
});
