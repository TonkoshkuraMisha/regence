// What a tab does with the server's refusal (task 48.13, step 57): it ignores another game's refusal and a duplicated
// start's "already playing"; a watch refusal changes only the watching; a coded refusal shows its text and may end the
// search; a refused move of the own game is taken back only when its position is this game's and not older, and a coded
// refusal of the own move without any position returns the board to its last server position (task 39.185).

import {describe, expect, it} from 'vitest';
import {isOwnGamePosition, refusalPlan, spectateAnswerStep} from '../serverRefusal';
import type {TabGames} from '../serverRefusal';

const tab = (over: Partial<TabGames> = {}): TabGames => ({
    ownGame: null, ownFinished: false, watching: null, askedToWatch: null, shownVersion: 0, joinPending: false,
    moveOnItsWay: false, ...over,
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
    const own = tab({ownGame: 5, shownVersion: 4});

    it('a coded refusal of the own move with no position returns the board to its last server position', () => {
        // ctx.error after a failed handler (websockets._process_message): the code, the game and the move's command id.
        expect(refusalPlan({code: 'internal_error', game_id: 5, command_id: 'c1'}, own))
            .toEqual({...nothing, showMessage: true, restoreLastPosition: true});
        expect(refusalPlan({code: 'db_busy', game_id: 5, command_id: 'c1'}, own))
            .toEqual({...nothing, showMessage: true, restoreLastPosition: true});
        // websockets._reject right after a Redis loss: the action is named, the position could not be read.
        expect(refusalPlan({code: 'rate_limited', action: 'make_move', game_id: 5}, own))
            .toEqual({...nothing, showMessage: true, restoreLastPosition: true});
    });

    it('not for another action, a refusal with a position, another, finished or watched game, or a move still on its way', () => {
        // A refusal of another action of the game (a draw offer, a chat line) names the game but no move.
        expect(refusalPlan({code: 'draw_offer_limit', game_id: 5}, own)).toEqual({...nothing, showMessage: true});
        expect(refusalPlan({code: 'chat_kid_mode', action: 'chat_message', game_id: 5}, own))
            .toEqual({...nothing, showMessage: true});
        // reject_move's game_inactive carries no code: the game is over, and the board stays (task 39.71).
        expect(refusalPlan({game_id: 5, command_id: 'c1'}, own)).toEqual(nothing);
        // A position, when the refusal has one, is put instead.
        expect(refusalPlan({code: 'internal_error', game_id: 5, command_id: 'c1', fen: 'f', state_version: 4}, own))
            .toEqual({...nothing, showMessage: true, takeBackMove: true});
        expect(refusalPlan({code: 'internal_error', game_id: 9, command_id: 'c1'}, own)).toBeNull();
        expect(refusalPlan({code: 'internal_error', command_id: 'c1'}, own)).toEqual({...nothing, showMessage: true});
        expect(refusalPlan({code: 'internal_error', game_id: 5, command_id: 'c1'}, tab({ownGame: 5, ownFinished: true})))
            .toEqual({...nothing, showMessage: true});
        expect(refusalPlan({code: 'internal_error', game_id: 5, command_id: 'c1'}, tab({ownGame: 5, watching: 7})))
            .toEqual({...nothing, showMessage: true});
        // A move of the game still waits for its answer: the refusal is an older copy's, that answer settles the board.
        expect(refusalPlan({code: 'internal_error', game_id: 5, command_id: 'c1'}, tab({ownGame: 5, moveOnItsWay: true})))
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
