// What a tab does with the server's refusal (task 48.13, step 57): it ignores another game's refusal and a duplicated
// start's "already playing"; a watch refusal changes only the watching; a coded refusal shows its text and may end the
// search; a refused move of the own game is taken back only when its position is this game's and not older, and a coded
// refusal of the own move without any position returns the board to its last server position (task 39.185); a refusal of
// a draw offer the socket sent again after a reconnect is no error (task 39.188).

import {describe, expect, it} from 'vitest';
import {isOwnGamePosition, isResentOfferRefusal, refusalPlan, spectateAnswerStep, watchToRenew} from '../serverRefusal';
import type {TabGames} from '../serverRefusal';

const tab = (over: Partial<TabGames> = {}): TabGames => ({
    ownGame: null, ownFinished: false, watching: null, askedToWatch: null, shownVersion: 0, joinPending: false,
    refusedOwnMove: false, moveOnItsWay: false, ...over,
});
const nothing = {showMessage: false, forgetWatchRequest: false, leaveWatchedGame: false, endSearch: false,
    pauseSearch: false, takeBackMove: false, restoreLastPosition: false};

describe('refusalPlan', () => {
    it("ignores a refusal naming another tab's game, and 'already playing' while the own game runs", () => {
        expect(refusalPlan({code: 'rate_limited', game_id: 9}, tab({ownGame: 5}))).toBeNull();
        expect(refusalPlan({code: 'self_in_game'}, tab({ownGame: 5}))).toBeNull();
        // After the own game ended, "already playing" is a real refusal of a new search - of this tab's join.
        expect(refusalPlan({code: 'self_in_game'}, tab({ownGame: 5, ownFinished: true, joinPending: true})))
            .toEqual({...nothing, showMessage: true, endSearch: true});
    });

    it('a watch refusal forgets the request, and leaves the watched game only when that game is gone', () => {
        expect(refusalPlan({code: 'spectators_full', game_id: 7}, tab({askedToWatch: 7})))
            .toEqual({...nothing, showMessage: true, forgetWatchRequest: true});
        expect(refusalPlan({code: 'spectate_unavailable', game_id: 7}, tab({watching: 7})))
            .toEqual({...nothing, showMessage: true, leaveWatchedGame: true});
        expect(refusalPlan({code: 'spectate_unavailable', fen: 'x', game_id: 7}, tab({watching: 7})))
            .toEqual({...nothing, showMessage: true, leaveWatchedGame: true});
    });

    it('a coded refusal ends the search only for a search-ending code answering this tab\'s join (39.132)', () => {
        expect(refusalPlan({code: 'invalid_time_control'}, tab({joinPending: true})))
            .toEqual({...nothing, showMessage: true, endSearch: true});
        // The same refusal with no join of this tab waiting is another request's: another tab's join, an invitation.
        expect(refusalPlan({code: 'invalid_time_control'}, tab())).toEqual({...nothing, showMessage: true});
        // An accept refused for the rating range is the accept's - join_queue never answers with it.
        expect(refusalPlan({code: 'rating_out_of_range'}, tab({joinPending: true}))).toEqual({...nothing, showMessage: true});
        // A drain only pauses the search (task 39.130), and only a join of this tab still waiting for its answer: a drain
        // refusal of anything else (an accept, another tab's join) is only shown.
        expect(refusalPlan({code: 'server_draining'}, tab({joinPending: true})))
            .toEqual({...nothing, showMessage: true, pauseSearch: true});
        expect(refusalPlan({code: 'server_draining'}, tab())).toEqual({...nothing, showMessage: true});
        expect(refusalPlan({code: 'rate_limited'}, tab())).toEqual({...nothing, showMessage: true});
    });

    it("takes a refused move back only with a position of the own game that is not older than the board's", () => {
        const own = tab({ownGame: 5, shownVersion: 4});
        expect(refusalPlan({game_id: 5, state_version: 4, fen: 'f'}, own)).toEqual({...nothing, takeBackMove: true});
        expect(refusalPlan({game_id: 5, state_version: 3, fen: 'f'}, own)).toEqual(nothing);
        expect(refusalPlan({game_id: 5, state_version: 4}, own)).toEqual(nothing);
        expect(refusalPlan({code: 'rate_limited', game_id: 5, pgn: '1. e4'}, own))
            .toEqual({...nothing, showMessage: true, takeBackMove: true});
    });
});

describe('refusalPlan: the cases the review asked for', () => {
    it("'already playing' with no own game is a refusal of the search - when this tab's join waits for it", () => {
        expect(refusalPlan({code: 'self_in_game'}, tab({joinPending: true})))
            .toEqual({...nothing, showMessage: true, endSearch: true});
        expect(refusalPlan({code: 'self_in_game'}, tab())).toEqual({...nothing, showMessage: true});
    });

    it('a game both asked for and watched: the request is forgotten and the watched game left', () => {
        expect(refusalPlan({code: 'spectate_unavailable', game_id: 7}, tab({watching: 7, askedToWatch: 7})))
            .toEqual({...nothing, showMessage: true, forgetWatchRequest: true, leaveWatchedGame: true});
    });

    it('a coded refusal of a move with a stale position shows the text and takes nothing back', () => {
        expect(refusalPlan({code: 'rate_limited', game_id: 5, state_version: 2, fen: 'f'}, tab({ownGame: 5, shownVersion: 4})))
            .toEqual({...nothing, showMessage: true});
    });
});

describe('refusalPlan: a refused move without a position (task 39.185)', () => {
    // This tab's own waiting move answered by the refusal (gameSocket.wasRefused by the echoed command id).
    const own = tab({ownGame: 5, shownVersion: 4, refusedOwnMove: true});

    it("a coded refusal of this tab's own waiting move with no position returns the board to its last server position", () => {
        // ctx.error after a failed handler (websockets._process_message), and _reject right after a Redis loss.
        for (const code of ['internal_error', 'db_busy', 'rate_limited']) {
            expect(refusalPlan({code, game_id: 5}, own)).toEqual({...nothing, showMessage: true, restoreLastPosition: true});
        }
    });

    it("not for another tab's move or another action, a refusal with a position, another, finished or watched game, or a move still on its way", () => {
        // Another tab's move, a late refusal of a move already answered, a draw offer: no waiting move of this tab.
        expect(refusalPlan({code: 'internal_error', game_id: 5}, tab({ownGame: 5}))).toEqual({...nothing, showMessage: true});
        // reject_move's game_inactive carries no code: the game is over, and the board stays (task 39.71).
        expect(refusalPlan({game_id: 5}, own)).toEqual(nothing);
        // A position, when the refusal has one, is put instead.
        expect(refusalPlan({code: 'internal_error', game_id: 5, fen: 'f', state_version: 4}, own))
            .toEqual({...nothing, showMessage: true, takeBackMove: true});
        expect(refusalPlan({code: 'internal_error', game_id: 9}, own)).toBeNull();
        expect(refusalPlan({code: 'internal_error'}, own)).toEqual({...nothing, showMessage: true});
        expect(refusalPlan({code: 'internal_error', game_id: 5}, tab({ownGame: 5, refusedOwnMove: true, ownFinished: true})))
            .toEqual({...nothing, showMessage: true});
        expect(refusalPlan({code: 'internal_error', game_id: 5}, tab({ownGame: 5, refusedOwnMove: true, watching: 7})))
            .toEqual({...nothing, showMessage: true});
        // Another move of the game still waits for its answer: that answer settles the board.
        expect(refusalPlan({code: 'internal_error', game_id: 5}, tab({ownGame: 5, refusedOwnMove: true, moveOnItsWay: true})))
            .toEqual({...nothing, showMessage: true});
    });
});

describe('isOwnGamePosition', () => {
    it("is never a watched game's, and trusts a position without a version on the id alone", () => {
        expect(isOwnGamePosition({game_id: 5}, 5, 7, 0)).toBe(false);
        expect(isOwnGamePosition({game_id: 5}, 5, null, 9)).toBe(true);
        expect(isOwnGamePosition({game_id: 6}, 5, null, 0)).toBe(false);
        expect(isOwnGamePosition(null, 5, null, 0)).toBe(false);
    });
});

describe('watchToRenew (audit 39.253)', () => {
    it('asks again for the watched game while it is not over', () => {
        expect(watchToRenew(12, null, null, false)).toBe(12);
        expect(watchToRenew(12, null, null, true)).toBeNull();      // a finished board stays as it is
        expect(watchToRenew(null, null, null, false)).toBeNull();   // not a spectator
    });
    it('sends a request still unanswered again, even over a finished watched game', () => {
        expect(watchToRenew(12, 14, null, true)).toBe(14);
        expect(watchToRenew(null, 14, null, false)).toBe(14);
    });
    it('never during the tab\'s own live game; after it ended, a request still counts', () => {
        expect(watchToRenew(null, 14, 5, false)).toBeNull();
        expect(watchToRenew(null, 14, 5, true)).toBe(14);
    });
});

describe('spectateAnswerStep (48.13 step 59)', () => {
    it("ignores an answer this tab did not ask for, including another tab's request", () => {
        expect(spectateAnswerStep(7, null, null, false)).toBe('ignore');
        expect(spectateAnswerStep(7, 8, null, false)).toBe('ignore');
        expect(spectateAnswerStep(Number('x'), null, null, false)).toBe('ignore');
    });

    it('gives the watch back when the own game started meanwhile, and watches otherwise', () => {
        expect(spectateAnswerStep(7, 7, 5, false)).toBe('leave');
        expect(spectateAnswerStep(7, 7, 5, true)).toBe('watch');
        expect(spectateAnswerStep(7, 7, null, false)).toBe('watch');
        expect(spectateAnswerStep(7, 7, 0, false)).toBe('watch');
    });
});

describe('isResentOfferRefusal (task 39.188)', () => {
    const resent = (id: number) => id === 7;

    it('draw_offer_too_soon of the own game whose offer went out again after the snapshot', () => {
        expect(isResentOfferRefusal({code: 'draw_offer_too_soon', game_id: 7}, 7, resent)).toBe(true);
        expect(isResentOfferRefusal({code: 'draw_offer_too_soon', game_id: '7'}, 7, resent)).toBe(true);
    });

    it('any other code, another game, no own game or an offer sent once is a refusal as usual', () => {
        expect(isResentOfferRefusal({code: 'draw_offer_before_moves', game_id: 7}, 7, resent)).toBe(false);
        expect(isResentOfferRefusal({code: 'draw_offer_too_soon', game_id: 8}, 7, resent)).toBe(false);
        expect(isResentOfferRefusal({code: 'draw_offer_too_soon', game_id: 7}, null, resent)).toBe(false);
        expect(isResentOfferRefusal({code: 'draw_offer_too_soon', game_id: 9}, 9, resent)).toBe(false);
    });
});
