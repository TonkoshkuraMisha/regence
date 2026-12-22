// The next opponent offered after a casual bot game (task 48.13, step 28): the pool is every master of the past, at its
// measured strength when there is one, and every workshop archetype of the catalog; the choice by the game's result is
// recommendOpponent (services/gameSummary.ts: a win - noticeably stronger, a loss - noticeably weaker, a draw - the
// nearest). Sources: config/champions.ts (the masters), the measured ratings and the catalog of useBotDirectory.

import type {ArchetypeId} from '../../config/archetypes';
import {HISTORICAL_BOTS, type HistoricalBotId} from '../../config/champions';
import {outcomeFor, recommendOpponent, type PoolOpponent} from '../../services/gameSummary';

/** The opponents to choose from: the masters (measured strength first) and the catalog's archetypes. */
export function opponentPool(
    measured: Record<string, number>, archetypes: readonly { id: string; rating: number }[],
): PoolOpponent[] {
    return [
        ...(Object.keys(HISTORICAL_BOTS) as HistoricalBotId[]).map((id) => ({
            kind: 'historical' as const, id, rating: measured[id] ?? HISTORICAL_BOTS[id].rating,
        })),
        ...archetypes.map((a) => ({kind: 'archetype' as const, id: a.id, rating: a.rating})),
    ];
}

/**
 * The opponent to offer after a game against currentId: its strength is the pool's (or ownRating for one outside the
 * pool - a custom character), and the result counts for the player's colour.
 */
export function nextOpponent(
    pool: readonly PoolOpponent[], currentId: string, ownRating: number, result: string, playerColor: 'white' | 'black',
): PoolOpponent | null {
    const current = pool.find((o) => o.id === currentId) ?? {id: currentId, rating: ownRating};
    return recommendOpponent(pool, current, outcomeFor(result, playerColor));
}

/**
 * How the offer reads on the result card (task 48.13, step 66): a master by its short name, an archetype by its name
 * from the catalogs (archetypeName - the caller's translation), and the strength the choice was made by.
 */
export function recommendationLabel(
    opponent: PoolOpponent, archetypeName: (id: ArchetypeId) => string,
): { name: string; rating: number } {
    return {
        name: opponent.kind === 'historical'
            ? HISTORICAL_BOTS[opponent.id as HistoricalBotId].shortName
            : archetypeName(opponent.id as ArchetypeId),
        rating: opponent.rating,
    };
}
