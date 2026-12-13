// Pure rules of the arenas list (visual pass, step 6): the group of each status and the order of the groups.

import {describe, expect, it} from 'vitest';
import {arenaGroup, groupArenas} from '../arenaList';

describe('arenas list groups', () => {
    it('running and closing are "now", scheduled is "next", finished is "finished"', () => {
        expect(arenaGroup({status: 'running'})).toBe('now');
        expect(arenaGroup({status: 'closing'})).toBe('now');
        expect(arenaGroup({status: 'scheduled'})).toBe('next');
        expect(arenaGroup({status: 'finished'})).toBe('finished');
    });

    it('groups come in a fixed order, empty ones are left out, the server order is kept inside', () => {
        const list = [
            {id: 1, status: 'scheduled'}, {id: 2, status: 'running'}, {id: 3, status: 'scheduled'}, {id: 4, status: 'closing'},
        ] as const;
        expect(groupArenas(list).map((g) => [g.key, g.arenas.map((a) => a.id)])).toEqual([['now', [2, 4]], ['next', [1, 3]]]);
        expect(groupArenas([])).toEqual([]);
    });
});
