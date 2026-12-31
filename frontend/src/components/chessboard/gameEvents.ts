// --- FILE: frontend/src/components/chessboard/gameEvents.ts ---
// The fields of a live game's server events the board reads (task 48.16): one type for the payloads useGameSocket.ts
// handles, instead of `any`, so the type checker sees a misspelt or wrongly typed field. Built from the server's events
// (src/api/websockets.py: match_found and GET /profile/games/my-active through _match_payload, move_made through
// _move_payload, game_over, berserk, spectate_started, chat_message, chat_history, draw and rematch offers, error) and
// the snapshot helpers (gameSnapshot.ts SnapshotFields, serverRefusal.ts ServerPosition, offerEvents.ts
// OpponentGoneFields). Every field is optional: each event carries only its own; the handlers still check what they
// read, as before. One side's rating change and the player's own result line (sideRatingChange, ownRatingLine) are
// read here too (48.13 step 39), and the berserk marks of match_found, spectate_started and berserk (berserkFrom, step
// 101). Which game an event is about (eventForShownGame, eventForOwnGame, step 111) is decided here as well.

import type {SnapshotFields} from './gameSnapshot';

/** A live game's event or snapshot as the server sends it; only the fields the board reads. */
export interface GameEvent extends SnapshotFields {
    game_id?: number | string | null;
    /** The player's colour in a match_found snapshot. */
    color?: string;
    /** The position: FEN (null in a snapshot of a game without one) and the game record. */
    fen?: string | null;
    pgn?: string;
    san?: string;
    /** standard | chess960 (21.3): a 960 game is played on the main board too, by the Fischer rules (task 48.35). */
    variant?: string;
    is_rated?: boolean;
    hourglass?: boolean;
    increment_ms?: number;
    /** move_made: the move ended the game; game_over: the result and why. */
    game_over?: boolean;
    result?: string | null;
    reason?: string | null;
    /** An arena first-move no-show (task 46.5). */
    no_show?: unknown;
    /** Rating changes in game_over. */
    white_delta?: number;
    black_delta?: number;
    white_new_rating?: number;
    black_new_rating?: number;
    /** Berserk (33.3). */
    berserk_allowed?: boolean;
    white_berserk?: boolean;
    black_berserk?: boolean;
    /** Below how many half-moves an agreed draw brings no arena points; 0 - no such rule (task 46.6, earlyDraw.ts). */
    early_draw_plies?: number;
    /** The opponent dropped out (41.4). */
    opponent_gone_ms?: number | string | null;
    claim_after_ms?: number | string | null;
    max_wait_ms?: number | string | null;
    /** An invitation (invite_created) or a refusal's error code (error), its parameters and the server's text. */
    code?: string;
    params?: unknown;
    message?: unknown;
    action?: string;
    /** A refusal of a move echoes that move's command id (websockets._echoed_command_id, task 39.67). */
    command_id?: string;
    /** Chat: one message (chat_message) or the history (chat_history). */
    sender?: string;
    text?: string;
    preset?: unknown;
    timestamp?: number;
    messages?: unknown;
    active?: boolean;
}

/** The rating changes a finished game brings (game_over, or a saved bot game's answer). */
export type RatingChange = Pick<GameEvent, 'white_delta' | 'black_delta' | 'white_new_rating' | 'black_new_rating'>;

/** One side's rating change (task 48.13, step 39): the delta and the new rating, each as the server sent it. */
export function sideRatingChange(change: RatingChange | null, side: 'white' | 'black'): { delta?: number; rating?: number } {
    if (!change) return {};
    return side === 'white'
        ? {delta: change.white_delta, rating: change.white_new_rating}
        : {delta: change.black_delta, rating: change.black_new_rating};
}

/** The player's own line in a rated game's result: both numbers known, otherwise none. */
export function ownRatingLine(change: RatingChange | null, side: 'white' | 'black', rated: boolean): { rating: number; delta: number } | null {
    const {delta, rating} = sideRatingChange(change, side);
    return rated && typeof rating === 'number' && typeof delta === 'number' ? {rating, delta} : null;
}

/** "Berserk" in an arena game (33.3): whether it is available in the game and who played it. */
export interface BerserkState {
    allowed: boolean;
    white: boolean;
    black: boolean;
}

/** The berserk marks of an event (match_found, spectate_started, berserk); an absent field means "no". */
export function berserkFrom(data: GameEvent): BerserkState {
    return {allowed: data.berserk_allowed === true, white: data.white_berserk === true, black: data.black_berserk === true};
}

/**
 * An event is about a game the board shows: the player's own or the watched one. An event without a game id (an older
 * server message) is taken as the board's (task 48.13, step 111; the rule was useGameSocket's isCurrentGameEvent).
 */
export function eventForShownGame(data: Pick<GameEvent, 'game_id'> | null | undefined, ownGameId: number | null,
                                  watchedGameId: number | null): boolean {
    if (data?.game_id === undefined || data?.game_id === null) return true;
    const id = Number(data.game_id);
    return id === ownGameId || id === watchedGameId;
}

/** An event is about the player's own game, not a watched one: a spectator needs no draw or rematch offer. Without an own
 * game, never; an event without a game id is the own game's. */
export function eventForOwnGame(data: Pick<GameEvent, 'game_id'> | null | undefined, ownGameId: number | null): boolean {
    if (ownGameId === null) return false;
    if (data?.game_id === undefined || data?.game_id === null) return true;
    return Number(data.game_id) === ownGameId;
}
