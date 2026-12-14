// --- FILE: frontend/src/services/__tests__/responseShape.test.ts ---
// Shape guards of server answers (services/responseShape.ts, task 48.16) and the check of one's own profile.

import {describe, expect, it} from 'vitest';
import {isOwnAccount} from '../account';
import {isTournament, isTournamentList} from '../tournaments';
import {isLeaderboard, isProfileGamesPage, isRatingHistory, isUserProfile} from '../profile';
import {arrayOf, isBoolean, isNumber, isRecord, isString, nullable, shape} from '../responseShape';

describe('responseShape', () => {
    it('scalars: a finite number, a string, a boolean', () => {
        expect(isNumber(1.5)).toBe(true);
        expect(isNumber(Number.NaN)).toBe(false);
        expect(isNumber('1')).toBe(false);
        expect(isString('')).toBe(true);
        expect(isBoolean(false)).toBe(true);
        expect(isBoolean(0)).toBe(false);
    });

    it('a record is a plain object, not null or an array', () => {
        expect(isRecord({})).toBe(true);
        expect(isRecord(null)).toBe(false);
        expect(isRecord([])).toBe(false);
    });

    it('nullable and arrayOf', () => {
        expect(nullable(isString)(null)).toBe(true);
        expect(nullable(isString)(undefined)).toBe(false);
        expect(arrayOf(isNumber)([1, 2])).toBe(true);
        expect(arrayOf(isNumber)([1, '2'])).toBe(false);
        expect(arrayOf(isNumber)({length: 0})).toBe(false);
    });

    it('shape: required fields must fit, optional ones may be missing, unnamed ones are not checked', () => {
        const guard = shape<{id: number; name?: string}>({id: isNumber}, {name: isString});
        expect(guard({id: 1})).toBe(true);
        expect(guard({id: 1, name: 'Ann', extra: [1]})).toBe(true);
        expect(guard({id: 1, name: 5})).toBe(false);
        expect(guard({name: 'Ann'})).toBe(false);
        expect(guard('id')).toBe(false);
    });
});

describe('isOwnAccount', () => {
    it("the server's profile fits", () => {
        expect(isOwnAccount({
            id: 7, username: 'Ann', blitz_rating: 1500, bullet_rating: 1400, email: null, avatar: null,
            translation_helper: false, show_presence: true, kid_mode: false, kid_guardian_code: false, provisional: ['bullet'],
        })).toBe(true);
    });

    it('a field of the wrong type does not', () => {
        expect(isOwnAccount({id: '7', username: 'Ann'})).toBe(false);
        expect(isOwnAccount({id: 7, blitz_rating: '1500'})).toBe(false);
        expect(isOwnAccount({id: 7, kid_mode: 'yes'})).toBe(false);
        expect(isOwnAccount(null)).toBe(false);
    });
});

describe('tournament answers', () => {
    const tournament = {
        id: 7, format: 'swiss', size: 4, status: 'active', base_time_ms: 300000, increment_ms: 2000, current_round: 1,
        created_at: '2026-12-14T10:00:00Z', finished_at: null, my_seat: 4, withdrawn: false, event_key: null,
        players: [{seat: 1, kind: 'bot', user_id: null, bot_key: 'morphy', personality_name: null, rating: 2150, place: null,
            eliminated_round: null, config: null}],
        games: [{id: 1, round: 1, board: 1, stage: 'main', white_seat: 1, black_seat: 4, base_time_ms: 300000,
            increment_ms: 2000, result: null, game_id: null}],
        standings: [{seat: 1, points: 0.5, head_to_head: 0, sonneborn_berger: 0, buchholz: 1, place: 1}],
    };

    it("the server's tournament fits, a new word in a status too", () => {
        expect(isTournament(tournament)).toBe(true);
        expect(isTournament({...tournament, status: 'paused'})).toBe(true);
    });

    it('a broken player, game or table row does not', () => {
        expect(isTournament({...tournament, players: [{seat: '1', kind: 'bot', rating: 2150}]})).toBe(false);
        expect(isTournament({...tournament, games: [{id: 1, round: 1, white_seat: 1}]})).toBe(false);
        expect(isTournament({...tournament, standings: null})).toBe(false);
    });

    it('the list: an array of summaries', () => {
        const summary = {id: 7, format: 'swiss', size: 4, status: 'finished', created_at: 'x', my_place: 1, current_round: 3,
            my_game_ready: false};
        expect(isTournamentList([summary])).toBe(true);
        expect(isTournamentList([])).toBe(true);
        expect(isTournamentList({items: [summary]})).toBe(false);
        expect(isTournamentList([{...summary, my_place: 'first'}])).toBe(false);
    });
});

describe('isUserProfile', () => {
    const profile = {
        id: 7, username: 'Alice', avatar: null, sponsor: false, podium: null, kid_mode: false, bullet_rating: 1401,
        blitz_rating: 1502, rapid_rating: 1603, classical_rating: 1704, created_at: '2026-03-15T10:00:00Z',
        ladder: {rating: 1200, games: 0, step: 1, total: 12}, arena_trophies: {gold: 1, silver: 0, bronze: 2},
    };

    it("the server's public profile fits", () => {
        expect(isUserProfile(profile)).toBe(true);
    });

    it('a missing rating, a broken ladder or trophies do not', () => {
        const {rapid_rating: _dropped, ...withoutRapid} = profile;
        expect(isUserProfile(withoutRapid)).toBe(false);
        expect(isUserProfile({...profile, ladder: {rating: '1200'}})).toBe(false);
        expect(isUserProfile({...profile, arena_trophies: null})).toBe(false);
    });
});

describe('profile lists', () => {
    it('a games page: rows with id, status and result, the total when present', () => {
        const row = {game_id: 5, white_username: null, white_rating: null, black_username: 'Bob', black_rating: 1500,
            status: 'checkmate', is_rated: true, result: '1-0', pgn_date: null, site: null, eco: 'C20', finished_at: null};
        expect(isProfileGamesPage({items: [row], total: 1})).toBe(true);
        expect(isProfileGamesPage({items: [{...row, result: 1}], total: 1})).toBe(false);
        expect(isProfileGamesPage({items: [row]})).toBe(true);
        expect(isProfileGamesPage({items: [row], total: '1'})).toBe(false);
        expect(isProfileGamesPage({total: 1})).toBe(false);
    });

    it('the rating chart points', () => {
        expect(isRatingHistory({points: [{game_id: 1, finished_at: '2026-12-01', rating: 1510, delta: 10}]})).toBe(true);
        expect(isRatingHistory({points: [{game_id: 1, rating: '1510', delta: 10}]})).toBe(false);
        expect(isRatingHistory([])).toBe(false);
    });

    it('the leaderboard rows', () => {
        expect(isLeaderboard([{rank: 1, username: 'Magnus', rating: 2100, avatar: null, sponsor: true, podium: 2}])).toBe(true);
        expect(isLeaderboard([{rank: 1, username: 'Magnus'}])).toBe(false);
        expect(isLeaderboard({rows: []})).toBe(false);
    });
});
