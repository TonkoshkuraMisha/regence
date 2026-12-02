// The public moderation report (task 36.5, DSA): the counts from GET /moderation/transparency, no names; the period
// switch asks the server for the year.

import {act, fireEvent, render, screen} from '@testing-library/react';
import {afterEach, describe, expect, it, vi} from 'vitest';
import {ModerationTransparency} from '../ModerationTransparency';

const REPORT = {
    days: 30, notices: 3, notices_by_reason: {abuse: 2, spam: 1}, automated: {held: 4, cheat_review: 1},
    decisions: 5, decisions_by_action: {warn: 2, hide: 1, dismiss: 2}, appeals_filed: 2, appeals_upheld: 1,
    median_hours_to_decision: 3.5,
};

afterEach(() => vi.unstubAllGlobals());

describe('ModerationTransparency', () => {
    it('shows the counts and asks for the year on the switch', async () => {
        const urls: string[] = [];
        vi.stubGlobal('fetch', vi.fn(async (url: string) => {
            urls.push(String(url));
            return {ok: true, status: 200, json: async () => REPORT} as Response;
        }));
        await act(async () => {
            render(<ModerationTransparency/>);
        });
        const section = screen.getByTestId('moderation-transparency');
        expect(section).toHaveTextContent('Reports from players: 3');
        expect(section).toHaveTextContent('Warnings');
        expect(section).toHaveTextContent('Texts held by the filter');
        expect(section).toHaveTextContent('Half of the reports were decided within 3.5 h.');
        expect(section).toHaveTextContent('Filed: 2. Upheld (decision reversed or mark removed): 1.');
        await act(async () => {
            fireEvent.click(screen.getByRole('button', {name: 'Last year'}));
        });
        expect(urls.at(-1)).toMatch(/\/moderation\/transparency\?days=365$/);
    });
});
