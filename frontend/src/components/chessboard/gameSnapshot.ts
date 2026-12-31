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
//   does not), so the end of the game can lead back to the tournament (owner request 13.12.2026);
// - eventClocks, clockSyncClocks, moveSoundSan (step 110): the clocks an event carries, the clocks of an outage's
//   compensation for the position shown, and the move whose sound a move snapshot plays.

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

/** What a match_found snapshot (over the socket or HTTP) does on the board. */
export type MatchSnapshotStep =
    /** No game in it, or an older snapshot of the game already shown: nothing changes. */
    | { kind: 'ignore' }
    | {
        kind: 'apply';
        gameId: number;
        version: number;
        /** Another game than the one shown (or none was): the board starts it fresh. */
        isNewMatch: boolean;
        /** The shown position stays: the player's own move from this version is still on its way to the server. */
        keepBoard: boolean;
    };

/**
 * The rule for a match_found snapshot (task 48.13, step 58, from useGameSocket.applyMatchFoundSnapshot). An older snapshot
 * of the game already on the board (task 43.13, P2-08: a reconnect's snapshot arriving after a newer move_made) is
 * ignored; the same or a newer one applies. Accepted risk (review of #828): a game recovered from the database after a
 * Redis loss may carry a lower version than the screen; its moves then come back through the polls once the version
 * passes the shown one. When it is of the same version and the player's move sent from that version
 * is unanswered (task 39.67: gameSocket resends it on the new socket), the board keeps the move instead of taking it back
 * and redoing it a moment later. unansweredMove is asked only then.
 */
export function matchSnapshotStep(data: SnapshotFields & { game_id?: number | string | null },
                                  shownGame: number | null, shownVersion: number,
                                  unansweredMove: (gameId: number) => boolean): MatchSnapshotStep {
    if (!data.game_id) return {kind: 'ignore'};
    const gameId = Number(data.game_id);
    const version = Number(data.state_version || 0);
    const isNewMatch = shownGame !== gameId;
    if (!isNewMatch && data.state_version !== undefined && version < shownVersion) return {kind: 'ignore'};
    const keepBoard = !isNewMatch && version === shownVersion && unansweredMove(gameId);
    return {kind: 'apply', gameId, version, isNewMatch, keepBoard};
}

/**
 * What the board does with the answer of the my-active poll (GET /profile/games/my-active), the WebSocket's safety net
 * (task 48.13, step 61, from useGameSocket's poll):
 * - newGame: the server's active game is not the one shown - it goes on the board (applyMatchFoundSnapshot);
 * - catchUp: the shown game is at a newer version on the server - its moves are caught up with (applyMoveMadeSnapshot);
 * - reconcileClocks: the same position of a running game - its clocks correct a drifted screen (CLOCK_RECONCILE_MS), but
 *   not while the player's own move is on its way: the server still counts the mover's time;
 * - inSync: nothing to do;
 * - missing: the screen shows a running game the server no longer has active (a game_over lost with a dropped socket);
 *   the board counts such answers and finishes the game by its summary after a few in a row (MISSING_GAME_POLLS);
 * - noGame: no active game, and none running on screen.
 * unansweredMove is asked only for the same version of a running game.
 */
export type ActivePollStep = 'newGame' | 'catchUp' | 'reconcileClocks' | 'inSync' | 'missing' | 'noGame';

/** The my-active answer's fields the poll reads. */
export interface ActiveGameAnswer {
    active?: unknown;
    game_id?: number | string | null;
    state_version?: number | string | null;
}

export function activePollStep(active: ActiveGameAnswer | null | undefined,
                               shownGame: number | null, shownVersion: number, finished: boolean,
                               unansweredMove: (gameId: number) => boolean): ActivePollStep {
    if (active && active.active && active.game_id) {
        if (shownGame !== Number(active.game_id)) return 'newGame';
        const version = Number(active.state_version || 0);
        if (version > shownVersion) return 'catchUp';
        if (version === shownVersion && !finished && !unansweredMove(shownGame ?? 0)) return 'reconcileClocks';
        return 'inSync';
    }
    return shownGame && !finished ? 'missing' : 'noGame';
}

/** Both clocks of a snapshot, ms. */
export function snapshotClocks(data: SnapshotFields): { white: number; black: number } {
    const base = Number(data.base_time_ms || FALLBACK_BASE_TIME_MS);
    return {
        white: data.white_time_ms !== undefined ? Number(data.white_time_ms) : base,
        black: data.black_time_ms !== undefined ? Number(data.black_time_ms) : base,
    };
}

/** The clocks an event names (move_made, game_over, berserk): only the sides it carries, ms. */
export function eventClocks(data: Pick<SnapshotFields, 'white_time_ms' | 'black_time_ms'>): { white?: number; black?: number } {
    return {
        ...(data.white_time_ms !== undefined ? {white: Number(data.white_time_ms)} : {}),
        ...(data.black_time_ms !== undefined ? {black: Number(data.black_time_ms)} : {}),
    };
}

/**
 * The clocks of a clock_sync (the server compensated an outage, task 42.17) - only for the position shown, the same
 * state_version: a newer move brings its own clocks. Null - not this position.
 */
export function clockSyncClocks(data: Pick<SnapshotFields, 'state_version' | 'white_time_ms' | 'black_time_ms'>,
                                shown: number): { white: number; black: number } | null {
    if (Number(data.state_version) !== shown) return null;
    return {white: Number(data.white_time_ms), black: Number(data.black_time_ms)};
}

/**
 * The move whose sound a move snapshot plays: the event's SAN, else the last move of its history. Null on the final move
 * - only the outcome is played then; the move's own sound (a check on mate) would come just before the fanfare.
 */
export function moveSoundSan(data: { san?: string; game_over?: boolean }, history: readonly { san: string }[]): string | null {
    if (data.game_over) return null;
    return data.san || (history.length > 0 ? history[history.length - 1].san : '');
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

/** This player's own draw offer is still in force in this snapshot (an offer from someone other than the opponent). */
export function ownDrawOffer(data: SnapshotFields): boolean {
    return data.draw_offer_from !== undefined && data.draw_offer_from !== null
        && Number(data.draw_offer_from) !== Number(data.opponent_id);
}

/**
 * The status line after a snapshot of a game going on that shows no incoming offer (task 39.188): an incoming offer's line
 * is taken away, and so is this player's "offer sent" unless the snapshot shows that offer standing or the socket still
 * has it on its way (offerOnItsWay - gameSocket.hasKeptAction): an offer lost with a dead socket, or one declined or
 * erased by a move while the player was away, is not shown as sent.
 */
export function drawStatusAfterSnapshot(prev: GameStatus | null, data: SnapshotFields, offerOnItsWay: boolean): GameStatus | null {
    if (hasStatusKey(prev, 'status.drawOffered')) return null;
    if (hasStatusKey(prev, 'status.drawOfferSent') && !ownDrawOffer(data) && !offerOnItsWay) return null;
    return prev;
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

/** The fields of GET /profile/games/{id}/summary the missed-game rule reads. */
export interface GameSummaryFields {
    status?: string | null;
    result?: string | null;
}

/**
 * The result of one's own game that ended on the server while its game_over did not reach the board (task 48.13, step
 * 78, from useGameSocket.concludeMissedGame): null while the game is not recorded as over (ask again later); '*' for an
 * aborted game or a finished one with no result written.
 */
export function missedGameResult(summary: GameSummaryFields): string | null {
    if (summary.status !== 'COMPLETED' && summary.status !== 'ABORTED') return null;
    return summary.status === 'ABORTED' ? '*' : (summary.result || '*');
}

/**
 * Which parts a poll tick asks for (step 78): one's own active game (my-active) on every tick of a live game or a search,
 * otherwise once per idleEveryMs; the lobby and Live lists on every tick of a search, otherwise once per idleEveryMs.
 * The last times are performance.now() values (-Infinity - never asked, so the first tick asks at once).
 */
export function pollDue(
    now: number, inGame: boolean, searching: boolean, lastActiveAt: number, lastLobbyAt: number, idleEveryMs: number,
): { activeDue: boolean; lobbyDue: boolean } {
    return {
        activeDue: inGame || searching || now - lastActiveAt >= idleEveryMs,
        lobbyDue: searching || now - lastLobbyAt >= idleEveryMs,
    };
}
