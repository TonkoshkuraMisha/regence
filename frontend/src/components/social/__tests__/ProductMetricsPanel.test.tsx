// Product metrics panel (task 23.5): the totals and retention as shares, "…" for a day not come yet, and a new period
// asks the server again.

import {act, fireEvent, render, screen} from '@testing-library/react';
import {afterEach, describe, expect, it, vi} from 'vitest';
import {ProductMetricsPanel} from '../ProductMetricsPanel';
import type {ProductMetrics} from '../../../services/moderation';
import {setToken} from '../../../services/authToken';

const DATA: ProductMetrics = {
    retention_days: [1, 7, 30],
    cohorts: [{day: '2026-11-28', registered: 4, activated_fast: 2, activated_day: 3, retained: {1: 1, 7: null, 30: null}}],
    totals: {registered: 4, activated_fast: 2, activated_day: 3, retained: {1: [1, 4], 7: [0, 0], 30: [0, 0]}},
    reached: {game_finished: 3, puzzle_attempt: 1, lesson_completed: 0, tournament_created: 0},
    total_users: 4,
};

afterEach(() => vi.unstubAllGlobals());

describe('ProductMetricsPanel', () => {
    it('shows the shares and asks again for a new period', async () => {
        setToken('jwt');
        const urls: string[] = [];
        vi.stubGlobal('fetch', vi.fn(async (url: string) => {
            urls.push(String(url));
            return {ok: true, status: 200, json: async () => DATA} as Response;
        }));
        render(<ProductMetricsPanel/>);
        expect(await screen.findByTestId('metrics-totals')).toHaveTextContent('Registered: 4. First game within 5 minutes: 50%, within the first day: 75%.');
        expect(screen.getByTestId('metrics-retention')).toHaveTextContent('D1: 25% · D7: — · D30: —');
        expect(screen.getByTestId('metrics-cohorts')).toHaveTextContent('…');
        await act(async () => {
            fireEvent.change(screen.getByTestId('metrics-days'), {target: {value: '90'}});
        });
        expect(urls[urls.length - 1]).toMatch(/\/moderation\/metrics\?days=90$/);
    });
});
