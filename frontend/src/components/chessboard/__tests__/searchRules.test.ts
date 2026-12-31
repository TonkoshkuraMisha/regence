// --- FILE: frontend/src/components/chessboard/__tests__/searchRules.test.ts ---
// The pure rules of the player's own lobby search (chessboard/searchRules.ts, task 48.13 step 112): the published
// challenge's status line, the HTTP join's refusal and the search brought back by a lobby list.

import {describe, expect, it} from 'vitest';

import {httpJoinEndsSearch, resumesSearch, searchPublishedStatus} from '../searchRules';
import {messageParam, status} from '../status';
import {SEARCH_ENDING_CODES} from '../types';

describe('searchPublishedStatus', () => {
    it('rated or casual, with an increment or without', () => {
        expect(searchPublishedStatus(true, 3, 2)).toEqual(status('status.challengePublishedRated', {
            timeControl: messageParam('timeControl.minutesIncrement', {base: 3, inc: 2}),
        }));
        expect(searchPublishedStatus(false, 5, 0)).toEqual(status('status.challengePublishedCasual', {
            timeControl: messageParam('timeControl.minutes', {base: 5}),
        }));
    });
});

describe('httpJoinEndsSearch', () => {
    const ending = [...SEARCH_ENDING_CODES][0];
    const on = {searching: true, sameSearch: true};

    it('a search-ending code ends the search this join was for', () => {
        expect(httpJoinEndsSearch(ending, on)).toBe(true);
    });

    it('not another code, no code, a cancel meanwhile or a newer search', () => {
        expect(httpJoinEndsSearch('server_draining', on)).toBe(false);
        expect(httpJoinEndsSearch(null, on)).toBe(false);
        expect(httpJoinEndsSearch(ending, {...on, searching: false})).toBe(false);
        expect(httpJoinEndsSearch(ending, {...on, sameSearch: false})).toBe(false);
    });
});

describe('resumesSearch', () => {
    const WINDOW = 12_000;
    const idle = {searching: false, ownGame: false, sinceSearchEndedMs: WINDOW};

    it('a lobby list brings the search back once the window after a cancel has passed', () => {
        expect(resumesSearch(idle, WINDOW)).toBe(true);
        expect(resumesSearch({...idle, sinceSearchEndedMs: WINDOW - 1}, WINDOW)).toBe(false);
    });

    it('not while searching or in a game', () => {
        expect(resumesSearch({...idle, searching: true}, WINDOW)).toBe(false);
        expect(resumesSearch({...idle, ownGame: true}, WINDOW)).toBe(false);
    });
});
