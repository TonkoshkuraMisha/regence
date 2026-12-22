// --- FILE: frontend/src/components/chessboard/serverRefusal.ts ---
// What a tab does with the server's refusal (the "error" event), a position the server sends back and the answer to its
// request to watch a game (task 48.13, steps 57 and 59: the rules out of useGameSocket, which keeps only applying
// them). The server sends both to every tab of the player (task 51.3), so each rule first asks whether the event is
// this tab's at all: its own game, the game it watches, or the game it has just asked to watch. Refusal codes come from
// src/core/errors.py; SEARCH_ENDING_CODES (types.ts) lists the ones that end the player's own search, SEARCH_PAUSING_CODES
// the ones that only pause it (task 39.130) - both only as the answer to this tab's join (tasks 39.130, 39.132).

import {SEARCH_ENDING_CODES, SEARCH_PAUSING_CODES} from './types';

/** A position as the server sends it in a refusal, a move_ack or a snapshot (only the fields read from it). */
export interface ServerPosition {
    game_id?: number | string | null;
    state_version?: number | string | null;
    fen?: string | null;
    pgn?: string;
}

/**
 * Whether a position carried by a refusal or a move_ack may go on this tab's board (task 51.3). Another tab may play a
 * bot, watch someone else's game or show an older game: the position must name this tab's own live game (not a watched
 * one) and must not be older than the version the board already shows - a late answer never takes the board back. A
 * position without a version (an old server) is trusted on the game id alone.
 */
export function isOwnGamePosition(data: ServerPosition | null | undefined, ownGameId: number | null, watchingGameId: number | null,
                                  shownVersion: number): boolean {
    if (ownGameId === null || watchingGameId !== null) return false;
    if (data?.game_id == null || Number(data.game_id) !== ownGameId) return false;
    return data.state_version == null || Number(data.state_version) >= shownVersion;
}

/**
 * What a tab does with the answer to a request to watch a game (spectate_started; task 48.13, step 59, from
 * useGameSocket). The server sends it to every tab of the player (task 39.99): only the tab that asked for this very
 * game applies it - another would drop its bot game, or send leave_spectate, which the server applies by user and so
 * stops the asking tab's moves. If the tab's own game started while the answer was on its way, the tab does not become
 * a spectator: it gives the watch back (leave). Otherwise it watches.
 */
export function spectateAnswerStep(answeredGame: number, askedToWatch: number | null, ownGame: number | null,
                                   ownFinished: boolean): 'ignore' | 'leave' | 'watch' {
    if (answeredGame !== askedToWatch) return 'ignore';
    return ownGame && !ownFinished ? 'leave' : 'watch';
}

/** Refusals of a request to watch a game (spectate_game): they name the game asked for. */
const SPECTATE_REFUSALS: ReadonlySet<string> = new Set(['spectate_unavailable', 'spectators_full']);

/** A refusal as the server sends it: an optional code, the game it names and, for a refused move, the position. */
export interface RefusalFields extends ServerPosition {
    code?: string;
}

/**
 * The games this tab has: its own (and whether it ended), the watched one, the one it asked to watch, the shown version,
 * and whether its own queue join waits for an answer.
 */
export interface TabGames {
    ownGame: number | null;
    ownFinished: boolean;
    watching: number | null;
    askedToWatch: number | null;
    shownVersion: number;
    /**
     * This tab sent join_queue and has no answer yet (queue_joined, a game, or a refusal read as the join's). A lobby
     * refusal names no action and reaches every tab of the player (task 51.3): only such a tab reads a search-ending or a
     * drain refusal as its own join's (tasks 39.132, 39.130) - the same refusal of an accept, an invitation, a rematch or
     * another tab's join leaves the search alone.
     */
    joinPending: boolean;
}

/** What the tab does with a refusal; each part is independent. */
export interface RefusalPlan {
    /** A coded refusal: its text (from the catalog by code) goes to the status line. */
    showMessage: boolean;
    /** The refusal answers this tab's request to watch: the request is forgotten. */
    forgetWatchRequest: boolean;
    /** The watched game can no longer be watched (over, gone, a child joined): the board leaves it, the text stays. */
    leaveWatchedGame: boolean;
    /** A refusal (SEARCH_ENDING_CODES) of this tab's join waiting for its answer: the search ends. */
    endSearch: boolean;
    /**
     * A refusal for a drain (SEARCH_PAUSING_CODES) of this tab's join waiting for its answer: the search stays on and joins
     * again after the drain (useGameSocket).
     */
    pauseSearch: boolean;
    /** A refused move of this tab's own game with its position: the move shown at once is taken back. */
    takeBackMove: boolean;
}

/**
 * The plan for a refusal on this tab, or null when the refusal is not this tab's: it names another game, or it is
 * "you are already playing" for a duplicated start (WS + HTTP, a retry after reconnect) while the own game runs. A
 * watch refusal changes only the watching; any other coded refusal may end the search (task 41.26) or pause it (task
 * 39.130) when it answers this tab's join (task 39.132); a refusal without a position - coded, or reject_move's game_inactive (task 39.71) - takes nothing back.
 */
export function refusalPlan(data: RefusalFields, tab: TabGames): RefusalPlan | null {
    const namedGame = data.game_id == null ? null : Number(data.game_id);
    if (namedGame !== null && namedGame !== tab.ownGame && namedGame !== tab.watching && namedGame !== tab.askedToWatch) return null;
    if (data.code === 'self_in_game' && tab.ownGame && !tab.ownFinished) return null;
    const plan: RefusalPlan = {
        showMessage: Boolean(data.code), forgetWatchRequest: false, leaveWatchedGame: false, endSearch: false,
        pauseSearch: false, takeBackMove: false,
    };
    if (data.code && SPECTATE_REFUSALS.has(data.code)) {
        plan.forgetWatchRequest = namedGame !== null && namedGame === tab.askedToWatch;
        plan.leaveWatchedGame = data.code === 'spectate_unavailable' && namedGame !== null && namedGame === tab.watching;
        return plan;
    }
    plan.endSearch = Boolean(data.code) && SEARCH_ENDING_CODES.has(data.code as string) && tab.joinPending;
    plan.pauseSearch = Boolean(data.code) && SEARCH_PAUSING_CODES.has(data.code as string) && tab.joinPending;
    plan.takeBackMove = Boolean(data.fen || data.pgn) && isOwnGamePosition(data, tab.ownGame, tab.watching, tab.shownVersion);
    return plan;
}
