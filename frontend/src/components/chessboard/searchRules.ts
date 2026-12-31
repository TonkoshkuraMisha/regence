// --- FILE: frontend/src/components/chessboard/searchRules.ts ---
// The rules of the player's own lobby search that useGameSocket applies (task 48.13, step 112; they were inline in the
// hook): the status line a published challenge shows, whether the HTTP join's refusal ends this search, and whether a
// lobby list that still shows the player's challenge brings the search back. Refusal codes come from
// src/core/errors.py (SEARCH_ENDING_CODES, types.ts). No network, no timers: the hook passes the clock's reading.

import {messageParam, status} from './status';
import type {GameStatus} from './status';
import {SEARCH_ENDING_CODES} from './types';

/** The status line of a published challenge: rated or casual, and its control ("5 min" or "3+2"). */
export function searchPublishedStatus(rated: boolean, baseMinutes: number, incSeconds: number): GameStatus {
    return status(rated ? 'status.challengePublishedRated' : 'status.challengePublishedCasual', {
        timeControl: incSeconds > 0
            ? messageParam('timeControl.minutesIncrement', {base: baseMinutes, inc: incSeconds})
            : messageParam('timeControl.minutes', {base: baseMinutes}),
    });
}

/**
 * Whether the HTTP join's refusal ends the search (tasks 39.123, 39.132): only a search-ending code, and only while the
 * search this join was for is still on - a cancel or a newer search meanwhile is left alone. Any other code, a drain's
 * included, leaves the search on: the socket's reconnect joins again.
 */
export function httpJoinEndsSearch(code: string | null, search: {searching: boolean; sameSearch: boolean}): boolean {
    return code !== null && SEARCH_ENDING_CODES.has(code) && search.searching && search.sameSearch;
}

/**
 * Whether a lobby list that still shows the player's challenge brings the search back (task 41.26): not while searching
 * or in a game, and not within windowMs of a cancel - such a list comes from a poll that started before the cancel.
 */
export function resumesSearch(state: {searching: boolean; ownGame: boolean; sinceSearchEndedMs: number}, windowMs: number): boolean {
    return !state.searching && !state.ownGame && state.sinceSearchEndedMs >= windowMs;
}
