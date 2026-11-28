// The puzzle page for a guest (task 23.7, owner decision 28.11.2026): only the guest modes are offered (by rating, the
// daily puzzle, themes, "Save the game"), requests carry the browser's guest id instead of a token, the solver profile is
// not asked for, a solved puzzle shows no rating change but a sign-in note, and a mode that needs an account (entered
// through the route state, as from the menu) asks for sign-in instead of opening.

import {act, fireEvent, render, screen} from '@testing-library/react';
import {MemoryRouter, Route, Routes} from 'react-router-dom';
import {afterEach, beforeEach, describe, expect, it, vi} from 'vitest';
import PuzzlesPage from '../PuzzlesPage';
import {resetThemeRegistryCache} from '../../../services/themes';
import {clearToken} from '../../../services/authToken';
import {GUEST_ID_HEADER, guestId} from '../../../services/guestId';
import {SIGN_IN_REQUEST_EVENT} from '../../../services/signInRequest';

// Black deflects the rook: ...Re2, then Rd8+ Re8 Rxe8#.
const PUZZLE = {
    id: 7, fen: '4r1k1/5ppp/8/8/8/8/3R1PPP/3R2K1 b - - 0 1', first_move: 'e8e2', rating: 1480,
    themes: ['back_rank_mate'], color: 'white', solution_length: 2,
};
const REGISTRY = {sections: ['F'], themes: [
    {code: 'back_rank_mate', section: 'F', parent: null, sources: ['D', 'L'], minimums: [25, 25, 20, 15]},
]};
const GUEST_RESULT = {solved: true, rating_before: null, rating_after: null, delta: 0, streak: 0, themes: [], run: null,
    training: null, guest: true};

function stub() {
    const calls: { url: string; headers: Record<string, string> }[] = [];
    vi.stubGlobal('fetch', vi.fn(async (input: string | URL | Request, init?: RequestInit) => {
        const url = String(input);
        calls.push({url, headers: (init?.headers ?? {}) as Record<string, string>});
        const body = url.includes('/themes') ? REGISTRY
            : url.includes('/move') ? {correct: true, done: true, reply: null, solution: null, result: GUEST_RESULT}
                : PUZZLE;
        return {ok: true, status: 200, json: async () => body} as Response;
    }));
    return calls;
}

function renderPage(state?: unknown) {
    return render(
        <MemoryRouter initialEntries={[{pathname: '/puzzles', state}]}>
            <Routes><Route path="/puzzles" element={<PuzzlesPage/>}/></Routes>
        </MemoryRouter>,
    );
}

const square = (name: string) => document.querySelector(`[data-square="${name}"]`) as HTMLElement;

let signInRequests = 0;
const countSignIn = () => {
    signInRequests += 1;
};

beforeEach(() => {
    clearToken();
    signInRequests = 0;
    window.addEventListener(SIGN_IN_REQUEST_EVENT, countSignIn);
    vi.useFakeTimers({shouldAdvanceTime: true});
    resetThemeRegistryCache();
});
afterEach(() => {
    window.removeEventListener(SIGN_IN_REQUEST_EVENT, countSignIn);
    vi.useRealTimers();
    vi.unstubAllGlobals();
    localStorage.clear();
});

describe('PuzzlesPage for a guest', () => {
    it('offers only the guest modes, solves with the guest id and shows a sign-in note instead of a rating change', async () => {
        const calls = stub();
        renderPage();
        await screen.findByTestId('puzzle-mode-rated');
        for (const mode of ['daily', 'themes', 'save']) expect(screen.getByTestId(`puzzle-mode-${mode}`)).toBeInTheDocument();
        for (const mode of ['timed', 'drills', 'defense', 'personal']) {
            expect(screen.queryByTestId(`puzzle-mode-${mode}`)).not.toBeInTheDocument();
        }

        await act(async () => {
            fireEvent.click(screen.getByTestId('puzzle-next'));
        });
        await act(async () => {
            await vi.advanceTimersByTimeAsync(600);
        });
        await act(async () => {
            fireEvent.click(square('d2'));
        });
        await act(async () => {
            fireEvent.click(square('d8'));
        });

        expect(await screen.findByTestId('puzzle-outcome')).toHaveTextContent('Solved!');
        expect(screen.getByTestId('puzzle-outcome')).not.toHaveTextContent(/[+-]\d/);
        expect(screen.getByTestId('guest-notice')).toHaveTextContent(/give no rating/);

        const puzzleCalls = calls.filter((call) => call.url.includes('/puzzles/'));
        expect(puzzleCalls.length).toBeGreaterThan(0);
        expect(puzzleCalls.every((call) => call.headers[GUEST_ID_HEADER] === guestId())).toBe(true);
        expect(calls.some((call) => call.url.endsWith('/puzzles/me'))).toBe(false);
    });

    it('a mode that needs an account, entered from the menu, asks for sign-in and stays on the guest modes', async () => {
        stub();
        renderPage({mode: 'timed'});
        await screen.findByTestId('puzzle-mode-rated');
        expect(signInRequests).toBe(1);
        expect(screen.queryByTestId('puzzle-mode-timed')).not.toBeInTheDocument();
    });

    it('the guest id is a UUID made once and kept', () => {
        const id = guestId();
        expect(id).toMatch(/^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/);
        expect(guestId()).toBe(id);
    });
});
