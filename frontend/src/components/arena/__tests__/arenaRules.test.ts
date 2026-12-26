// The arena rules as short points (task 48.33): each format has its own points in a fixed order, the berserk point comes
// last and only where berserk is allowed, and every point has a text in both catalogs - short enough to read at a glance.
import {describe, expect, it} from 'vitest';
import {ARENA_RULES, arenaRuleKeys} from '../arenaRules';
import {en} from '../../../i18n/messages/en';
import {uk} from '../../../i18n/messages/uk';

/** A catalog text by its dotted key. */
function text(catalog: object, key: string): unknown {
    return key.split('.').reduce<unknown>((node, part) => (node as Record<string, unknown> | undefined)?.[part], catalog);
}

/** The longest point, in characters: a point is a line to scan, not a paragraph. */
const MAX_POINT_CHARS = 120;

describe('arena rules as points (task 48.33)', () => {
    it('each format gets its own points; berserk adds its point last', () => {
        expect(arenaRuleKeys('arena', false)).toEqual([...ARENA_RULES.arena]);
        expect(arenaRuleKeys(undefined, false)).toEqual([...ARENA_RULES.arena]);
        expect(arenaRuleKeys('swiss', false)).toEqual([...ARENA_RULES.swiss]);
        expect(arenaRuleKeys('match', false)).toEqual([...ARENA_RULES.match]);
        expect(arenaRuleKeys('arena', true)).toEqual([...ARENA_RULES.arena, 'arenas.ruleItems.berserk']);
        expect(arenaRuleKeys('arena', true)[0]).toBe('arenas.ruleItems.arena.points');   // the scoring comes first
    });

    it('every point has a short text in English and Ukrainian', () => {
        const keys = new Set([...Object.values(ARENA_RULES).flat(), 'arenas.ruleItems.berserk']);
        for (const key of keys) {
            for (const catalog of [en, uk]) {
                const value = text(catalog, key);
                expect(typeof value, key).toBe('string');
                expect((value as string).length, key).toBeLessThanOrEqual(MAX_POINT_CHARS);
            }
        }
    });
});
