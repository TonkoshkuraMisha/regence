// The activity calendar of a profile (owner request 01.12.2026): the pure layout rules of activityGrid.ts - week columns
// from Monday, empty slots outside the period, shade levels and month starts - and the real path through the component:
// the data of GET /profile/{username}/activity become shaded days with tooltips and a total.

import {fireEvent, render, screen} from '@testing-library/react';
import {afterEach, describe, expect, it, vi} from 'vitest';
import {activityLevel, buildActivityWeeks, monthStarts, recentDays, recentWeeks} from '../activityGrid';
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

describe('recentWeeks', () => {
    it('keeps the newest weeks and counts only their games', () => {
        const {weeks} = buildActivityWeeks('2026-11-02', '2026-11-29', [
            {day: '2026-11-03', games: 4, visited: true}, {day: '2026-11-20', games: 2, visited: true},
            {day: '2026-11-29', games: 1, visited: true}]);
        const recent = recentWeeks(weeks, 2);
        expect(recent.weeks).toHaveLength(2);
        expect(recent.weeks[0][0].day).toBe('2026-11-16');
        expect(recent.total).toBe(3);
    });
});

describe('ActivityCalendar', () => {
    afterEach(() => {
        vi.restoreAllMocks();
        localStorage.clear();
    });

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
        // An older server sends no runs: no stats row instead of "undefined days".
        expect(screen.queryByTestId('activity-stats')).toBeNull();
    });

    const quarter = () => vi.spyOn(profileApi, 'activity').mockResolvedValue({
        from: '2025-11-26', to: '2026-12-01',
        days: [{day: '2026-01-15', games: 9, visited: true}, {day: '2026-11-30', games: 2, visited: true},
            {day: '2026-12-01', games: 3, visited: true}],
        today_games: 3, streak: 2, best_streak: 5,
    });

    it('the hall starts with a two-line strip: the quarter, today, two weeks of days and the runs (owner 19.12)', async () => {
        quarter();
        render(<ActivityCalendar username="ps1" compact/>);
        const stats = await screen.findByTestId('activity-stats');
        expect(stats).toHaveTextContent('2 days in a row');
        expect(stats).toHaveTextContent('best: 5 days');
        expect(screen.getByTestId('activity-calendar')).toHaveTextContent('3 games today');
        expect(screen.getByTestId('activity-total')).toHaveTextContent('5 games in the last 3 months');
        // Fourteen days ending today, not the 13-week grid.
        const days = Array.from(document.querySelectorAll('[data-day]')).map((cell) => cell.getAttribute('data-day'));
        expect(days).toHaveLength(14);
        expect(days.at(-1)).toBe('2026-12-01');
        expect(screen.getByRole('img', {name: 'December 1, 2026: 3 games'})).toHaveAttribute('data-level', '3');
        expect(screen.getByTestId('activity-toggle')).toHaveAttribute('aria-expanded', 'false');
    });

    it('a click opens the last quarter, and the choice is remembered for the next visit', async () => {
        quarter();
        const {unmount} = render(<ActivityCalendar username="ps1" compact/>);
        fireEvent.click(await screen.findByTestId('activity-toggle'));
        expect(screen.getByTestId('activity-toggle')).toHaveAttribute('aria-expanded', 'true');
        // Thirteen weeks: January is outside, so neither its cell nor its games are shown.
        expect(document.querySelectorAll('[data-day]').length).toBeGreaterThan(14);
        expect(document.querySelectorAll('[data-day]').length).toBeLessThanOrEqual(13 * 7);
        expect(screen.queryByRole('img', {name: /January 15, 2026/})).toBeNull();
        expect(screen.getByTestId('activity-stats')).toHaveTextContent('3 games today');
        unmount();
        render(<ActivityCalendar username="ps1" compact/>);
        expect(await screen.findByTestId('activity-toggle')).toHaveAttribute('aria-expanded', 'true');
        fireEvent.click(screen.getByTestId('activity-toggle'));
        expect(localStorage.getItem('regence_hall_calendar_open')).toBe('0');
    });

    it('recentDays: the newest days of the grid, oldest first, without the empty slots', () => {
        const {weeks} = buildActivityWeeks('2026-11-25', '2026-12-01', []);
        expect(recentDays(weeks, 3).map((c) => c.day)).toEqual(['2026-11-29', '2026-11-30', '2026-12-01']);
        expect(recentDays(weeks, 30)).toHaveLength(7);
    });
});
