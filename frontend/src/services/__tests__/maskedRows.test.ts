// A child the viewer may not see stays in a table as an anonymous row (kid_mode.mask_hidden_players, task 44.5): the
// server sets the name to null, adds hidden: true and sets each of MASKED_FIELDS present in the row to null. An answer's
// shape check (task 48.16) that refuses such a row refuses the whole page for every stranger while a child plays
// (task 39.191: the arena page). This guard masks a valid row the way the server does and asks the page's check to keep
// it. MASKED_FIELDS must equal the server's kid_mode._MASKED_FIELDS - tests/test_masked_fields_contract.py compares them.
import {describe, expect, it} from 'vitest';
import {isArenaDetail} from '../arenas';

export const MASKED_FIELDS = ['rating', 'user_id', 'id', 'conference', 'performance', 'min_rating', 'max_rating', 'provisional'];

/** A row as mask_hidden_players leaves it for a viewer who may not see the player. */
function masked(row: Record<string, unknown>): Record<string, unknown> {
    const out: Record<string, unknown> = {...row, username: null, hidden: true};
    for (const field of MASKED_FIELDS) {
        if (field in out) out[field] = null;
    }
    return out;
}

const ARENA = {id: 3, status: 'running', starts_at: '2026-12-26T10:00:00Z', ends_at: '2026-12-26T11:00:00Z',
    base_time_ms: 180000, increment_ms: 2000};
const ROW = {place: 2, username: 'kid', bot: false, rating: 1400, provisional: false, performance: 1500,
    conference: 'central', score: 4, games: 2, wins: 2, fire: false, sheet: [2, 2], fire_sheet: [false, false]};

describe('a masked row passes the shape check of the page that shows it (task 39.191)', () => {
    it('the arena page keeps a hidden child\'s row', () => {
        expect(isArenaDetail({...ARENA, standings: [ROW]})).toBe(true);
        expect(isArenaDetail({...ARENA, standings: [masked(ROW)]})).toBe(true);
    });
});
