// "How we measure the bots' strength" (task 24.3): the "declared / measured ±95 %" table, the run journals, the export of one's own
// games to PGN and the description of the open API.

import {act, fireEvent, render, screen} from '@testing-library/react';
import {MemoryRouter} from 'react-router-dom';
import {afterEach, beforeEach, describe, expect, it, vi} from 'vitest';
import {RUNS_SHOWN, TransparencyPage} from '../TransparencyPage';
import {resetBotCatalogCache} from '../../services/botCatalog';
import {setToken} from '../../services/authToken';

const CATALOG = {
    calibration: {date: '2026-11-16', games: 116},
    historical: [
        {id: 'morphy', declared_rating: 2100, rating: 2143, measured: true, games: 56, ci95: 98,
            live: {rating: 1980, games: 64, offset: 30}},
        {id: 'philidor', declared_rating: 1850, rating: 1850, measured: false, games: 0, ci95: null},
    ],
    archetypes: [{id: 'blunderer', config: {}, declared_rating: 900, rating: 848, measured: true, games: 96, ci95: 109}],
};
const RUNS = {
    calibration: {date: '2026-11-16', games: 116, anchors: [1350, 1600], anchor_movetime_s: 1},
    runs: [
        {name: '2026-11-16_masters.log', date: '2026-11-16', title: 'masters', kind: 'log', size: 6411},
        {name: '2026-11-14_style.pgn', date: '2026-11-14', title: 'style', kind: 'pgn', size: 254127},
    ],
};
const TUNING = {
    entries: [{key: 'archetype:blunderer', created_at: '2026-11-17T12:00:00Z', games: 20, measured: 1012, target: 900,
        randomness: [40, 45], blunder_guard_cp: [200, 220]}],
    rules: {games: 20, drift: 75},
};
const PUBLIC = {
    version: 1, rate_limit: {requests: 60, window_s: 60},
    endpoints: ['/api/v1/public', '/api/v1/public/players/{username}/games.pgn', '/api/v1/public/new-thing',
        '/api/v1/public/openapi.json'],
};

// The moderation report section (task 36.5): an empty period.
const MODERATION = {days: 30, notices: 0, notices_by_reason: {}, automated: {}, decisions: 0, decisions_by_action: {},
    appeals_filed: 0, appeals_upheld: 0, median_hours_to_decision: null};

function stub(pgn = '[Event "a"]\n\n1. e4 *\n\n[Event "b"]\n\n1. d4 *\n') {
    const calls: [string, RequestInit | undefined][] = [];
    vi.stubGlobal('fetch', vi.fn(async (url: string, init?: RequestInit) => {
        const u = String(url);
        calls.push([u, init]);
        if (u.endsWith('/account/games.pgn')) {
            return {ok: true, text: async () => pgn, headers: new Headers({'X-Total-Count': pgn ? '2' : '0'})} as Response;
        }
        if (u.includes('/calibration/runs/')) return {ok: true, text: async () => '[1/2] morphy — anchor:1850: 1-0'} as Response;
        const body = u.endsWith('/bots/catalog') ? CATALOG : u.endsWith('/calibration/runs') ? RUNS
            : u.endsWith('/bots/tuning-log') ? TUNING : u.includes('/moderation/transparency') ? MODERATION : PUBLIC;
        return {ok: true, json: async () => body} as Response;
    }));
    return calls;
}

const renderPage = () => act(async () => {
    render(<MemoryRouter><TransparencyPage username="misha"/></MemoryRouter>);
});

beforeEach(() => {
    resetBotCatalogCache();
    vi.stubGlobal('URL', Object.assign(URL, {createObjectURL: vi.fn(() => 'blob:x'), revokeObjectURL: vi.fn()}));
});
afterEach(() => {
    vi.unstubAllGlobals();
    setToken(null);
});

describe('transparency', () => {
    it('the self-play tuning journal (task 32.3): what was measured and how the sliders moved', async () => {
        stub();
        await renderPage();
        const row = screen.getByTestId('tuning-archetype:blunderer');
        expect(row).toHaveTextContent('1012 vs 900 (20 games)');
        expect(row).toHaveTextContent('40 → 45');
        expect(row).toHaveTextContent('200 → 220');
        expect(screen.getByTestId('transparency-tuning')).toHaveTextContent('After 20 games');
    });

    it('a broken tuning log or API answer is left out, the rest of the page stays (task 48.16)', async () => {
        stub();
        const good = vi.mocked(fetch).getMockImplementation()!;
        vi.mocked(fetch).mockImplementation(async (input, init) => {
            const u = String(input);
            if (u.endsWith('/bots/tuning-log')) return {ok: true, status: 200, json: async () => ({...TUNING, entries: null})} as Response;
            if (u.endsWith('/public')) return {ok: true, status: 200, json: async () => ({...PUBLIC, endpoints: 'all'})} as Response;
            return good(input, init);
        });
        await renderPage();
        expect(screen.queryByTestId('tuning-archetype:blunderer')).toBeNull();
        expect(screen.getByText('2026-11-16_masters.log')).toBeInTheDocument();
    });

    it('on a phone each journal row is a short card: its values carry their column names (visual pass, step 24)', async () => {
        stub();
        await renderPage();
        expect(screen.getByTestId('tuning-table')).toHaveClass('data-table-stack');
        const labels = Array.from(screen.getByTestId('tuning-archetype:blunderer').querySelectorAll('td[data-label]'))
            .map((cell) => cell.getAttribute('data-label'));
        expect(labels).toEqual(['In play vs declared', 'Randomness', 'Move window']);
    });

    it('bot memory: rating by games with people and a strength correction (task 32.1)', async () => {
        stub();
        await renderPage();
        expect(screen.getByTestId('live-morphy')).toHaveTextContent('1980 (64)');
        expect(screen.getByTestId('live-morphy')).toHaveTextContent('correction +30');
        expect(screen.getByTestId('live-philidor')).toHaveTextContent('—');
        expect(screen.getByTestId('transparency-memory')).toHaveTextContent('Bots also learn from their games');
    });

    it('the table: measured ones — with the error and the number of games, the others — "declared"; sorted by strength', async () => {
        stub();
        await renderPage();
        const morphy = screen.getByTestId('strength-morphy');
        expect(morphy).toHaveTextContent('Paul Charles Morphy');
        expect(morphy).toHaveTextContent('2143 ±98');
        expect(morphy).toHaveTextContent('measured');
        const philidor = screen.getByTestId('strength-philidor');
        expect(philidor).toHaveTextContent('1850');
        expect(philidor).toHaveTextContent('declared');
        expect(philidor).not.toHaveTextContent('±');
        expect(screen.getByTestId('strength-archetype:blunderer')).toHaveTextContent('Gaper');
        const order = Array.from(document.querySelectorAll('[data-testid^="strength-"]')).map((row) => row.getAttribute('data-testid'));
        expect(order).toEqual(['strength-morphy', 'strength-philidor', 'strength-archetype:blunderer']);
        expect(screen.getByTestId('transparency-meta')).toHaveTextContent('116 games. Measured: 2 of 3 bots.');
        expect(screen.getByText(/limited to a fixed strength \(1350, 1600\)/)).toBeInTheDocument();
    });

    it('the run journal opens on the page, the PGN — only as a link', async () => {
        const calls = stub();
        await renderPage();
        expect(screen.queryByTestId('run-show-2026-11-14_style.pgn')).toBeNull();
        await act(async () => fireEvent.click(screen.getByTestId('run-show-2026-11-16_masters.log')));
        expect(screen.getByTestId('run-text')).toHaveTextContent('morphy — anchor:1850: 1-0');
        expect(calls.some(([u]) => u.endsWith('/calibration/runs/2026-11-16_masters.log'))).toBe(true);
        await act(async () => fireEvent.click(screen.getByTestId('run-show-2026-11-16_masters.log')));
        expect(screen.queryByTestId('run-text')).toBeNull();
    });

    it('the newest match logs first, the rest behind "Show all" (visual pass, step 23)', async () => {
        stub();
        const served = globalThis.fetch;
        const many = Array.from({length: RUNS_SHOWN + 3}, (_, i) => ({
            name: `2026-12-${String(20 - i).padStart(2, '0')}_run.log`, date: '2026-12-01', title: 'run', kind: 'log', size: 2048}));
        vi.stubGlobal('fetch', vi.fn(async (url: string, init?: RequestInit) => (String(url).endsWith('/calibration/runs')
            ? {ok: true, json: async () => ({...RUNS, runs: many})} as Response : served(url, init))));
        await renderPage();
        expect(screen.getAllByTestId(/^run-show-/)).toHaveLength(RUNS_SHOWN);
        expect(screen.getByTestId('run-show-2026-12-20_run.log')).toBeInTheDocument();
        expect(screen.queryByTestId('run-show-2026-12-12_run.log')).toBeNull();
        fireEvent.click(screen.getByTestId('runs-more'));
        expect(screen.getAllByTestId(/^run-show-/)).toHaveLength(RUNS_SHOWN + 3);
        expect(screen.queryByTestId('runs-more')).toBeNull();
    });

    it('the open API: the limit and addresses with explanations; an unknown address — without an explanation', async () => {
        stub();
        await renderPage();
        expect(screen.getByTestId('transparency-api-limit')).toHaveTextContent('Limit: 60 requests per 60 s');
        expect(screen.getByText('GET /api/v1/public/players/{username}/games.pgn').parentElement).toHaveTextContent('the same games as one PGN file');
        expect(screen.getByText('GET /api/v1/public/new-thing').parentElement?.children).toHaveLength(1);
        // The OpenAPI description (task 38.2) is a link that opens the document itself.
        const openapi = screen.getByTestId('transparency-openapi');
        expect(openapi.getAttribute('href')).toMatch(/\/api\/v1\/public\/openapi\.json$/);
        expect(openapi.parentElement).toHaveTextContent('OpenAPI 3 description');
    });

    it('own games: without a login — a hint instead of the button, we do not go to the server for games', async () => {
        const calls = stub();
        await renderPage();
        expect(screen.queryByTestId('transparency-export')).toBeNull();
        expect(screen.getByTestId('transparency-data')).toHaveTextContent('Log in to download your games.');
        expect(calls.some(([u]) => u.endsWith('/account/games.pgn'))).toBe(false);
    });

    it('games export: a request with a token and the number of games; empty — a message without a file', async () => {
        setToken('jwt');
        const calls = stub();
        await renderPage();
        await act(async () => fireEvent.click(screen.getByTestId('transparency-export')));
        const call = calls.find(([u]) => u.endsWith('/account/games.pgn'));
        expect(call?.[1]?.headers).toMatchObject({Authorization: 'Bearer jwt'});
        expect(screen.getByTestId('transparency-export-note')).toHaveTextContent('Games in the file: 2.');
        expect(URL.createObjectURL).toHaveBeenCalledTimes(1);

        stub('');
        await act(async () => fireEvent.click(screen.getByTestId('transparency-export')));
        expect(screen.getByTestId('transparency-export-note')).toHaveTextContent('You have no finished games yet.');
        expect(URL.createObjectURL).toHaveBeenCalledTimes(1);
    });

    it('the moderation report (task 36.5): an empty period says no report was decided', async () => {
        stub();
        await renderPage();
        expect(screen.getByTestId('transparency-moderation')).toHaveTextContent('Moderation report');
        expect(await screen.findByText('No report was decided in this period.')).toBeInTheDocument();
    });
});
