// The tournament beside an arena game (owner request 19.12.2026): which rows of a long table the panel shows. The panel
// on the board itself - components/__tests__/ChessboardPvp.test.tsx.

import {describe, expect, it} from 'vitest';
import {shownRows} from '../ArenaGamePanel';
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
