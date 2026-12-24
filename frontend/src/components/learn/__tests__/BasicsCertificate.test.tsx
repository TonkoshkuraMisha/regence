// The chess basics certificate page (task 53.8) through the client's path: the progress and the own profile from the
// server, the sheet with the nick, the sections and the date, what is left, and a guest.

import {act, render, screen} from '@testing-library/react';
import {MemoryRouter} from 'react-router-dom';
import {afterEach, beforeEach, describe, expect, it, vi} from 'vitest';
import {BasicsCertificatePage} from '../BasicsCertificate';
import {BASICS, progressId} from '../../../content/basics/levels';
import {setToken} from '../../../services/authToken';

const SECTION_TITLES = ['Rook', 'Bishop', 'Queen', 'Knight', 'King and pawn', 'Capturing', 'Check and mate', 'Special moves'];

/** The server: every section completed (the last on 20 December) unless `open` names sections not completed. */
function stubServer(open: string[] = []) {
    const fetchSpy = vi.fn(async (url: string) => {
        const path = String(url);
        const body = path.includes('/profile/me') ? {id: 7, username: 'alice', email: null, blitz_rating: 1200}
            : BASICS.map((section, i) => {
                const done = !open.includes(section.id);
                return {lesson_id: progressId(section.id), step: section.levels.length - 1, steps_total: section.levels.length,
                    completed: done, exam_score: null, exam_total: null,
                    completed_at: done ? `2026-12-${String(10 + i + (i === 3 ? 10 : 0)).padStart(2, '0')}T10:00:00Z` : null};
            });
        return {ok: true, status: 200, json: async () => body} as Response;
    });
    vi.stubGlobal('fetch', fetchSpy);
    return fetchSpy;
}

async function openPage() {
    await act(async () => render(<MemoryRouter><BasicsCertificatePage/></MemoryRouter>));
}

beforeEach(() => setToken('jwt'));
afterEach(() => {
    vi.unstubAllGlobals();
    setToken(null);
});

describe('The chess basics certificate', () => {
    it('names the player, every section and the day the last one was completed', async () => {
        stubServer();
        await openPage();
        const sheet = screen.getByTestId('basics-certificate');
        expect(sheet.querySelector('svg')!.getAttribute('aria-label')).toBe('Certificate');
        expect(sheet).toHaveTextContent('alice');
        expect(sheet).toHaveTextContent('Chess basics');
        expect(screen.getAllByTestId('basics-certificate-section').map((node) => node.textContent)).toEqual(SECTION_TITLES);
        // The knight section (the 4th) was completed last, on 23 December.
        expect(screen.getByTestId('basics-certificate-date')).toHaveTextContent(/December 23(rd)?, 2026/);
        expect(screen.queryByTestId('basics-certificate-left')).toBeNull();
    });

    it('stands every section in one of the two columns, above the date', async () => {
        stubServer();
        await openPage();
        const rows = screen.getAllByTestId('basics-certificate-section');
        const xs = new Set(rows.map((node) => node.getAttribute('x')));
        const ys = rows.map((node) => Number(node.getAttribute('y')));
        expect(xs.size).toBe(2);
        expect([...xs].every((x) => Number.isFinite(Number(x)))).toBe(true);
        // The date stands at least one row step below the last section, so the list never overprints it.
        const dateY = Number(screen.getByTestId('basics-certificate-date').getAttribute('y'));
        expect(dateY - Math.max(...ys)).toBeGreaterThanOrEqual(ys[1] - ys[0]);
    });

    it('a failed load says so, and "Try again" brings the sheet', async () => {
        const answer = stubServer();
        const working = answer.getMockImplementation()!;
        answer.mockImplementationOnce(async () => ({ok: false, status: 503, json: async () => ({})} as Response));
        await openPage();
        expect(screen.getByTestId('basics-certificate-failed')).toBeInTheDocument();
        expect(screen.queryByTestId('basics-certificate')).toBeNull();
        answer.mockImplementation(working);
        await act(async () => screen.getByTestId('basics-certificate-failed-retry').click());
        expect(screen.getByTestId('basics-certificate')).toHaveTextContent('alice');
        expect(screen.queryByTestId('basics-certificate-failed')).toBeNull();
    });

    it('says how many sections are left instead of the sheet', async () => {
        stubServer(['special', 'capture']);
        await openPage();
        expect(screen.getByTestId('basics-certificate-left')).toHaveTextContent('Sections left: 2.');
        expect(screen.queryByTestId('basics-certificate')).toBeNull();
    });

    it('asks a guest to sign in and asks nothing of the server', async () => {
        setToken(null);
        const fetchSpy = stubServer();
        await openPage();
        expect(screen.getByTestId('guest-notice')).toBeInTheDocument();
        expect(screen.queryByTestId('basics-certificate')).toBeNull();
        expect(screen.queryByTestId('basics-certificate-left')).toBeNull();
        expect(fetchSpy).not.toHaveBeenCalled();
    });
});
