// --- FILE: frontend/src/components/chessboard/gameActions.ts ---
// Which way a game control goes, by pure rules (task 48.13, step 109; these were inline in Chessboard.tsx's handlers):
// cancelling a game, a rematch, leaving a finished game with a rematch pending, taking a move back on the free board or in
// a friendly bot game, and the increments a coach's take-back removes. Input: the board's state (whether a bot game or a
// server game is on the board, the result, the plies played). The handlers do the work (socket, server, clocks); no
// network here.

import type {RematchStatus} from './GameControlsPanel';

/** The board's state the game controls depend on. */
export interface GameActionState {
    /** A bot game is on the board (useBotGame's active bot). */
    botGame: boolean;
    /** The server runs a game on this board (a game against a person). */
    serverGame: boolean;
    /** The game has a result. */
    over: boolean;
    /** Half-moves played. */
    plies: number;
}

/** How many plies a game against a person may have for its cancel to be offered: the server's own rule (abort_game). */
export const SERVER_ABORT_PLIES = 2;

/**
 * Where a cancel goes: 'bot' - a bot game of the board's own, ended here (and on the server for a ladder or tournament
 * game), only while botGameControls allows it (before the player's first move); 'server' - a game against a person
 * before its second ply, the server decides; null - nothing to cancel.
 */
export function abortRoute(state: GameActionState, canAbortBotGame: boolean): 'bot' | 'server' | null {
    if (state.botGame && !state.serverGame) return canAbortBotGame ? 'bot' : null;
    if (!state.serverGame || state.over || state.plies >= SERVER_ABORT_PLIES) return null;
    return 'server';
}

/** A rematch once the game is over: an offer through the server to a person, a new game at once against a bot. */
export function rematchRoute(state: GameActionState): 'offer' | 'bot' | null {
    if (!state.over) return null;
    if (state.serverGame) return 'offer';
    return state.botGame ? 'bot' : null;
}

/** Leaving a finished game against a person withdraws a rematch offer still pending, either side's: the opponent could
 * otherwise accept it later and pull the player into a game they no longer expect. */
export function withdrawsRematch(rematch: RematchStatus): boolean {
    return rematch === 'offered_by_me' || rematch === 'offered_by_opponent';
}

/** A take-back on the free board or in a friendly bot game: never in a game the server runs, while spectating, before a
 * move, while the bot thinks, after the result, or in a counted (ladder or tournament) bot game. */
export function canTakeBack(state: GameActionState, extra: {spectating: boolean; botThinking: boolean; counted: boolean}): boolean {
    return !state.serverGame && !extra.spectating && state.plies > 0 && !extra.botThinking && !state.over && !extra.counted;
}

/**
 * The increments a coach's take-back removes in a bot game, one per side whose move is undone: the player's own move
 * always, the bot's reply too when it came before the advice (more than one ply undone). The free board has no clock.
 */
export function takeBackIncrements(botGame: boolean, pliesUndone: number): {mine: number; theirs: number} {
    if (!botGame) return {mine: 0, theirs: 0};
    return {mine: 1, theirs: pliesUndone > 1 ? 1 : 0};
}
