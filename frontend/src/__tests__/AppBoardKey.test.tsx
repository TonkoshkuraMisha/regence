// The main board is keyed by the player, not by the token string (review of 11.12.2026): a refreshed token of the same
// player - every ~14 minutes and on waking up - used to remount the board mid-game; sign-in, sign-out and another
// player still recreate it.

import {act, render, waitFor} from '@testing-library/react';
import {MemoryRouter} from 'react-router-dom';
import {afterEach, describe, expect, it, vi} from 'vitest';
import {mockFetchRouter} from '../test/mocks';
import {setToken} from '../services/authToken';

const mounts = vi.hoisted(() => ({count: 0}));

vi.mock('../components/Chessboard', async () => {
    const {useEffect} = await import('react');
    return {
        default: function BoardProbe() {
            useEffect(() => { mounts.count += 1; }, []);
            return <div data-testid="board-probe"/>;
        },
    };
});

vi.mock('../services/gameSocket', () => ({
    gameSocket: {connect: vi.fn(), setBoard: vi.fn(), setLiveGame: vi.fn(), disconnect: vi.fn(), send: vi.fn(), on: vi.fn(), off: vi.fn()},
}));

/** A JWT-shaped token of the player (only its payload is read on the client). */
function jwt(sub: number, salt: string): string {
    const payload = btoa(JSON.stringify({sub: String(sub), exp: Math.floor(Date.now() / 1000) + 900, jti: salt}));
    return `h.${payload}.s`;
}

afterEach(() => act(() => setToken(null)));

describe('the main board key', () => {
    it('a refreshed token of the same player keeps the board; another player or a sign-out recreates it', async () => {
        const {default: App, boardKey} = await import('../App');
        expect(boardKey(jwt(7, 'a'))).toBe(boardKey(jwt(7, 'b')));
        expect(boardKey(jwt(7, 'a'))).not.toBe(boardKey(jwt(8, 'a')));
        expect(boardKey(null)).toBe('guest');

        vi.stubGlobal('fetch', mockFetchRouter({
            '/profile/me': () => ({id: 7, username: 'alice', blitz_rating: 1500}),
            '/health': () => ({status: 'healthy'}),
        }));
        act(() => setToken(jwt(7, 'a')));
        render(<MemoryRouter initialEntries={['/']}><App/></MemoryRouter>);
        await waitFor(() => expect(mounts.count).toBeGreaterThan(0));     // the board is a lazy chunk (task 48.10)
        const first = mounts.count;

        act(() => setToken(jwt(7, 'refreshed')));               // the background refresh of the same player
        await act(async () => undefined);
        expect(mounts.count).toBe(first);

        act(() => setToken(jwt(8, 'a')));                       // another player
        await act(async () => undefined);
        expect(mounts.count).toBe(first + 1);
    });
});
