// --- FILE: frontend/src/services/pendingBotSave.ts ---
// A bot game save that has not reached the server yet (task 41.44): the game ended, but the request was lost or the server
// did not answer, so the result lives here until the server takes it or refuses it for good. The board sends it again
// when it opens (useBotGame), with the same save_id, and the server answers a repeat with the game already written
// (POST /bots/save-game, games.client_save_id) - so sending twice never archives a game twice.
// Rules: one pending save (the board plays one bot game at a time); it belongs to the player who played (another account
// signed in on this browser neither sends nor erases it); it lives PENDING_SAVE_TTL_MS. A tournament game with a pending
// save counts as held in this browser: "Play" opens the board, which sends it, instead of asking to give the game up.
// The only storage is localStorage under the key regence_pending_bot_save.

import {hasTournamentGameSnapshot, SNAPSHOT_TTL_MS} from './botGameSnapshot';

// localStorage key holding the pending save.
const STORAGE_KEY = 'regence_pending_bot_save';
// How long a pending save is kept (ms): as long as a game snapshot - a day.
export const PENDING_SAVE_TTL_MS = SNAPSHOT_TTL_MS;

export interface PendingBotSave {
    /** The player who played the game. */
    username: string;
    /** The request body of POST /bots/save-game, with its save_id. */
    body: string;
    /** The tournament game it records (null - not a tournament game). */
    tournamentGameId: number | null;
    /** When it was put aside (ms since the epoch). */
    savedAt: number;
}

/** A new save id: random, so two games never share one (the server keeps it unique). */
export function newSaveId(): string {
    if (typeof crypto !== 'undefined' && typeof crypto.randomUUID === 'function') return crypto.randomUUID();
    return `${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 12)}`;
}

/** Puts a save aside before it is sent: if the page closes or the network drops, the result is not lost. */
export function rememberPendingSave(save: Omit<PendingBotSave, 'savedAt'>, now: number = Date.now()): void {
    try {
        localStorage.setItem(STORAGE_KEY, JSON.stringify({...save, savedAt: now}));
    } catch {
        // Storage blocked (a private window): the save is sent once, as before 41.44.
    }
}

/** Erases the pending save: the server took it or refused it for good. */
export function clearPendingSave(): void {
    try {
        localStorage.removeItem(STORAGE_KEY);
    } catch {
        // Nothing to do.
    }
}

function readPendingSave(now: number): PendingBotSave | null {
    let raw: string | null;
    try {
        raw = localStorage.getItem(STORAGE_KEY);
    } catch {
        return null;
    }
    if (raw === null) return null;
    let parsed: unknown;
    try {
        parsed = JSON.parse(raw);
    } catch {
        parsed = null;
    }
    const s = parsed as Partial<PendingBotSave> | null;
    const intact = s !== null && typeof s === 'object' && typeof s.username === 'string' && typeof s.body === 'string'
        && typeof s.savedAt === 'number' && (s.tournamentGameId === null || typeof s.tournamentGameId === 'number');
    if (!intact || now - (s.savedAt as number) > PENDING_SAVE_TTL_MS) {
        clearPendingSave();
        return null;
    }
    return s as PendingBotSave;
}

/** The pending save of this player, if one is waiting and still fresh; another account's is left alone. */
export function loadPendingSave(username: string, now: number = Date.now()): PendingBotSave | null {
    const save = readPendingSave(now);
    return save !== null && save.username === username ? save : null;
}

/**
 * Whether this browser holds this tournament game - a live snapshot of it or its result waiting to be sent: then "Play"
 * opens the board instead of asking to give the game up as a loss (tasks 41.41, 41.44).
 */
export function tournamentGameHeldHere(tournamentGameId: number, now: number = Date.now()): boolean {
    return hasTournamentGameSnapshot(tournamentGameId, now) || readPendingSave(now)?.tournamentGameId === tournamentGameId;
}
