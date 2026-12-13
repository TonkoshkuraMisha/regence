// --- FILE: frontend/src/components/chessboard/hooks/__tests__/useBotDirectory.test.ts ---
// The bots the game page knows (task 48.13): the catalog read once, the measured and live strengths taken from it, the
// rivalry read for a signed-in player and again after a saved bot game, never for a guest.

import {renderHook, waitFor} from '@testing-library/react';
import {afterEach, beforeEach, describe, expect, it, vi} from 'vitest';

const fetchBotCatalog = vi.fn();
const fetchRivalry = vi.fn();
vi.mock('../../../../services/botCatalog', () => ({fetchBotCatalog: () => fetchBotCatalog(), fetchRivalry: (t: string) => fetchRivalry(t)}));
let token: string | null = 'jwt';
vi.mock('../../../../services/authToken', () => ({getToken: () => token}));

const {useBotDirectory} = await import('../useBotDirectory');

const CATALOG = {
    calibration: null,
    archetypes: [{id: 'combinator', rating: 1500}],
    historical: [
        {id: 'morphy', rating: 2150, measured: true, live: {rating: 2050, games: 3}},
        {id: 'philidor', rating: 1850, measured: false, live: {rating: 1700, games: 0}},
    ],
};

beforeEach(() => {
    token = 'jwt';
    fetchBotCatalog.mockResolvedValue(CATALOG);
    fetchRivalry.mockResolvedValue([{bot_id: 'morphy', games: 2}]);
});
afterEach(() => vi.clearAllMocks());

describe('useBotDirectory', () => {
    it('takes the measured and live strengths from the catalog and reads the rivalry', async () => {
        const {result} = renderHook(() => useBotDirectory(null));
        await waitFor(() => expect(result.current.botCatalog).not.toBeNull());
        expect(result.current.measuredBotRatings).toEqual({morphy: 2150});
        expect(result.current.liveBotStrength).toEqual({morphy: {rating: 2050, games: 3}});
        await waitFor(() => expect(result.current.botRivals).toHaveProperty('morphy'));
        expect(fetchRivalry).toHaveBeenCalledWith('jwt');
    });

    it('reads the catalog once, the rivalry again after a saved bot game', async () => {
        const {rerender} = renderHook(({saved}) => useBotDirectory(saved), {initialProps: {saved: null as number | null}});
        await waitFor(() => expect(fetchRivalry).toHaveBeenCalledTimes(1));
        rerender({saved: 41});
        await waitFor(() => expect(fetchRivalry).toHaveBeenCalledTimes(2));
        expect(fetchBotCatalog).toHaveBeenCalledTimes(1);
    });

    it('a guest has no rivalry; a failed catalog leaves the declared ratings', async () => {
        token = null;
        fetchBotCatalog.mockRejectedValue(new Error('offline'));
        const {result} = renderHook(() => useBotDirectory(null));
        await waitFor(() => expect(fetchBotCatalog).toHaveBeenCalled());
        expect(fetchRivalry).not.toHaveBeenCalled();
        expect(result.current.botCatalog).toBeNull();
        expect(result.current.measuredBotRatings).toEqual({});
    });
});
