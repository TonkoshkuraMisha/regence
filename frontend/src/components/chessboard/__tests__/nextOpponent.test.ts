// The next opponent after a casual bot game (task 48.13, step 28): the pool holds every master at its measured strength
// when known and every catalog archetype; the result counts for the player's colour; a custom character outside the pool
// is placed by its own strength.

import {describe, expect, it} from 'vitest';
import {HISTORICAL_BOTS, type HistoricalBotId} from '../../../config/champions';
import {nextOpponent, opponentPool, recommendationLabel} from '../nextOpponent';

const MASTERS = Object.keys(HISTORICAL_BOTS) as HistoricalBotId[];
const [first] = MASTERS;

describe('opponentPool', () => {
    it('holds every master, at the measured strength when there is one, and the catalog archetypes', () => {
        const pool = opponentPool({[first]: 1234}, [{id: 'grinder', rating: 1500}]);
        expect(pool).toHaveLength(MASTERS.length + 1);
        expect(pool.find((o) => o.id === first)).toEqual({kind: 'historical', id: first, rating: 1234});
        const other = MASTERS[1];
        expect(pool.find((o) => o.id === other)?.rating).toBe(HISTORICAL_BOTS[other].rating);
        expect(pool.at(-1)).toEqual({kind: 'archetype', id: 'grinder', rating: 1500});
    });
});

describe('nextOpponent', () => {
    const pool = [
        {kind: 'archetype' as const, id: 'weak', rating: 1000},
        {kind: 'archetype' as const, id: 'mid', rating: 1400},
        {kind: 'archetype' as const, id: 'strong', rating: 1800},
    ];

    it('a win as White offers a stronger opponent, the same result as Black a weaker one', () => {
        expect(nextOpponent(pool, 'mid', 0, '1-0', 'white')?.id).toBe('strong');
        expect(nextOpponent(pool, 'mid', 0, '1-0', 'black')?.id).toBe('weak');
    });

    it('a cancelled game counts as a draw: the nearest other opponent', () => {
        expect(nextOpponent(pool, 'mid', 0, '*', 'white')?.id).toBe('strong');   // equal distance - the stronger
    });

    it('a custom character outside the pool is placed by its own strength', () => {
        expect(nextOpponent(pool, 'custom', 1100, '1-0', 'white')?.id).toBe('mid');
        expect(nextOpponent(pool, 'custom', 1100, '0-1', 'white')?.id).toBe('weak');
    });
});

describe('recommendationLabel (48.13 step 66)', () => {
    it("names a master by its short name and an archetype through the given translation, with the pool's strength", () => {
        expect(recommendationLabel({kind: 'historical', id: first, rating: 1234}, () => 'unused'))
            .toEqual({name: HISTORICAL_BOTS[first].shortName, rating: 1234});
        expect(recommendationLabel({kind: 'archetype', id: 'attacker', rating: 1500}, (id) => `name:${id}`))
            .toEqual({name: 'name:attacker', rating: 1500});
    });
});
