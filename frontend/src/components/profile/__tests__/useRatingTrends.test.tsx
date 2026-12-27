// The rating trends of the profile's rating cards (task 44.2): four histories at once, and another player's page never
// shows the trends of the player whose answers arrive late.

import {act, renderHook, waitFor} from '@testing-library/react';
import {afterEach, describe, expect, it, vi} from 'vitest';
import type {RatingPoint} from '../../../services/profile';

type History = { points: RatingPoint[] };
const pending = new Map<string, (history: History) => void>();

vi.mock('../../../services/profile', () => ({
    profileApi: {
        ratingHistory: vi.fn((username: string, category: string) =>
            new Promise<History>((resolve) => pending.set(`${username}/${category}`, resolve))),
    },
}));

const {useRatingTrends} = await import('../useRatingTrends');

const history = (rating: number, delta: number): History => ({
    points: [{game_id: 1, finished_at: '2026-12-01T10:00:00+00:00', rating, delta, kind: 'game'}],
});

afterEach(() => pending.clear());

describe('useRatingTrends', () => {
    it('each category fills in as its answer lands; no rated game is a null trend', async () => {
        const {result} = renderHook(() => useRatingTrends('alice'));
        expect(result.current).toEqual({});

        act(() => pending.get('alice/blitz')!(history(1512, 12)));
        await waitFor(() => expect(result.current.blitz?.change).toBe(12));
        act(() => pending.get('alice/rapid')!({points: []}));
        await waitFor(() => expect(result.current.rapid).toBeNull());
        expect(result.current.bullet).toBeUndefined();
    });

    it("another player's page never shows the trends of the one before, even when their answers come late", async () => {
        const {result, rerender} = renderHook(({name}) => useRatingTrends(name), {initialProps: {name: 'alice'}});
        act(() => pending.get('alice/blitz')!(history(1512, 12)));
        await waitFor(() => expect(result.current.blitz?.change).toBe(12));

        rerender({name: 'bob'});
        expect(result.current).toEqual({});
        // Alice's late answer lands after the switch: Bob's cards stay empty.
        act(() => pending.get('alice/rapid')!(history(1600, -5)));
        await act(async () => {});
        expect(result.current).toEqual({});

        // Bob's own answer shows, and another late answer of Alice's does not wipe it.
        act(() => pending.get('bob/rapid')!(history(1450, 7)));
        await waitFor(() => expect(result.current).toEqual({rapid: expect.objectContaining({change: 7})}));
        act(() => pending.get('alice/bullet')!(history(1300, 4)));
        await act(async () => {});
        expect(result.current).toEqual({rapid: expect.objectContaining({change: 7})});
    });
});
