// --- FILE: frontend/src/components/nav/__tests__/ActiveGameBarStale.test.tsx ---
// The bar keeps the newest answer, not the last to arrive (cold audit 16.12): a slow first ask that still saw the game
// must not bring the bar back after a later ask learned the game has ended.
import {act, render, screen} from '@testing-library/react';
import {MemoryRouter} from 'react-router-dom';
import {afterEach, beforeEach, describe, expect, it, vi} from 'vitest';
import type {ActiveGame} from '../../../services/activeGame';

const fetchActiveGame = vi.hoisted(() => vi.fn());
vi.mock('../../../services/activeGame', () => ({fetchActiveGame}));

import {ACTIVE_GAME_POLL_MS, ActiveGameBar} from '../ActiveGameBar';

function deferred() {
    let resolve: (value: ActiveGame | null) => void = () => {};
    const promise = new Promise<ActiveGame | null>((r) => { resolve = r; });
    return {promise, resolve};
}

beforeEach(() => vi.useFakeTimers({shouldAdvanceTime: true}));
afterEach(() => vi.useRealTimers());

describe('ActiveGameBar: answers out of order', () => {
    it('a slow older answer does not overwrite a newer one', async () => {
        const slow = deferred();
        const fresh = deferred();
        fetchActiveGame.mockReturnValueOnce(slow.promise).mockReturnValueOnce(fresh.promise);
        render(<MemoryRouter initialEntries={['/arenas']}><ActiveGameBar/></MemoryRouter>);
        await act(async () => { await vi.advanceTimersByTimeAsync(ACTIVE_GAME_POLL_MS + 10); });
        expect(fetchActiveGame).toHaveBeenCalledTimes(2);
        await act(async () => { fresh.resolve(null); });                              // newer: the game has ended
        await act(async () => { slow.resolve({gameId: 5, opponent: 'Kosh'}); });   // older, late
        expect(screen.queryByTestId('active-game-bar')).toBeNull();
    });
});
