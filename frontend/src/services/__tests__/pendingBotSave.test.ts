// --- FILE: frontend/src/services/__tests__/pendingBotSave.test.ts ---
// Task 41.44: a save put aside until the server takes it - one per browser, the player's own, a day long; a tournament game
// with a pending save is held in this browser, so "Play" opens the board instead of asking to give it up.

import {afterEach, describe, expect, it} from 'vitest';
import {
    clearPendingSave, loadPendingSave, newSaveId, PENDING_SAVE_TTL_MS, rememberPendingSave, tournamentGameHeldHere,
} from '../pendingBotSave';

const NOW = 1_800_000_000_000;

describe('pendingBotSave', () => {
    afterEach(() => clearPendingSave());

    it('keeps the save for its player, a day long', () => {
        rememberPendingSave({username: 'Alice', body: '{"save_id":"x"}', tournamentGameId: null}, NOW);
        expect(loadPendingSave('Alice', NOW + 1000)?.body).toBe('{"save_id":"x"}');
        expect(loadPendingSave('Bob', NOW + 1000)).toBeNull();
        expect(loadPendingSave('Alice', NOW + 1000)).not.toBeNull();       // another account leaves it alone
        expect(loadPendingSave('Alice', NOW + PENDING_SAVE_TTL_MS + 1)).toBeNull();
        expect(localStorage.getItem('regence_pending_bot_save')).toBeNull(); // an expired one is erased
    });

    it('a damaged record is erased', () => {
        localStorage.setItem('regence_pending_bot_save', '{not json');
        expect(loadPendingSave('Alice', NOW)).toBeNull();
        expect(localStorage.getItem('regence_pending_bot_save')).toBeNull();
    });

    it('a tournament game with a pending save is held here', () => {
        expect(tournamentGameHeldHere(41, NOW)).toBe(false);
        rememberPendingSave({username: 'Alice', body: '{}', tournamentGameId: 41}, NOW);
        expect(tournamentGameHeldHere(41, NOW)).toBe(true);
        expect(tournamentGameHeldHere(42, NOW)).toBe(false);
    });

    it('save ids differ', () => {
        expect(newSaveId()).not.toBe(newSaveId());
        expect(newSaveId()).toMatch(/^[A-Za-z0-9-]{8,64}$/);              // the server's pattern
    });
});
