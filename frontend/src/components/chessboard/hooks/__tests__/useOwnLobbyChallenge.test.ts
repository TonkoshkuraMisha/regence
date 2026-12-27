// The player's own open challenge in the lobby (task 48.13, step 22): the own row leaves the list and becomes the card
// with the server's terms (the board's until the row arrives), the waiting time starts with the search, and a challenge
// the server still lists after a reload shows the search again - but not while a game is on the board or the page
// already searches. A challenge the server withdrew (the fair-play flag, task 39.189) is this tab's search only when it is
// rated and on the same time control (isWithdrawnSearch).

import {renderHook} from '@testing-library/react';
import {afterEach, describe, expect, it, vi} from 'vitest';
import type {QueuePlayer} from '../../types';
import {
    isWithdrawnSearch, ownChallengeCard, searchOf, useOwnLobbyChallenge, type OwnLobbyChallengeOptions,
} from '../useOwnLobbyChallenge';

const ME = 5;
const TERMS = {baseMs: 300000, incrementMs: 3000, rated: true};
const row = (user_id: number, extra: Partial<QueuePlayer> = {}): QueuePlayer =>
    ({user_id, ticket: `t${user_id}`, username: `p${user_id}`, rating: 1500, base_time_ms: 180000, increment_ms: 2000, ...extra});

function setup(initial: Partial<OwnLobbyChallengeOptions> = {}) {
    const resumeSearch = vi.fn();
    const base: OwnLobbyChallengeOptions = {
        queuePlayers: [], userId: ME, isSearching: false, gameRunning: false, resumeSearch, terms: TERMS, ...initial,
    };
    const view = renderHook((props: OwnLobbyChallengeOptions) => useOwnLobbyChallenge(props), {initialProps: base});
    return {...view, resumeSearch, base};
}

afterEach(() => vi.useRealTimers());

describe('searchOf and ownChallengeCard', () => {
    it('a row without "rated" is a rated search', () => {
        expect(searchOf(row(ME))).toEqual({base_time_ms: 180000, increment_ms: 2000, rated: true});
        expect(searchOf(row(ME, {rated: false})).rated).toBe(false);
    });

    it('the card shows the row\'s terms, or the board\'s until the row arrives', () => {
        expect(ownChallengeCard(row(ME, {rated: false}), TERMS, 10))
            .toEqual({target: null, baseMs: 180000, incrementMs: 2000, rated: false, since: 10});
        expect(ownChallengeCard(null, TERMS, 10)).toEqual({target: null, ...TERMS, since: 10});
    });
});

describe('useOwnLobbyChallenge', () => {
    it('takes the own row out of the list and shows it on the card', () => {
        const {result} = setup({queuePlayers: [row(1), row(ME), row(2)], isSearching: true});
        expect(result.current.entry?.user_id).toBe(ME);
        expect(result.current.others.map((p) => p.user_id)).toEqual([1, 2]);
        expect(result.current.card.baseMs).toBe(180000);
    });

    it('the waiting time starts when the search begins', () => {
        vi.useFakeTimers();
        vi.setSystemTime(1_000_000);
        const {result, rerender, base} = setup();
        vi.setSystemTime(1_060_000);
        rerender({...base, isSearching: true});
        expect(result.current.card.since).toBe(1_060_000);
    });

    it('with no viewer id a hidden child\'s row (no user id) is never taken for one\'s own (review of 39.214a)', () => {
        const hiddenChild = row(9, {user_id: null, username: null, hidden: true, rating: null});
        const {result, resumeSearch} = setup({userId: null, queuePlayers: [hiddenChild]});
        expect(result.current.entry).toBeNull();
        expect(result.current.others).toEqual([hiddenChild]);
        expect(resumeSearch).not.toHaveBeenCalled();
    });

    it('a challenge the server still lists after a reload shows the search again', () => {
        const {resumeSearch} = setup({queuePlayers: [row(ME, {rated: false})]});
        expect(resumeSearch).toHaveBeenCalledWith({base_time_ms: 180000, increment_ms: 2000, rated: false});
    });

    it('nothing is resumed while the page searches, a game is on the board, or the server lists no own row', () => {
        expect(setup({queuePlayers: [row(ME)], isSearching: true}).resumeSearch).not.toHaveBeenCalled();
        expect(setup({queuePlayers: [row(ME)], gameRunning: true}).resumeSearch).not.toHaveBeenCalled();
        expect(setup({queuePlayers: [row(1)]}).resumeSearch).not.toHaveBeenCalled();
    });
});

describe('isWithdrawnSearch (task 39.189)', () => {
    const search = {base_time_ms: 180000, increment_ms: 2000, rated: true};

    it('the rated search on the withdrawn terms is the one withdrawn, the server\'s numbers as strings too', () => {
        expect(isWithdrawnSearch(search, {rated: true, base_time_ms: 180000, increment_ms: 2000})).toBe(true);
        expect(isWithdrawnSearch(search, {rated: true, base_time_ms: '180000', increment_ms: '2000'})).toBe(true);
    });

    it('a casual search, other terms or a withdrawal not marked rated leave the search alone', () => {
        expect(isWithdrawnSearch({...search, rated: false}, {rated: true, base_time_ms: 180000, increment_ms: 2000}))
            .toBe(false);
        expect(isWithdrawnSearch(search, {rated: true, base_time_ms: 240000, increment_ms: 2000})).toBe(false);
        expect(isWithdrawnSearch(search, {rated: true, base_time_ms: 180000, increment_ms: 0})).toBe(false);
        expect(isWithdrawnSearch(search, {base_time_ms: 180000, increment_ms: 2000})).toBe(false);
    });
});
