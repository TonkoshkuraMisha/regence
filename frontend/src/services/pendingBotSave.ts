// --- FILE: frontend/src/services/pendingBotSave.ts ---
// Bot game saves that have not reached the server yet (task 41.44): a game ended, but the request was lost or the server
// was busy, so its result waits here until the server takes it or refuses it for good. The board sends the waiting ones
// again when it opens (useBotGame), each with its own save_id, and the server answers a repeat with the game already
// written (POST /bots/save-game, games.client_save_id) - so sending twice never archives a game twice.
// Rules: up to PENDING_SAVES_MAX saves wait at once (the oldest gives way); each belongs to the player who played it
// (another account signed in on this browser neither sends nor sees it); each is erased by its own save_id, so a late
// answer to one never erases another; each lives PENDING_SAVE_TTL_MS. A tournament game with a waiting save counts as held
// in this browser: "Play" opens the board, which sends it, instead of asking to give the game up.
// The only storage is localStorage under the key regence_pending_bot_saves.

import {hasTournamentGameSnapshot, SNAPSHOT_TTL_MS} from './botGameSnapshot';

// localStorage key holding the waiting saves.
const STORAGE_KEY = 'regence_pending_bot_saves';
// How long a waiting save is kept (ms): as long as a game snapshot - a day.
export const PENDING_SAVE_TTL_MS = SNAPSHOT_TTL_MS;
// How many saves may wait at once: a player rarely ends more games than this without any connection.
export const PENDING_SAVES_MAX = 5;

export interface PendingBotSave {
    /** The player who played the game. */
    username: string;
    /** The save's own id - the save_id field of body. */
    saveId: string;
    /** The request body of POST /bots/save-game. */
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

function isPendingSave(value: unknown): value is PendingBotSave {
    const s = value as Partial<PendingBotSave> | null;
    return s !== null && typeof s === 'object' && typeof s.username === 'string' && s.username !== ''
        && typeof s.saveId === 'string' && typeof s.body === 'string' && typeof s.savedAt === 'number'
        && (s.tournamentGameId === null || typeof s.tournamentGameId === 'number');
}

/** The fresh, intact waiting saves of every account (damaged and expired ones are dropped and the list rewritten). */
function readAll(now: number): PendingBotSave[] {
    let raw: string | null;
    try {
        raw = localStorage.getItem(STORAGE_KEY);
    } catch {
        return [];
    }
    if (raw === null) return [];
    let parsed: unknown;
    try {
        parsed = JSON.parse(raw);
    } catch {
        parsed = null;
    }
    const all = Array.isArray(parsed) ? parsed : [];
    const kept = all.filter((s): s is PendingBotSave => isPendingSave(s) && now - s.savedAt <= PENDING_SAVE_TTL_MS);
    if (kept.length !== all.length || !Array.isArray(parsed)) writeAll(kept);
    return kept;
}

function writeAll(saves: PendingBotSave[]): void {
    try {
        if (saves.length === 0) localStorage.removeItem(STORAGE_KEY);
        else localStorage.setItem(STORAGE_KEY, JSON.stringify(saves));
    } catch {
        // Storage blocked (a private window): the save is sent as long as the page lives, as before 41.44.
    }
}

/** Puts a save aside before it is sent: if the page closes or the network drops, the result is not lost. */
export function rememberPendingSave(save: Omit<PendingBotSave, 'savedAt'>, now: number = Date.now()): void {
    if (!save.username) return;          // whose it is unknown: it could never be sent back to the right account
    const others = readAll(now).filter((s) => s.saveId !== save.saveId);
    writeAll([...others, {...save, savedAt: now}].slice(-PENDING_SAVES_MAX));
}

/** Erases one waiting save: the server took it or refused it for good. */
export function clearPendingSave(saveId: string, now: number = Date.now()): void {
    writeAll(readAll(now).filter((s) => s.saveId !== saveId));
}

/** This player's waiting saves, oldest first; another account's are left alone. */
export function loadPendingSaves(username: string, now: number = Date.now()): PendingBotSave[] {
    return username ? readAll(now).filter((s) => s.username === username) : [];
}

/**
 * Whether this browser holds this tournament game - a live snapshot of it or its result waiting to be sent: then "Play"
 * opens the board instead of asking to give the game up as a loss (tasks 41.41, 41.44).
 */
export function tournamentGameHeldHere(tournamentGameId: number, now: number = Date.now()): boolean {
    return hasTournamentGameSnapshot(tournamentGameId, now) || readAll(now).some((s) => s.tournamentGameId === tournamentGameId);
}
