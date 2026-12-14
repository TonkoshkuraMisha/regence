// --- FILE: frontend/src/components/arena/arenaList.ts ---
// Pure rules of the arenas list page (visual pass, step 6): the list from GET /arenas (services/arenas.ts) is shown in
// three groups by status - now (running or finishing its games), next (scheduled) and finished - each in the server's
// order. The schedule announces hours ahead, so "next" (and "finished") show their first GROUP_PREVIEW arenas and a
// button for the rest (visual step 21: on a phone the page was ten screens of upcoming arenas before the league).
// No network and no React, so a plain test checks it.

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

/** How many arenas of a long group are shown before "show all"; "now" is always shown whole. */
export const GROUP_PREVIEW = 6;

/** The arenas of a group to show: all of "now", or of an expanded group; otherwise the first GROUP_PREVIEW. */
export function shownArenas<T>(key: ArenaGroupKey, arenas: readonly T[], expanded: boolean): readonly T[] {
    return key === 'now' || expanded ? arenas : arenas.slice(0, GROUP_PREVIEW);
}
