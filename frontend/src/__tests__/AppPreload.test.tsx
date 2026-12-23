// What is fetched for later waits for the page the player opened (task 48.10): on any page but the board's own, the
// board's chunk - and a guest's sign-in window - is requested only once that page's own chunk has loaded and the browser
// is idle, so on a phone's slow network it does not share the line with the page. (On "/" the board is the page: the App
// tests of the board key and the menus see it mounted there.)

import {act, cleanup, render, screen, waitFor} from '@testing-library/react';
import {MemoryRouter} from 'react-router-dom';
import {afterEach, beforeEach, describe, expect, it, vi} from 'vitest';

const fetched = vi.hoisted(() => ({board: false, signIn: false}));
// The leaderboard page's chunk "downloads" until the test lets it arrive.
const page = vi.hoisted(() => {
    let arrive = () => {};
    const arrived = new Promise<void>((resolve) => { arrive = resolve; });
    return {arrived, arrive: () => arrive()};
});

vi.mock('../components/Chessboard', () => {
    fetched.board = true;
    return {default: () => <div data-testid="board-probe"/>};
});
vi.mock('../components/AuthModal', () => {
    fetched.signIn = true;
    return {default: () => null};
});
vi.mock('../components/Leaderboard', async () => {
    await page.arrived;
    return {default: () => <h1 data-testid="leaderboard-page">leaderboard</h1>};
});
vi.mock('../services/gameSocket', () => ({
    gameSocket: {connect: vi.fn(), setBoard: vi.fn(), setLiveGame: vi.fn(), disconnect: vi.fn(), send: vi.fn(), on: vi.fn(), off: vi.fn()},
}));

beforeEach(() => {
    // A guest: the refresh cookie restores nothing, every other address answers with an empty list.
    vi.stubGlobal('fetch', vi.fn(async (input: string | URL | Request) => {
        const refresh = String(input).includes('/auth/refresh');
        return {ok: !refresh, status: refresh ? 401 : 200, json: async () => (refresh ? {} : []), text: async () => ''} as Response;
    }));
    // The browser is idle at once (jsdom has no requestIdleCallback; the client's fallback waits two seconds).
    vi.stubGlobal('requestIdleCallback', (work: () => void) => window.setTimeout(work, 0));
    vi.stubGlobal('cancelIdleCallback', (id: number) => window.clearTimeout(id));
});

afterEach(() => {
    cleanup();                  // the App's idle requests are cancelled while the stubs above still stand
    vi.unstubAllGlobals();
});

describe('chunks fetched for later', () => {
    it('another page first: the board and the sign-in window wait until that page is shown', async () => {
        const {default: App} = await import('../App');
        render(<MemoryRouter initialEntries={['/leaderboard']}><App/></MemoryRouter>);
        await waitFor(() => expect(screen.getByTestId('page-loading')).toBeInTheDocument());

        // The page's chunk is still on its way and the browser has been idle for a while: nothing else is requested.
        await act(async () => { await new Promise((resolve) => window.setTimeout(resolve, 50)); });
        expect(fetched.board).toBe(false);
        expect(fetched.signIn).toBe(false);

        page.arrive();
        expect(await screen.findByTestId('leaderboard-page')).toBeInTheDocument();
        await waitFor(() => expect(fetched.board).toBe(true));
        expect(fetched.signIn).toBe(true);
        expect(screen.queryByTestId('board-probe')).toBeNull();     // fetched for later, not shown
    });
});
