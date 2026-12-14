// The tournament wizard's rules (task 47.5b, services/eventWizard.ts): presets, the request body for a Swiss and an
// arena, the invitation list, the control category (the server's classify_time_control rule) and the estimated length.
import {describe, expect, it} from 'vitest';
import {makeI18n} from '../../i18n';
import {
    applyPreset, buildBody, categoryOf, estimatedMinutes, initialState, inviteNames, moveUp, PRESETS, refusalCode, startValid,
    stepOf, wholeNumber,
} from '../eventWizard';

const NOW = new Date('2026-12-11T10:02:00');

describe('the tournament wizard', () => {
    it('starts an hour ahead, on five minutes', () => {
        expect(initialState(NOW).startsAtLocal).toBe('2026-12-11T11:05');
    });

    it('a preset fills the steps at once', () => {
        const friday = applyPreset(initialState(NOW), PRESETS.find((p) => p.key === 'clubFriday')!);
        expect([friday.format, friday.baseMinutes, friday.incrementSeconds, friday.rounds, friday.checkinMinutes])
            .toEqual(['swiss', 3, 2, 5, 10]);
    });

    it('a Swiss body carries rounds, check-in, late entry and the pause, an arena only its length', () => {
        const swiss = buildBody({...initialState(NOW), title: '  Club  ', rounds: 7, checkinMinutes: 5, lateRounds: 2,
            roundGapMinutes: 3});
        expect(swiss).toMatchObject({format: 'swiss', title: 'Club', rounds: 7, minutes: 0, checkin_minutes: 5,
            late_rounds: 2, round_gap_s: 180, base_time_ms: 180_000, increment_ms: 2000, audience: 'open', invites: []});
        expect(swiss.starts_at.endsWith('Z')).toBe(true);           // with the zone: a naive time is refused
        const arena = buildBody({...initialState(NOW), format: 'arena', minutes: 45, checkinMinutes: 5, roundGapMinutes: 3});
        expect(arena).toMatchObject({rounds: 0, minutes: 45, checkin_minutes: 0, late_rounds: null, round_gap_s: 0});
    });

    it('the invitation list and the audience reference', () => {
        expect(inviteNames(' anna, Bob\nbob ; carl  ')).toEqual(['anna', 'Bob', 'carl']);
        const invited = buildBody({...initialState(NOW), audience: 'invited', invites: 'anna bob', audienceRef: 9});
        expect([invited.invites, invited.audience_ref]).toEqual([['anna', 'bob'], null]);
        expect(buildBody({...initialState(NOW), audience: 'club', audienceRef: 9}).audience_ref).toBe(9);
    });

    it('the category follows the expected game length', () => {
        expect([categoryOf(1, 0), categoryOf(3, 2), categoryOf(10, 5), categoryOf(30, 0)])
            .toEqual(['bullet', 'blitz', 'rapid', 'classical']);
    });

    it('the estimated length', () => {
        expect(estimatedMinutes({...initialState(NOW), format: 'arena', minutes: 60})).toBe(60);
        // 5 rounds of a 3+2 game (2 x (180 + 80) s = 8 2/3 min) and 4 pauses of 2 min.
        expect(estimatedMinutes({...initialState(NOW), rounds: 5, roundGapMinutes: 2})).toBe(51);
    });
});


describe('the wizard after its review', () => {
    it('whole numbers within the shown bounds', () => {
        expect([wholeNumber('2.7', 3, 15), wholeNumber('', 2, 500), wholeNumber('900', 2, 500), wholeNumber('7', 3, 15)])
            .toEqual([3, 2, 500, 7]);
    });

    it('a preset leaves no stale round settings, and late entry never passes the last round but one', () => {
        const stale = {...initialState(NOW), lateRounds: 6, roundGapMinutes: 9, checkinMinutes: 30};
        const cup = applyPreset(stale, PRESETS.find((p) => p.key === 'rapidSwiss')!);
        expect([cup.lateRounds, cup.roundGapMinutes, cup.checkinMinutes]).toEqual([null, 0, 0]);
        expect(buildBody({...initialState(NOW), rounds: 3, lateRounds: 6}).late_rounds).toBe(2);
        expect(buildBody({...initialState(NOW), maxPlayers: 16.6, roundGapMinutes: 0.01}).max_players).toBe(16);
    });

    it('a child sends no description; a cleared start is not valid', () => {
        expect(buildBody({...initialState(NOW), description: 'typed before kid mode'}, true).description).toBe('');
        expect(startValid({...initialState(NOW), startsAtLocal: ''})).toBe(false);
        expect(startValid(initialState(NOW))).toBe(true);
    });

    it('a Swiss sends its tie-breaks in the order set, an arena none (task 47.3)', () => {
        const state = initialState(NOW);
        expect(state.tiebreaks).toEqual(['buchholz_cut1', 'buchholz', 'sonneborn_berger', 'wins', 'direct_encounter']);
        const order = moveUp(moveUp(state.tiebreaks, 2), 1);
        expect(order.slice(0, 3)).toEqual(['sonneborn_berger', 'buchholz_cut1', 'buchholz']);
        expect(moveUp(order, 0)).toBe(order);                                       // the first stays first
        expect(buildBody({...state, tiebreaks: order}).tiebreaks).toEqual(order);
        expect(buildBody({...state, format: 'arena', tiebreaks: order}).tiebreaks).toEqual([]);
        expect(stepOf('event_tiebreaks_invalid')).toBe('format');
    });

    it('a refusal leads back to the step it is about', () => {
        expect(stepOf(refusalCode({key: 'serverErrors.event_rounds_invalid'}))).toBe('format');
        expect(stepOf(refusalCode({key: 'serverErrors.event_title_invalid'}))).toBe('event');
        expect(stepOf(refusalCode({key: 'serverErrors.event_invite_unknown'}))).toBe('players');
        expect(stepOf(refusalCode({key: 'common.networkError'}))).toBe('review');
    });

    it('rounds agree with their number in Ukrainian', () => {
        const uk = makeI18n('uk');
        expect([1, 3, 5, 11, 22].map((n) => uk.tp('events.rounds', n))).toEqual(['1 тур', '3 тури', '5 турів', '11 турів', '22 тури']);
    });
});
