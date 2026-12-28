// --- FILE: frontend/src/components/__tests__/ChessboardGuest.test.tsx ---
// The game hall for a guest (task 23.7, owner decision 28.11.2026): instead of the old "Login required" stub a guest gets
// the hall with a note offering sign-in, plays a bot to the end without saving the game (no /bots/save-game call, the
// status says the game is not saved), sees no ladder tab, and the "with a human" step and accepting a challenge ask for
// sign-in through the window event of services/signInRequest.ts. The bot answers with prepared moves (the /bots/move
// stub); moves are made by clicks through test/boardMoves.ts.

import {act, fireEvent, render, screen, within} from '@testing-library/react';
import {MemoryRouter} from 'react-router-dom';
import {afterEach, beforeEach, describe, expect, it, vi} from 'vitest';
import Chessboard from '../Chessboard';
import {mockFetchRouter} from '../../test/mocks';
import {resetBotCatalogCache} from '../../services/botCatalog';
import {clearToken} from '../../services/authToken';
import {SIGN_IN_REQUEST_EVENT} from '../../services/signInRequest';
import {openBots, openHuman} from '../../test/newGame';
import {playMove} from '../../test/boardMoves';

vi.mock('../../services/gameSocket', () => ({
    gameSocket: {connect: vi.fn(), setBoard: vi.fn(), setLiveGame: vi.fn(), disconnect: vi.fn(), send: vi.fn(), on: vi.fn(), off: vi.fn()},
}));

const replies = [{uci: 'f7f6', san: 'f6'}, {uci: 'g7g5', san: 'g5'}];

function renderHall(queue: unknown[] = []) {
    let call = 0;
    const fetchMock = mockFetchRouter({
        '/profile/matchmaking/queue': () => queue,
        '/profile/games/live': () => [],
        '/bots/move': () => {
            const reply = replies[Math.min(call, replies.length - 1)];
            call += 1;
            return {...reply, fen_after: '', source: 'book', comment: '', thinking_time_ms: 10};
        },
    });
    vi.stubGlobal('fetch', fetchMock);
    render(
        <MemoryRouter initialEntries={['/']}>
            <Chessboard/>
        </MemoryRouter>,
    );
    return fetchMock;
}

const calledPaths = (fetchMock: ReturnType<typeof mockFetchRouter>) =>
    (fetchMock.mock.calls as unknown as [string][]).map(([url]) => String(url));

let signInRequests = 0;
const countSignIn = () => {
    signInRequests += 1;
};

beforeEach(() => {
    resetBotCatalogCache();
    clearToken();
    signInRequests = 0;
    window.addEventListener(SIGN_IN_REQUEST_EVENT, countSignIn);
    vi.useFakeTimers({shouldAdvanceTime: true});
});

afterEach(() => {
    window.removeEventListener(SIGN_IN_REQUEST_EVENT, countSignIn);
    vi.useRealTimers();
    vi.unstubAllGlobals();
    localStorage.clear();
});

describe('the game hall for a guest', () => {
    it('shows the hall with a one-line sign-in note instead of the old stub; the note link asks for sign-in', async () => {
        renderHall();
        const note = await screen.findByTestId('guest-notice');
        expect(note).toHaveTextContent(/playing as a guest/);
        expect(screen.queryByText('Login required')).not.toBeInTheDocument();
        fireEvent.click(within(note).getByRole('button'));
        expect(signInRequests).toBe(1);
    });

    it('a guest plays a bot to mate: the game is not saved and the status says so; there is no ladder tab', async () => {
        const fetchMock = renderHall();
        await openBots();
        const tabs = screen.getAllByRole('tab').map((tab) => tab.textContent);
        expect(tabs).toContain('Historical');
        expect(tabs).toContain('Workshop');
        expect(tabs).not.toContain('Ladder');
        await act(async () => {
            fireEvent.click(await screen.findByRole('button', {name: /White/}));
        });
        const botReplies = () => act(async () => {
            await vi.advanceTimersByTimeAsync(500);
        });
        await playMove('e2', 'e4');
        await botReplies();
        await playMove('d2', 'd4');
        await botReplies();
        await playMove('d1', 'h5');

        expect(screen.getByText(/is over \(1-0\)\. Guest games are not saved/)).toBeInTheDocument();
        expect(calledPaths(fetchMock).some((url) => url.includes('/bots/save-game'))).toBe(false);
        expect(calledPaths(fetchMock).some((url) => url.includes('/profile/me'))).toBe(false);
    });

    it('accepting a lobby challenge asks a guest to sign in and sends nothing to the game socket', async () => {
        const {gameSocket} = await import('../../services/gameSocket');
        renderHall([{user_id: 7, ticket: 't7', username: 'rival', rating: 1600, base_time_ms: 180000, increment_ms: 2000}]);
        await act(async () => {
            await vi.advanceTimersByTimeAsync(2000);
        });
        const row = (await screen.findByText('rival')).closest('div')!.parentElement!;
        fireEvent.click(within(row).getByRole('button'));
        expect(signInRequests).toBe(1);
        expect(vi.mocked(gameSocket.send)).not.toHaveBeenCalledWith('accept_challenge', expect.anything());
    });

    it('the "with a human" step offers sign-in instead of the opponent search', async () => {
        renderHall();
        await openHuman();
        const dialog = await screen.findByRole('dialog');
        expect(within(dialog).getByTestId('guest-notice')).toHaveTextContent(/Games against people need an account/);
        fireEvent.click(within(within(dialog).getByTestId('guest-notice')).getByRole('button'));
        expect(signInRequests).toBe(1);
    });
});
