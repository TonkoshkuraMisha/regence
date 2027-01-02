// --- FILE: frontend/src/components/chessboard/serverRefusal.ts ---
// What a tab does with the server's refusal (the "error" event), a position the server sends back and the answer to its
// request to watch a game (task 48.13, steps 57 and 59: the rules out of useGameSocket, which keeps only applying
// them). The server sends both to every tab of the player (task 51.3), so each rule first asks whether the event is
// this tab's at all: its own game, the game it watches, or the game it has just asked to watch. Refusal codes come from
// src/core/errors.py; SEARCH_ENDING_CODES (types.ts) lists the ones that end the player's own search, SEARCH_PAUSING_CODES
// the ones that only pause it (task 39.130) - both only as the answer to this tab's join (tasks 39.130, 39.132). A
// refused move of the own game goes back on the board: to the position the refusal carries, or - a coded refusal of this
// tab's own waiting move without one (task 39.185) - to the last position the server gave the board, which the socket
// hook keeps.

import {SEARCH_ENDING_CODES, SEARCH_PAUSING_CODES} from './types';

/** The refusal of a second draw offer at one position (websockets._offer_draw). */
export const DRAW_OFFER_TOO_SOON = 'draw_offer_too_soon';

/**
 * Whether a refusal answers this tab's draw offer that the socket sent again after the reconnect snapshot (task 39.188,
 * gameSocket.wasResentDrawOffer): draw_offer_too_soon for its own game means the first copy did arrive and was declined
 * while the socket was dead. No error is shown - the player never offered twice - and the offer is taken away.
 */
export function isResentOfferRefusal(data: {code?: unknown; game_id?: unknown}, ownGameId: number | null,
                                     wasResent: (gameId: number) => boolean): boolean {
    return data.code === DRAW_OFFER_TOO_SOON && ownGameId !== null && Number(data.game_id) === ownGameId
        && wasResent(ownGameId);
}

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

/**
 * The game a (re)connected tab asks to watch again, or null (audit 39.253). The server drops a spectator whose last board
 * was gone longer than its grace (connection_manager.BOARD_GRACE_S) and sends no snapshot of a watched game on connect,
 * so a spectator's board froze after a drop while its clock ran to zero. A request still unanswered is sent again; the
 * watched game only while it is not over (a finished board stays as it is); never during the tab's own live game.
 */
export function watchToRenew(watching: number | null, askedToWatch: number | null, ownGame: number | null,
                             finished: boolean): number | null {
    if (ownGame && !finished) return null;
    if (askedToWatch) return askedToWatch;
    return watching && !finished ? watching : null;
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
    /**
     * The refusal answers a move this tab sent and was waiting for (gameSocket.wasRefused, by the echoed command id; task
     * 39.185). A refusal reaches every tab of the player: another tab's move, a move move_made had already answered (a
     * late refusal of a copy) or another action of the game is not a move this tab showed and has to take back.
     */
    refusedOwnMove: boolean;
    /**
     * Another make_move of the own game still waits for its answer (gameSocket.hasUnansweredMove): that answer settles
     * the board (task 39.185).
     */
    moveOnItsWay: boolean;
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
    /**
     * A coded refusal of this tab's own waiting move of its running game that carries no position (task 39.185):
     * internal_error and db_busy after a failed handler, a refused move right after a Redis loss. The move shown at once
     * was never confirmed and the server still counts the mover's clock: the board goes back to the last position the
     * server gave it. That position already holds every confirmed move, so the board never goes back past one.
     */
    restoreLastPosition: boolean;
}

/**
 * The plan for a refusal on this tab, or null when the refusal is not this tab's: it names another game, or it is
 * "you are already playing" for a duplicated start (WS + HTTP, a retry after reconnect) while the own game runs. A
 * watch refusal changes only the watching; any other coded refusal may end the search (task 41.26) or pause it (task
 * 39.130) when it answers this tab's join (task 39.132). A refused move with a position of the own game takes the move
 * back to it; a coded refusal of this tab's own waiting move without one returns the board to its last server position
 * (task 39.185); an uncoded refusal without a position - reject_move's game_inactive, the game is over (task 39.71) -
 * takes nothing back.
 */
export function refusalPlan(data: RefusalFields, tab: TabGames): RefusalPlan | null {
    const namedGame = data.game_id == null ? null : Number(data.game_id);
    if (namedGame !== null && namedGame !== tab.ownGame && namedGame !== tab.watching && namedGame !== tab.askedToWatch) return null;
    if (data.code === 'self_in_game' && tab.ownGame && !tab.ownFinished) return null;
    const plan: RefusalPlan = {
        showMessage: Boolean(data.code), forgetWatchRequest: false, leaveWatchedGame: false, endSearch: false,
        pauseSearch: false, takeBackMove: false, restoreLastPosition: false,
    };
    if (data.code && SPECTATE_REFUSALS.has(data.code)) {
        plan.forgetWatchRequest = namedGame !== null && namedGame === tab.askedToWatch;
        plan.leaveWatchedGame = data.code === 'spectate_unavailable' && namedGame !== null && namedGame === tab.watching;
        return plan;
    }
    plan.endSearch = Boolean(data.code) && SEARCH_ENDING_CODES.has(data.code as string) && tab.joinPending;
    plan.pauseSearch = Boolean(data.code) && SEARCH_PAUSING_CODES.has(data.code as string) && tab.joinPending;
    plan.takeBackMove = Boolean(data.fen || data.pgn) && isOwnGamePosition(data, tab.ownGame, tab.watching, tab.shownVersion);
    plan.restoreLastPosition = refusesOwnMoveWithoutPosition(data, namedGame, tab);
    return plan;
}

/**
 * Whether a refusal is a coded one of this tab's own waiting move of its running game with no position (task 39.185).
 * An uncoded one - reject_move's game_inactive - means the game is over, and the board stays (task 39.71).
 */
function refusesOwnMoveWithoutPosition(data: RefusalFields, namedGame: number | null, tab: TabGames): boolean {
    if (!data.code || data.fen || data.pgn) return false;
    return tab.refusedOwnMove && namedGame !== null && namedGame === tab.ownGame && tab.watching === null
        && !tab.ownFinished && !tab.moveOnItsWay;
}
