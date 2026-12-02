// The activity calendar of a profile (owner request 01.12.2026): the pure layout rules of activityGrid.ts - week columns
// from Monday, empty slots outside the period, shade levels and month starts - and the real path through the component:
// the data of GET /profile/{username}/activity become shaded days with tooltips and a total.

import {render, screen} from '@testing-library/react';
import {afterEach, describe, expect, it, vi} from 'vitest';
import {activityLevel, buildActivityWeeks, monthStarts} from '../activityGrid';
import {ActivityCalendar} from '../ActivityCalendar';
import {profileApi} from '../../../services/profile';

describe('activityGrid', () => {
    it('levels: nothing, a visit, then one-two, three-five, six and more games', () => {
        expect([activityLevel(0, false), activityLevel(0, true), activityLevel(1, true), activityLevel(2, false)])
            .toEqual([0, 1, 2, 2]);
        expect([activityLevel(3, true), activityLevel(5, true), activityLevel(6, true), activityLevel(40, true)])
            .toEqual([3, 3, 4, 4]);
    });

    it('columns are weeks from Monday; slots before the first and after the last day are empty', () => {
        // 2026-11-25 is a Wednesday, 2026-12-01 a Tuesday.
        const {weeks, total} = buildActivityWeeks('2026-11-25', '2026-12-01', [
            {day: '2026-11-25', games: 2, visited: true},
            {day: '2026-11-30', games: 0, visited: true},
            {day: '2026-12-01', games: 7, visited: true},
        ]);
        expect(weeks).toHaveLength(2);
        expect(weeks[0].map((c) => c.day)).toEqual([null, null, '2026-11-25', '2026-11-26', '2026-11-27', '2026-11-28', '2026-11-29']);
        expect(weeks[1].map((c) => c.level)).toEqual([1, 4, 0, 0, 0, 0, 0]);
        expect(weeks[1].slice(2).every((c) => c.day === null)).toBe(true);
        expect(total).toBe(9);
    });

    it('a month label goes to the week that holds its first day', () => {
        const {weeks} = buildActivityWeeks('2026-11-25', '2026-12-01', []);
        expect(monthStarts(weeks)).toEqual([{column: 1, month: 11}]);
    });
});

describe('ActivityCalendar', () => {
    afterEach(() => vi.restoreAllMocks());

    it('shows the total and every day with its shade and a tooltip saying how many games', async () => {
        vi.spyOn(profileApi, 'activity').mockResolvedValue({
            from: '2026-11-25', to: '2026-12-01',
            days: [{day: '2026-11-25', games: 1, visited: true}, {day: '2026-11-30', games: 0, visited: true},
                {day: '2026-12-01', games: 3, visited: true}],
        });
        render(<ActivityCalendar username="ps1"/>);
        expect(await screen.findByTestId('activity-total')).toHaveTextContent('4 games in the last year');
        expect(screen.getByRole('img', {name: 'December 1, 2026: 3 games'})).toHaveAttribute('data-level', '3');
        expect(screen.getByRole('img', {name: 'November 25, 2026: 1 game'})).toHaveAttribute('data-level', '2');
        expect(screen.getByRole('img', {name: 'November 30, 2026: on the site, no games'})).toHaveAttribute('data-level', '1');
        expect(screen.getByRole('img', {name: 'November 26, 2026: no games'})).toHaveAttribute('data-level', '0');
        expect(profileApi.activity).toHaveBeenCalledWith('ps1');
    });
});
