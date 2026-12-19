// The tournament beside an arena game (owner request 19.12.2026): which rows of a long table the panel shows. The panel
// on the board itself - components/__tests__/ChessboardPvp.test.tsx.

import {act, render} from '@testing-library/react';
import {MemoryRouter} from 'react-router-dom';
import {afterEach, describe, expect, it, vi} from 'vitest';
import ArenaGamePanel, {AFTER_GAME_FAST_MS, POLL_MS, shownRows} from '../ArenaGamePanel';
import {arenasApi} from '../../../services/arenas';
import type {ArenaStanding} from '../../../services/arenas';

const table = (n: number): ArenaStanding[] => Array.from({length: n}, (_, i) => ({
    place: i + 1, username: `p${i + 1}`, score: 100 - i, games: 1, wins: 0, fire: false, rating: 1500,
}));
const names = (rows: (ArenaStanding | null)[]) => rows.map((row) => row?.username ?? '…');

describe('shownRows', () => {
    it('a short table is shown whole', () => {
        expect(names(shownRows(table(5), ['p4']))).toEqual(['p1', 'p2', 'p3', 'p4', 'p5']);
    });

    it('a long one: the top three, two rows around the player and around the opponent, gaps between', () => {
        expect(names(shownRows(table(40), ['p20', 'p9']))).toEqual(
            ['p1', 'p2', 'p3', '…', 'p7', 'p8', 'p9', 'p10', 'p11', '…', 'p18', 'p19', 'p20', 'p21', 'p22', '…']);
    });

    it('the leader and the last row need no gap on their side', () => {
        expect(names(shownRows(table(12), ['p1', 'p12']))).toEqual(['p1', 'p2', 'p3', '…', 'p10', 'p11', 'p12']);
    });

    it('an unknown or hidden name adds nothing', () => {
        expect(names(shownRows(table(10), [null, undefined, 'nobody']))).toEqual(['p1', 'p2', 'p3', '…']);
    });
});

describe('the panel asks the server sparingly', () => {
    afterEach(() => {
        vi.useRealTimers();
        vi.restoreAllMocks();
    });

    const arena = {id: 3, status: 'running', base_time_ms: 180_000, increment_ms: 2000, starts_at: '2026-12-19T10:00:00Z',
        ends_at: '2099-12-19T11:00:00Z', standings: table(4), me: null} as const;

    it('often right after the game, then at the usual pace; the same places reach the board once', async () => {
        vi.useFakeTimers();
        const get = vi.spyOn(arenasApi, 'get').mockResolvedValue(structuredClone(arena) as never);
        const onPlaces = vi.fn();
        render(<MemoryRouter><ArenaGamePanel arenaId={3} opponent="p2" finished onPlaces={onPlaces}/></MemoryRouter>);
        // Second by second, as a page lives: each timer's state change renders before the next one.
        const pass = async (ms: number) => {
            for (let t = 0; t < ms; t += 1000) await act(async () => { await vi.advanceTimersByTimeAsync(1000); });
        };
        await pass(AFTER_GAME_FAST_MS - 1000);
        const fast = get.mock.calls.length;
        expect(fast).toBeGreaterThanOrEqual(4);                     // at once, then every 3 s
        await pass(6 * POLL_MS);
        expect(get.mock.calls.length - fast).toBeLessThanOrEqual(8);  // a minute at 10 s, not at 3 s (20)
        expect(onPlaces).toHaveBeenCalledTimes(1);
        expect(onPlaces).toHaveBeenCalledWith({p1: 1, p2: 2, p3: 3, p4: 4});
    });
});
