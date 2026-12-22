// --- FILE: frontend/src/components/chessboard/__tests__/offerEvents.test.ts ---
// The pure rules of the opponent's offers and presence (offerEvents.ts, task 48.13 step 100): whose events count, which
// still count after the result, and what each one does. The hook's own tests (useGameSocket.test.tsx) prove the same
// events through the socket.

import {describe, expect, it} from 'vitest';
import {afterDeclinedDraw, DRAW_OFFER_INCOMING, offerEventPlan} from '../offerEvents';
import type {OfferEventType} from '../offerEvents';
import {status} from '../status';

const ALL: OfferEventType[] = ['draw_offered', 'draw_declined', 'rematch_offered', 'rematch_declined',
    'opponent_disconnected', 'opponent_reconnected'];
const LIVE = {ownGame: true, gameOver: false, now: 5000};
const DROP = {game_id: 7, claim_after_ms: 30000, max_wait_ms: 120000};

describe('offerEventPlan (48.13 step 100)', () => {
    it('another game\'s event does nothing, whatever it is', () => {
        for (const type of ALL) expect(offerEventPlan(type, DROP, {...LIVE, ownGame: false})).toBeNull();
    });

    it('after the result a draw offer, its refusal and a drop do nothing; a rematch and a return still count', () => {
        const over = {...LIVE, gameOver: true};
        const counted = ALL.filter((type) => offerEventPlan(type, DROP, over) !== null);
        expect(counted).toEqual(['rematch_offered', 'rematch_declined', 'opponent_reconnected']);
    });

    it('a draw offer shows the shared incoming status with the offer sound', () => {
        expect(offerEventPlan('draw_offered', {}, LIVE)).toEqual({drawStatus: DRAW_OFFER_INCOMING, sound: 'offer'});
        expect(offerEventPlan('draw_offered', {}, LIVE)!.drawStatus).toBe(DRAW_OFFER_INCOMING);
    });

    it('a refused draw is a passing line with the decline sound', () => {
        const plan = offerEventPlan('draw_declined', {}, LIVE)!;
        expect(plan.drawStatus).toMatchObject({key: 'status.drawDeclined'});
        expect(plan.sound).toBe('decline');
        expect(plan.drawStatusLater).toBe(afterDeclinedDraw);
        expect(plan.rematch).toBeUndefined();
        expect(plan.opponentGone).toBeUndefined();
    });

    it('rematch offers set the rematch buttons with their sounds and leave the draw line alone', () => {
        expect(offerEventPlan('rematch_offered', {}, LIVE)).toEqual({rematch: 'offered_by_opponent', sound: 'offer'});
        expect(offerEventPlan('rematch_declined', {}, LIVE)).toEqual({rematch: 'declined', sound: 'decline'});
    });

    it('a drop opens the claim panel from the moment the event came; a return closes it, silently', () => {
        expect(offerEventPlan('opponent_disconnected', DROP, LIVE))
            .toEqual({opponentGone: {gameId: 7, since: 5000, claimAfterMs: 30000, maxWaitMs: 120000}});
        const back = offerEventPlan('opponent_reconnected', DROP, LIVE)!;
        expect(back).toEqual({opponentGone: null});
        expect('opponentGone' in back).toBe(true);           // null closes the panel; absent would leave it as it is
    });
});

describe('afterDeclinedDraw', () => {
    it('clears the refusal only: a new offer or the result shown meanwhile stays', () => {
        expect(afterDeclinedDraw(status('status.drawDeclined'))).toBeNull();
        expect(afterDeclinedDraw(DRAW_OFFER_INCOMING)).toBe(DRAW_OFFER_INCOMING);
        const result = status('status.gameOver', {result: '1/2-1/2'});
        expect(afterDeclinedDraw(result)).toBe(result);
        expect(afterDeclinedDraw(null)).toBeNull();
    });
});
