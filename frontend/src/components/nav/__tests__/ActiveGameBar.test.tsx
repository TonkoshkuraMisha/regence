// --- FILE: frontend/src/components/nav/__tests__/ActiveGameBar.test.tsx ---
// The bar "your game is on" (task 48.24, step 1): shown off the board while the server names a live game, gone on the
// board screens and when the game ends, asked again every ACTIVE_GAME_POLL_MS.
import {act, render, screen} from '@testing-library/react';
import {MemoryRouter} from 'react-router-dom';
import {afterEach, beforeEach, describe, expect, it, vi} from 'vitest';
import {ACTIVE_GAME_POLL_MS, ActiveGameBar, onBoardScreen} from '../ActiveGameBar';
import {setToken} from '../../../services/authToken';
import {mockFetchRouter} from '../../../test/mocks';

const LIVE = {active: true, game_id: 5, color: 'white', white_username: 'me', black_username: 'Kosh'};

function renderAt(path: string) {
    return render(<MemoryRouter initialEntries={[path]}><ActiveGameBar/></MemoryRouter>);
}

beforeEach(() => {
    setToken('jwt');
    vi.useFakeTimers({shouldAdvanceTime: true});
});
afterEach(() => {
    vi.useRealTimers();
    vi.unstubAllGlobals();
});

describe('ActiveGameBar', () => {
    it('off the board, a live game shows the way back with the opponent\'s name', async () => {
        vi.stubGlobal('fetch', mockFetchRouter({'/profile/games/my-active': () => LIVE}));
        renderAt('/arenas');
        expect(await screen.findByTestId('active-game-bar')).toHaveTextContent('Your game against Kosh is on');
        expect(screen.getByTestId('active-game-back')).toHaveAttribute('href', '/');
    });

    it('the bar is not shown on the board screens and asks nothing there', async () => {
        const fetchMock = mockFetchRouter({'/profile/games/my-active': () => LIVE});
        vi.stubGlobal('fetch', fetchMock);
        renderAt('/');
        await act(async () => { await vi.advanceTimersByTimeAsync(ACTIVE_GAME_POLL_MS + 100); });
        expect(screen.queryByTestId('active-game-bar')).toBeNull();
        expect(fetchMock).not.toHaveBeenCalled();
        expect(onBoardScreen('/challenge/abc')).toBe(true);
        expect(onBoardScreen('/play/960/live')).toBe(true);
        expect(onBoardScreen('/puzzles')).toBe(false);
    });

    it('a game that ends goes away at the next poll; no game, no bar', async () => {
        let answer: unknown = LIVE;
        vi.stubGlobal('fetch', mockFetchRouter({'/profile/games/my-active': () => answer}));
        renderAt('/puzzles');
        expect(await screen.findByTestId('active-game-bar')).toBeInTheDocument();
        answer = {active: false};
        await act(async () => { await vi.advanceTimersByTimeAsync(ACTIVE_GAME_POLL_MS + 100); });
        expect(screen.queryByTestId('active-game-bar')).toBeNull();
    });

    it('a failed or odd answer hides the bar instead of showing an error', async () => {
        vi.stubGlobal('fetch', mockFetchRouter({'/profile/games/my-active': () => ({something: 'else'})}));
        renderAt('/learn');
        await act(async () => { await vi.advanceTimersByTimeAsync(100); });
        expect(screen.queryByTestId('active-game-bar')).toBeNull();
        expect(screen.queryByRole('alert')).toBeNull();
    });
});
