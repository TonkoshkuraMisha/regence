// --- FILE: frontend/src/components/arena/arenaList.ts ---
// Pure rules of the arenas list page (visual pass, step 6): the list from GET /arenas (services/arenas.ts) is shown in
// three groups by status - now (running or finishing its games), next (scheduled) and finished - each in the server's
// order. No network and no React, so a plain test checks it.

import type {ArenaInfo} from '../../services/arenas';

/** A group of the arenas list; its heading is arenas.groups.<key> in the catalogs. */
export type ArenaGroupKey = 'now' | 'next' | 'finished';

/** The groups in the order they are shown. */
export const ARENA_GROUPS: readonly ArenaGroupKey[] = ['now', 'next', 'finished'];

/** The group of one arena by its status. */
export function arenaGroup(arena: Pick<ArenaInfo, 'status'>): ArenaGroupKey {
    if (arena.status === 'running' || arena.status === 'closing') return 'now';
    if (arena.status === 'scheduled') return 'next';
    return 'finished';
}

/** The arenas split into the non-empty groups, in ARENA_GROUPS order; inside a group the given order is kept. */
export function groupArenas<T extends Pick<ArenaInfo, 'status'>>(arenas: readonly T[]): {key: ArenaGroupKey; arenas: T[]}[] {
    return ARENA_GROUPS
        .map((key) => ({key, arenas: arenas.filter((arena) => arenaGroup(arena) === key)}))
        .filter((group) => group.arenas.length > 0);
}
