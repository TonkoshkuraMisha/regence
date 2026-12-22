// --- FILE: frontend/src/components/chessboard/offerEvents.ts ---
// What the opponent's offers and presence do to the player's own game (task 48.13, step 100: the first reducer out of
// useGameSocket, which keeps only applying the plan). The events come over WebSocket from src/api/websockets.py:
// draw_offered / draw_declined (the opponent offers a draw or refuses one's own), rematch_offered / rematch_declined,
// and opponent_disconnected / opponent_reconnected (task 41.4: the claim panel, with the server's waits
// game_state.claim_after_ms and abandon_wait_ms). Each counts only for the tab's own game: a spectator gets none of them,
// and another game's is ignored. Once the game has a result, a draw offer, its refusal and the opponent's drop mean
// nothing, while a rematch offer, its refusal and the opponent's return still do (OFFER_EVENT_RULES, afterResult). The
// plan is data: the draw line, the rematch state, the claim panel, the sound, and what the draw line becomes a moment
// later. The hook owns that state, plays the sound and keeps the timer.

import type {SoundEventType} from '../../services/soundEngine';
import type {RematchStatus} from './GameControlsPanel';
import {hasStatusKey, status} from './status';
import type {GameStatus} from './status';

// The opponent's draw statuses are shared objects. The board shows "Accept / Decline" by the key of the status
// (BoardStatusBanner, status.drawOffered); useGameSocket also puts the pending offer of a game snapshot on the board.
export const DRAW_OFFER_INCOMING = status('status.drawOffered');
const DRAW_DECLINED = status('status.drawDeclined');

/**
 * The opponent dropped out of one's own game (task 41.4): when it was seen (performance.now(), the monotonic clock - a
 * jump of the device clock neither opens a claim early nor delays it, task 39.100), after how long a claim opens and
 * how long until the automatic win - both from the opponent_disconnected event (game_state.claim_after_ms, abandon_wait_ms).
 */
export interface OpponentGone {
    gameId: number;
    /** performance.now() of this page, not an epoch time: never stored, sent or compared with Date.now(). */
    since: number;
    claimAfterMs: number;
    maxWaitMs: number;
}

/** The "opponent gone" fields of a game snapshot or event (websockets / GET /profile/games/my-active). */
export interface OpponentGoneFields {
    game_id?: number | string | null;
    opponent_gone_ms?: number | string | null;
    claim_after_ms?: number | string | null;
    max_wait_ms?: number | string | null;
}

/**
 * The claim panel data from the opponent_disconnected event (task 41.4; task 48.13, step 65): the opponent left just now,
 * so the waiting starts at `now`; claim_after_ms and max_wait_ms are the server's waits from that moment (0 when absent).
 */
export function opponentGoneOnDrop(data: OpponentGoneFields, now: number): OpponentGone {
    return {
        gameId: Number(data.game_id), since: now,
        claimAfterMs: Number(data.claim_after_ms ?? 0), maxWaitMs: Number(data.max_wait_ms ?? 0),
    };
}

/** The draw line a moment after the opponent's refusal: the refusal goes; whatever replaced it meanwhile (a new offer,
 * the result) stays. */
export function afterDeclinedDraw(shown: GameStatus | null): GameStatus | null {
    return hasStatusKey(shown, 'status.drawDeclined') ? null : shown;
}

/** The opponent's offer and presence events (src/api/websockets.py). */
export type OfferEventType = 'draw_offered' | 'draw_declined' | 'rematch_offered' | 'rematch_declined'
    | 'opponent_disconnected' | 'opponent_reconnected';

/** Where the player's game stands when the event comes, as the hook reads it from its refs at that moment. */
export interface OfferEventContext {
    /** The event is about this tab's own game, not a watched one (useGameSocket's isOwnGameEvent). */
    ownGame: boolean;
    /** The game already has a result (useGameSocket's gameOverResultRef, written before the state). */
    gameOver: boolean;
    /** performance.now() of this page when the event came. */
    now: number;
}

/** What an event does to the tab; a part that is absent leaves its state as it is. */
export interface OfferEventPlan {
    /** The draw line under the board. */
    drawStatus?: GameStatus;
    /** What the draw line becomes a moment later (the hook's NOTICE_SHOW_MS), from what it shows then. */
    drawStatusLater?: (shown: GameStatus | null) => GameStatus | null;
    /** The rematch buttons. */
    rematch?: RematchStatus;
    /** The claim panel: the opponent's absence, or null when they are back. */
    opponentGone?: OpponentGone | null;
    /** The event's sound (services/soundEngine.ts). */
    sound?: SoundEventType;
}

/** One event's rule. */
interface OfferEventRule {
    /** The event still counts once the game has a result. */
    afterResult: boolean;
    plan: (data: OpponentGoneFields, now: number) => OfferEventPlan;
}

/** The rules of the six events; another event of this kind is one more entry here and its line in the hook's listenAll. */
const OFFER_EVENT_RULES: Record<OfferEventType, OfferEventRule> = {
    draw_offered: {afterResult: false, plan: () => ({drawStatus: DRAW_OFFER_INCOMING, sound: 'offer'})},
    draw_declined: {
        afterResult: false,
        plan: () => ({drawStatus: DRAW_DECLINED, sound: 'decline', drawStatusLater: afterDeclinedDraw}),
    },
    rematch_offered: {afterResult: true, plan: () => ({rematch: 'offered_by_opponent', sound: 'offer'})},
    rematch_declined: {afterResult: true, plan: () => ({rematch: 'declined', sound: 'decline'})},
    opponent_disconnected: {afterResult: false, plan: (data, now) => ({opponentGone: opponentGoneOnDrop(data, now)})},
    opponent_reconnected: {afterResult: true, plan: () => ({opponentGone: null})},
};

/** The plan for an offer or presence event, or null when it is not for this tab now: another game's, or too late. */
export function offerEventPlan(type: OfferEventType, data: OpponentGoneFields, game: OfferEventContext): OfferEventPlan | null {
    const rule = OFFER_EVENT_RULES[type];
    if (!game.ownGame || (game.gameOver && !rule.afterResult)) return null;
    return rule.plan(data, game.now);
}
