// --- FILE: frontend/src/components/chessboard/__tests__/matchStart.test.ts ---
// The pure rules of a snapshot of the player's own game (matchStart.ts, task 48.13 step 102): the colour, the marks and
// the line under the board. The hook's own tests (useGameSocket.test.tsx) prove the same snapshots through the socket.

import {describe, expect, it} from 'vitest';
import {matchStart} from '../matchStart';
import {DRAW_OFFER_INCOMING} from '../offerEvents';
import {status} from '../status';

const OFFER = {draw_offer_from: 9, opponent_id: 9};

describe('matchStart (48.13 step 102)', () => {
    it('the colour is Black only when the snapshot says so; rated unless the server says it is not', () => {
        expect(matchStart({color: 'black'}, true, 0)).toMatchObject({color: 'black', rated: true});
        expect(matchStart({color: 'white', is_rated: false}, true, 0)).toMatchObject({color: 'white', rated: false});
        expect(matchStart({}, true, 0).color).toBe('white');
    });

    it('a new game takes each mark from the snapshot, or none', () => {
        expect(matchStart({berserk_allowed: true, black_berserk: true, early_draw_plies: 20, hourglass: true}, true, 0))
            .toMatchObject({berserk: {allowed: true, white: false, black: true}, earlyDrawPlies: 20, hourglass: true});
        expect(matchStart({}, true, 0)).toMatchObject({
            berserk: {allowed: false, white: false, black: false}, earlyDrawPlies: 0, hourglass: false,
        });
    });

    it('the game shown keeps a mark the snapshot does not name, and takes one it names', () => {
        const kept = matchStart({}, false, 3);
        expect([kept.berserk, kept.earlyDrawPlies, kept.hourglass]).toEqual([undefined, undefined, undefined]);
        expect(matchStart({berserk_allowed: false, early_draw_plies: 12, hourglass: false}, false, 3))
            .toMatchObject({berserk: {allowed: false, white: false, black: false}, earlyDrawPlies: 12, hourglass: false});
    });

    it('a new game with no move starts: the line of the player\'s colour, or the opponent\'s standing offer', () => {
        expect(matchStart({color: 'black'}, true, 0).status).toEqual({kind: 'started',
            status: status('status.gameStartedBlack'), startMessage: status('status.gameStartedBlack')});
        const offered = matchStart({...OFFER, color: 'white'}, true, 0).status;
        expect(offered).toEqual({kind: 'started', status: DRAW_OFFER_INCOMING, startMessage: status('status.gameStartedWhite')});
    });

    it('a game in progress (or the game shown) does not start again: the standing offer, or none', () => {
        expect(matchStart(OFFER, true, 4).status).toEqual({kind: 'drawOffered'});       // new to the page, moves played
        expect(matchStart(OFFER, false, 0).status).toEqual({kind: 'drawOffered'});      // the game shown, no move yet
        expect(matchStart({}, false, 0).status).toEqual({kind: 'noOffer'});
        expect(matchStart({draw_offer_from: 4, opponent_id: 9}, true, 4).status).toEqual({kind: 'noOffer'});  // one's own offer
    });
});
