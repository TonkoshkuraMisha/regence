// --- FILE: frontend/src/services/__tests__/pendingBotSave.test.ts ---
// Task 41.44: saves put aside until the server takes them - each the player's own, each erased by its own id, a day long, at
// most PENDING_SAVES_MAX; a tournament game with a waiting save is held in this browser, so "Play" opens the board.

import {afterEach, describe, expect, it} from 'vitest';
import {
    clearPendingSave, loadPendingSaves, newSaveId, PENDING_SAVE_TTL_MS, PENDING_SAVES_MAX, rememberPendingSave,
    tournamentGameHeldHere,
} from '../pendingBotSave';

const NOW = 1_800_000_000_000;
const save = (saveId: string, username = 'Alice', tournamentGameId: number | null = null) =>
    ({username, saveId, body: JSON.stringify({save_id: saveId}), tournamentGameId});

describe('pendingBotSave', () => {
    afterEach(() => localStorage.clear());

    it('keeps each save for its player, a day long', () => {
        rememberPendingSave(save('a1'), NOW);
        expect(loadPendingSaves('Alice', NOW + 1000).map((s) => s.saveId)).toEqual(['a1']);
        expect(loadPendingSaves('Bob', NOW + 1000)).toEqual([]);                // another account sees nothing...
        expect(loadPendingSaves('Alice', NOW + 1000)).toHaveLength(1);          // ...and erases nothing
        expect(loadPendingSaves('Alice', NOW + PENDING_SAVE_TTL_MS + 1)).toEqual([]);
    });

    it('a late answer to one save never erases another (review of 41.44)', () => {
        rememberPendingSave(save('a1'), NOW);
        rememberPendingSave(save('b2'), NOW);
        clearPendingSave('a1', NOW);
        expect(loadPendingSaves('Alice', NOW).map((s) => s.saveId)).toEqual(['b2']);
    });

    it('at most PENDING_SAVES_MAX wait; the oldest gives way', () => {
        for (let i = 0; i <= PENDING_SAVES_MAX; i++) rememberPendingSave(save(`s${i}`), NOW + i);
        const ids = loadPendingSaves('Alice', NOW + 10).map((s) => s.saveId);
        expect(ids).toHaveLength(PENDING_SAVES_MAX);
        expect(ids[0]).toBe('s1');
    });

    it('without a known player nothing is put aside (it could not be sent back to the right account)', () => {
        rememberPendingSave(save('x', ''), NOW);
        expect(localStorage.getItem('regence_pending_bot_saves')).toBeNull();
    });

    it('a damaged record is erased', () => {
        localStorage.setItem('regence_pending_bot_saves', '{not json');
        expect(loadPendingSaves('Alice', NOW)).toEqual([]);
        expect(localStorage.getItem('regence_pending_bot_saves')).toBeNull();
    });

    it('a tournament game with a waiting save is held here', () => {
        expect(tournamentGameHeldHere(41, NOW)).toBe(false);
        rememberPendingSave(save('t1', 'Alice', 41), NOW);
        expect(tournamentGameHeldHere(41, NOW)).toBe(true);
        expect(tournamentGameHeldHere(42, NOW)).toBe(false);
    });

    it('save ids differ and fit the server pattern', () => {
        expect(newSaveId()).not.toBe(newSaveId());
        expect(newSaveId()).toMatch(/^[A-Za-z0-9-]{8,64}$/);
    });
});
