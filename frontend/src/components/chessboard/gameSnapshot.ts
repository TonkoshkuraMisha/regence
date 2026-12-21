// --- FILE: frontend/src/components/chessboard/gameSnapshot.ts ---
// Pure rules for reading the server's game snapshots (moved out of useGameSocket.ts, task 48.13): no React, no socket,
// no timers. The hook applies what these return. Data: the snapshot fields of match_found, move_made and the HTTP
// GET /profile/games/my-active (src/api/websockets.py, src/services/game_state.py).
// - versionStep: a move snapshot is applied only when its state version is newer than the one shown, so a late or
//   repeated event (a resend, a second channel) never takes the board back or replays a sound;
// - snapshotClocks: both clocks of a snapshot, falling back to the base time, then to three minutes;
// - snapshotPlayers: the white and black player bars, only for the sides the snapshot names;
// - incomingDrawOffer: a draw offer made by the opponent before a reload or a drop is still in force;
// - drawStatusAfterMove: a move answers a draw offer: the side it was made to declines it by moving, and the offerer's
//   own move does not cancel it;
// - snapshotArena: the arena a game belongs to (match_found and the reconnect snapshot carry arena_id; the HTTP poll
//   does not), so the end of the game can lead back to the tournament (owner request 13.12.2026).

import {hasStatusKey} from './status';
import type {GameStatus} from './status';
import type {GamePlayer} from './types';

/** The clock both sides get when a snapshot names neither their time nor the base time, ms. */
export const FALLBACK_BASE_TIME_MS = 180_000;
/** The rating shown for a player the snapshot names without one. */
export const FALLBACK_RATING = '1200';

/** Snapshot fields these rules read (the server sends more). */
export interface SnapshotFields {
    state_version?: number | string;
    white_time_ms?: number | string;
    black_time_ms?: number | string;
    base_time_ms?: number | string;
    white_username?: string;
    white_rating?: number | string;
    white_sponsor?: boolean;
    white_podium?: number | null;
    white_bot?: boolean;
    /** The rating in this game's category is still provisional (task 46.6): the bar shows "?" after it. */
    white_provisional?: boolean;
    black_username?: string;
    black_rating?: number | string;
    black_sponsor?: boolean;
    black_podium?: number | null;
    black_bot?: boolean;
    black_provisional?: boolean;
    draw_offer_from?: number | string | null;
    opponent_id?: number | string;
    arena_id?: number | string | null;
}

/** Whether a move snapshot is applied and the state version to keep: a snapshot without a version always applies. */
export function versionStep(data: SnapshotFields, shown: number): { apply: boolean; version: number } {
    if (data.state_version === undefined) return {apply: true, version: shown};
    const version = Number(data.state_version);
    return version <= shown ? {apply: false, version: shown} : {apply: true, version};
}

/** Both clocks of a snapshot, ms. */
export function snapshotClocks(data: SnapshotFields): { white: number; black: number } {
    const base = Number(data.base_time_ms || FALLBACK_BASE_TIME_MS);
    return {
        white: data.white_time_ms !== undefined ? Number(data.white_time_ms) : base,
        black: data.black_time_ms !== undefined ? Number(data.black_time_ms) : base,
    };
}

/**
 * One side's player bar as an event names it (task 48.13, step 50: a snapshot and the start of watching read it alike):
 * the name ('' - unknown, the bar then says the colour), the rating (FALLBACK_RATING when missing), the sponsor and podium
 * marks, a house bot.
 */
export function eventPlayer(side: 'white' | 'black', data: SnapshotFields): GamePlayer {
    return {
        username: data[`${side}_username`] || '', rating: String(data[`${side}_rating`] || FALLBACK_RATING),
        sponsor: Boolean(data[`${side}_sponsor`]), podium: data[`${side}_podium`] ?? null, bot: Boolean(data[`${side}_bot`]),
        // Only a provisional rating is marked: a settled player's bar keeps the shape it had (task 46.6).
        ...(data[`${side}_provisional`] ? {provisional: true} : {}),
    };
}

function player(side: 'white' | 'black', data: SnapshotFields): GamePlayer | null {
    return data[`${side}_username`] ? eventPlayer(side, data) : null;
}

/** The player bars a snapshot names; null - the snapshot says nothing of that side (the bar stays as it is). */
export function snapshotPlayers(data: SnapshotFields): { white: GamePlayer | null; black: GamePlayer | null } {
    return {white: player('white', data), black: player('black', data)};
}

/** The opponent's draw offer is still in force in this snapshot. */
export function incomingDrawOffer(data: SnapshotFields): boolean {
    return data.draw_offer_from !== undefined && data.draw_offer_from !== null
        && Number(data.draw_offer_from) === Number(data.opponent_id);
}

/** The status line after a move by the given side: a pending draw offer the move answers is taken away. */
export function drawStatusAfterMove(prev: GameStatus | null, moverIsMe: boolean): GameStatus | null {
    if (hasStatusKey(prev, 'status.drawOffered') && moverIsMe) return null;
    if (hasStatusKey(prev, 'status.drawOfferSent') && !moverIsMe) return null;
    return prev;
}

/**
 * The arena of the game on the board: the snapshot's arena_id when it names one; otherwise a new game is no arena game,
 * and a later snapshot of the same game without the field (the HTTP poll) keeps what is known.
 */
export function snapshotArena(data: SnapshotFields, shown: number | null, isNewMatch: boolean): number | null {
    const named = data.arena_id == null ? NaN : Number(data.arena_id);
    if (Number.isInteger(named) && named > 0) return named;
    return isNewMatch ? null : shown;
}
