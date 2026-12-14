// Achievements and the club title in the profile (task 17.6).

import {fireEvent, render, screen} from '@testing-library/react';
import {MemoryRouter} from 'react-router-dom';
import {afterEach, describe, expect, it, vi} from 'vitest';
import {Achievements} from '../Achievements';

afterEach(() => vi.unstubAllGlobals());

describe('achievements', () => {
    it('the title, unlocked first, progress for locked ones', async () => {
        const fetchMock = vi.fn(async () => ({
            ok: true, json: async () => ({
                title: 'amateur',
                achievements: [
                    {code: 'wins_10', target: 10, progress: 3, earned_at: null, new: false},
                    {code: 'first_game', target: 1, progress: 1, earned_at: '2026-11-15T00:00:00Z', new: true},
                ],
            }),
        } as Response));
        vi.stubGlobal('fetch', fetchMock);
        render(<MemoryRouter><Achievements username="magnus"/></MemoryRouter>);
        expect(await screen.findByTestId('club-title')).toHaveTextContent('Amateur');
        expect(String((fetchMock.mock.calls as unknown as [string][])[0][0])).toContain('/profile/magnus/achievements');
        const items = screen.getAllByRole('listitem');
        expect(items[0]).toHaveTextContent('First game');
        expect(items[0]).toHaveTextContent('new!');
        expect(items[1]).toHaveTextContent('3 of 10');
    });

    it('shows the locked ones nearest to done; the rest are one tap away (visual pass, step 17)', async () => {
        const locked = ['wins_10', 'wins_100', 'puzzles_100', 'puzzles_1000', 'lessons_10', 'arena_regular'].map((code, i) =>
            ({code, target: 10, progress: i === 4 ? 9 : i, earned_at: null, new: false}));
        vi.stubGlobal('fetch', vi.fn(async () => ({
            ok: true, json: async () => ({title: 'amateur', achievements: [
                {code: 'first_game', target: 1, progress: 1, earned_at: '2026-11-15T00:00:00Z', new: false}, ...locked]}),
        } as Response)));
        render(<MemoryRouter><Achievements username="magnus"/></MemoryRouter>);
        await screen.findByTestId('club-title');

        const shown = () => screen.getAllByRole('listitem').map((item) => item.getAttribute('data-testid'));
        expect(shown()).toEqual(['ach-first_game', 'ach-lessons_10', 'ach-arena_regular', 'ach-puzzles_1000', 'ach-puzzles_100']);
        fireEvent.click(screen.getByTestId('ach-toggle'));
        expect(shown()).toHaveLength(7);
        expect(screen.getByTestId('ach-toggle')).toHaveTextContent('Show fewer');
    });
});
