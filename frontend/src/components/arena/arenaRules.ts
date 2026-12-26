// --- FILE: frontend/src/components/arena/arenaRules.ts ---
// The rules of each arena format as short points (task 48.33, owner request 26.12.2026: one long paragraph was hard to
// read). The order of the points is the order of this registry; the texts are the arenas.ruleItems.* keys of the
// catalogs (i18n/messages/{en,uk}.ts). A berserk arena adds the berserk point last. The rules themselves are the server's
// (src/services/arena.py, swiss and conference matches): these lines only describe them.
import type {MessageKey} from '../../i18n';

/** The format of an arena row, as the server sends it (ArenaDetail.format). */
export type ArenaFormat = 'arena' | 'swiss' | 'match';

/** The points of each format, in display order. */
export const ARENA_RULES: Readonly<Record<ArenaFormat, readonly MessageKey[]>> = {
    arena: [
        'arenas.ruleItems.arena.points', 'arenas.ruleItems.arena.fire', 'arenas.ruleItems.arena.lastStart',
        'arenas.ruleItems.arena.noShow', 'arenas.ruleItems.arena.earlyDraw', 'arenas.ruleItems.arena.shortWin',
        'arenas.ruleItems.arena.opponentGone',
    ],
    swiss: [
        'arenas.ruleItems.swiss.pairing', 'arenas.ruleItems.swiss.auto', 'arenas.ruleItems.swiss.noShow',
        'arenas.ruleItems.swiss.busy', 'arenas.ruleItems.swiss.points',
    ],
    match: [
        'arenas.ruleItems.match.boards', 'arenas.ruleItems.match.colours', 'arenas.ruleItems.match.points',
        'arenas.ruleItems.match.entry',
    ],
};

/** The points to show for an arena: its format's, then the berserk point when berserk is allowed. */
export function arenaRuleKeys(format: string | undefined, berserk: boolean): MessageKey[] {
    const own = ARENA_RULES[format === 'swiss' || format === 'match' ? format : 'arena'];
    return berserk ? [...own, 'arenas.ruleItems.berserk'] : [...own];
}
