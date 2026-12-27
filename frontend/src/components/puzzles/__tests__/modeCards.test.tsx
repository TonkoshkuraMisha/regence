// The puzzle page's mode cards (task 48.31, step 8): each mode that serves positions shows one the server sends
// (/puzzles/previews), from the side that solves it; "By rating" and "Timed" show their emblem; while the positions load a
// previewed card keeps its diagram place empty, and without them the emblems come (a refusal, a position that does not
// draw); the positions are asked each time the cards come back, not while a puzzle is on the board; each card names its
// action, and the column widens for the cards and narrows back to the board's width with a puzzle.

import {act, fireEvent, render, screen, waitFor, within} from '@testing-library/react';
import {MemoryRouter, Route, Routes} from 'react-router-dom';
import {afterEach, beforeEach, describe, expect, it, vi} from 'vitest';
import PuzzlesPage from '../PuzzlesPage';
import {MODE_ACTIONS, PREVIEWED_MODES} from '../puzzleModes';
import type {Mode} from '../puzzleModes';
import {resetThemeRegistryCache} from '../../../services/themes';
import {clearToken, setToken} from '../../../services/authToken';

// A bishop ending seen from Black, the side that solves it: eight pieces.
const DAILY = {fen: '8/8/4k3/2p4p/2b1P2P/1P2K3/8/8 b - - 0 42', color: 'black'};
const PREVIEWS = {
    daily: DAILY,
    themes: {fen: '8/1p2Ppk1/5qp1/2P5/8/7P/6PK/8 w - - 0 39', color: 'white'},
    save: {fen: 'r2qk1r1/1pp1npbp/p1n1p2B/3pP2p/3P4/2PB1N1P/PP3P2/RN1QK1R1 b Qq - 3 12', color: 'black'},
    drills: {fen: '4rkn1/8/6K1/8/3B4/8/4Q3/8 w - - 0 1', color: 'white'},
    defense: {fen: '8/8/4p3/5pp1/3P3p/1p2NPk1/1P2K1P1/8 w - - 2 44', color: 'white'},
    personal: {fen: 'r1bqkbnr/pppp1ppp/8/4p3/2BnP3/5N2/PPPP1PPP/RNBQK2R w KQkq - 4 4', color: 'white'},
};
const PUZZLE = {
    id: 7, fen: '4r1k1/5ppp/8/8/8/8/3R1PPP/3R2K1 b - - 0 1', first_move: 'e8e2', rating: 1480,
    themes: ['back_rank_mate'], color: 'white', solution_length: 2,
};
const PROFILE = {rating: 1500, games: 0, streak: 0, best: {'3': 0, '5': 0}, history: []};
const TRAINING = {window: 10, pass: 8, themes: []};

/** Answers the page's requests; `previews` is the answer to /puzzles/previews (a promise to hold or fail it), with `status`. */
function stub(previews: () => Promise<unknown>, status = 200) {
    const calls: { url: string; headers: Record<string, string> }[] = [];
    vi.stubGlobal('fetch', vi.fn(async (input: string | URL | Request, init?: RequestInit) => {
        const url = String(input);
        calls.push({url, headers: (init?.headers ?? {}) as Record<string, string>});
        const body = url.endsWith('/puzzles/previews') ? await previews()
            : url.includes('/themes') ? {sections: [], themes: []}
                : url.endsWith('/puzzles/me') ? PROFILE
                    : url.endsWith('/puzzles/training') ? TRAINING
                    : url.includes('/puzzles/next') || url.includes('/puzzles/train?') ? PUZZLE : {};
        const answer = url.endsWith('/puzzles/previews') ? status : 200;
        return {ok: answer < 400, status: answer, json: async () => body} as Response;
    }));
    return calls;
}

/** The page at /puzzles; `state` is the route entry's state (the daily warm-up's jump to a training). */
function renderPage(state: unknown = null) {
    return render(
        <MemoryRouter initialEntries={[{pathname: '/puzzles', state}]}>
            <Routes><Route path="/puzzles" element={<PuzzlesPage/>}/></Routes>
        </MemoryRouter>,
    );
}

const card = (mode: Mode) => screen.getByTestId(`puzzle-mode-${mode}`);

beforeEach(() => {
    setToken('jwt');
    vi.useFakeTimers({shouldAdvanceTime: true});
    resetThemeRegistryCache();
});
afterEach(() => {
    vi.useRealTimers();
    vi.unstubAllGlobals();
    localStorage.clear();
});

describe('Puzzle mode cards', () => {
    it('show the position each mode serves, from the side that solves it, and an emblem for By rating and Timed', async () => {
        stub(async () => ({previews: PREVIEWS}));
        renderPage();
        await waitFor(() => expect(within(card('daily')).getByTestId('mini-diagram')).toBeInTheDocument());
        const daily = within(card('daily')).getByTestId('mini-diagram');
        expect(daily).toHaveAttribute('data-orientation', 'black');
        expect(daily.querySelectorAll('img')).toHaveLength(8);
        for (const mode of PREVIEWED_MODES) {
            expect(within(card(mode)).getByTestId('mini-diagram'))
                .toHaveAttribute('data-orientation', PREVIEWS[mode as keyof typeof PREVIEWS].color);
        }
        for (const mode of ['rated', 'timed'] as const) {
            expect(within(card(mode)).queryByTestId('mini-diagram')).toBeNull();
            expect(within(card(mode)).getByTestId('diagram-slot').childElementCount).toBe(1);  // the mode's glyph
        }
    });

    it('name what choosing does; the chosen card holds the real start button instead', async () => {
        stub(async () => ({previews: PREVIEWS}));
        renderPage();
        await screen.findByTestId('puzzle-mode-cards');
        expect(within(card('rated')).getByTestId('puzzle-next')).toBeInTheDocument();
        expect(within(card('rated')).queryByTestId('puzzle-mode-action')).toBeNull();
        for (const mode of ['daily', 'timed', 'themes', 'drills', 'defense', 'save', 'personal'] as const) {
            expect(within(card(mode)).getByTestId('puzzle-mode-action'))
                .toHaveTextContent(MODE_ACTIONS[mode] === 'start' ? 'Start' : 'Open');
        }
        expect(within(card('daily')).getByTestId('puzzle-mode-action')).toHaveTextContent('Start');
        expect(within(card('themes')).getByTestId('puzzle-mode-action')).toHaveTextContent('Open');
    });

    it('keep the diagram place empty while the positions load, and show the emblems when they do not come', async () => {
        let fail: (reason: unknown) => void = () => undefined;
        stub(() => new Promise((_, reject) => {
            fail = reject;
        }));
        renderPage();
        await screen.findByTestId('puzzle-mode-cards');
        expect(within(card('daily')).getByTestId('diagram-slot').childElementCount).toBe(0);
        expect(within(card('rated')).getByTestId('diagram-slot').childElementCount).toBe(1);
        await act(async () => {
            fail(new TypeError('Failed to fetch'));
        });
        await waitFor(() => expect(within(card('daily')).getByTestId('diagram-slot').childElementCount).toBe(1));
        expect(screen.queryByRole('alert')).toBeNull();  // a missing preview is no error for the player
    });

    it('show the emblems when the server refuses the positions, and an emblem for a position that does not draw', async () => {
        stub(async () => ({detail: {code: 'internal_error'}}), 500);
        const {unmount} = renderPage();
        await waitFor(() => expect(within(card('daily')).getByTestId('diagram-slot').childElementCount).toBe(1));
        expect(screen.queryByRole('alert')).toBeNull();
        unmount();
        vi.unstubAllGlobals();
        stub(async () => ({previews: {...PREVIEWS, daily: {fen: 'not a position', color: 'white'}}}));
        renderPage();
        await waitFor(() => expect(within(card('themes')).getByTestId('mini-diagram')).toBeInTheDocument());
        expect(within(card('daily')).queryByTestId('mini-diagram')).toBeNull();
        expect(within(card('daily')).getByTestId('diagram-slot').childElementCount).toBe(1);  // the card keeps its shape
    });

    it('ask for the positions again each time the cards come back, and not while a puzzle is on the board', async () => {
        const calls = stub(async () => ({previews: PREVIEWS}));
        const asked = () => calls.filter((call) => call.url.endsWith('/puzzles/previews')).length;
        renderPage({train: {theme: 'fork', blind: false}});
        await screen.findByTestId('training-back');
        await act(async () => {
            await vi.advanceTimersByTimeAsync(600);
        });
        const onTheBoard = asked();
        expect(onTheBoard).toBeLessThanOrEqual(1);  // at most the one asked before the jump's puzzle came
        await act(async () => {
            fireEvent.click(screen.getByTestId('training-back'));
        });
        await waitFor(() => expect(within(card('daily')).getByTestId('mini-diagram')).toBeInTheDocument());
        expect(asked()).toBe(onTheBoard + 1);
    });

    it('widen the column for the cards and put a puzzle on the main board (task 48.40)', async () => {
        stub(async () => ({previews: PREVIEWS}));
        renderPage();
        const cards = await screen.findByTestId('puzzle-mode-cards');
        expect(cards.parentElement?.className).toContain('lg:w-[min(100%_-_22rem,760px)]');
        await act(async () => {
            fireEvent.click(screen.getByTestId('puzzle-next'));
        });
        await act(async () => {
            await vi.advanceTimersByTimeAsync(600);
        });
        // The owner's decision of 27.12.2026 (task 48.40): a puzzle is solved on the main board of a game, not in a
        // narrower column of its own.
        const board = document.querySelector('[data-square="e2"]') as HTMLElement;
        expect(board.closest('[data-testid="board-column"]')).not.toBeNull();
        expect(board.closest('[data-main-board="true"]')).not.toBeNull();
        expect(screen.queryByTestId('puzzle-mode-cards')).toBeNull();
    });

    it('show a guest the positions of the guest modes, asked with the guest id', async () => {
        clearToken();
        const calls = stub(async () => ({previews: {daily: DAILY, themes: PREVIEWS.themes, save: PREVIEWS.save}}));
        renderPage();
        await waitFor(() => expect(within(card('save')).getByTestId('mini-diagram')).toBeInTheDocument());
        for (const mode of ['daily', 'themes'] as const) expect(within(card(mode)).getByTestId('mini-diagram')).toBeInTheDocument();
        expect(screen.queryByTestId('puzzle-mode-drills')).toBeNull();
        const asked = calls.find((call) => call.url.endsWith('/puzzles/previews'));
        expect(asked?.headers['X-Guest-Id']).toMatch(/^[0-9a-f-]{36}$/);
    });
});
