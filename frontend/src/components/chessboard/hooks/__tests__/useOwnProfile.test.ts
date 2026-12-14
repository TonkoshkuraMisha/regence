// --- FILE: frontend/src/components/chessboard/hooks/__tests__/useOwnProfile.test.ts ---
// The signed-in player for the board (task 48.13, step 7): id, name (also in a ref) and blitz rating from /profile/me;
// a guest makes no request; a profile without a blitz rating keeps the default on the card.

import {renderHook, waitFor} from '@testing-library/react';
import {afterEach, describe, expect, it, vi} from 'vitest';
import {clearToken, setToken} from '../../../../services/authToken';
import {DEFAULT_CARD_RATING, useOwnProfile} from '../useOwnProfile';

const answer = (body: unknown) =>
    vi.fn(async (_input: RequestInfo | URL, _init?: RequestInit) => ({ok: true, status: 200, json: async () => body} as Response));

afterEach(() => {
    clearToken();
    vi.unstubAllGlobals();
});

describe('useOwnProfile', () => {
    it('a signed-in player: id, name in state and ref, blitz rating', async () => {
        setToken('jwt');
        const fetchMock = answer({id: 7, username: 'Misha', blitz_rating: 1640});
        vi.stubGlobal('fetch', fetchMock);
        const {result} = renderHook(() => useOwnProfile());
        expect(result.current.rating).toBe(DEFAULT_CARD_RATING);
        await waitFor(() => expect(result.current.userId).toBe(7));
        expect(result.current.username).toBe('Misha');
        expect(result.current.usernameRef.current).toBe('Misha');
        expect(result.current.rating).toBe(1640);
        expect(String(fetchMock.mock.calls[0][0])).toContain('/profile/me');
    });

    it('a profile without a blitz rating keeps the default', async () => {
        setToken('jwt');
        vi.stubGlobal('fetch', answer({id: 8, username: 'New'}));
        const {result} = renderHook(() => useOwnProfile());
        await waitFor(() => expect(result.current.userId).toBe(8));
        expect(result.current.rating).toBe(DEFAULT_CARD_RATING);
    });

    it('a guest makes no request', () => {
        const fetchMock = answer({});
        vi.stubGlobal('fetch', fetchMock);
        const {result} = renderHook(() => useOwnProfile());
        expect(fetchMock).not.toHaveBeenCalled();
        expect(result.current.userId).toBeNull();
        expect(result.current.username).toBe('');
    });
});
