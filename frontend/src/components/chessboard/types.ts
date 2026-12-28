// --- FILE: frontend/src/components/chessboard/types.ts ---
// Types of the lobby, Live games and chat (extracted from Chessboard.tsx). Where the data comes from: the lobby and in-progress
// game lists are HTTP polling every 1.5 s (GET /profile/matchmaking/queue and /profile/games/live, the useGameSocket hook),
// chat messages are the WebSocket chat_message event.

import type {RatingCategory} from '../../services/profile';

/** A game in progress between humans in the "Live" list (a row of the GET /profile/games/live response). */
export interface LiveGameItem {
    game_id: number;
    white_username: string;
    white_rating: number;
    black_username: string;
    black_rating: number;
    base_time_ms: number;
    increment_ms: number;
    spectators_count: number;
    /** false means a friendly game (unrated). */
    is_rated?: boolean;
    /** A side played by a bot (house bots in arenas, task 41.36). */
    white_bot?: boolean;
    black_bot?: boolean;
    /** A side's rating is still provisional: "?" after it (task 46.6). */
    white_provisional?: boolean;
    black_provisional?: boolean;
    /** Time-control category computed by the server (the lobby filter). */
    category?: RatingCategory;
}

/** Game chat message as it is stored on the client (assembled from a chat_message event). */
export interface ChatMessageItem {
    sender: string;
    /** Text typed by the player; empty for a quick phrase: its text is taken from the catalog by code. */
    text: string;
    preset?: ChatPresetId;
    timestamp: number;
}

/** Quick phrase codes: the same list as CHAT_PRESETS on the server (src/api/websockets.py). */
export const QUICK_CHAT_PRESETS = ['good_luck', 'thanks', 'nice_move', 'time_trouble'] as const;

export type ChatPresetId = typeof QUICK_CHAT_PRESETS[number];

/** Validation of a quick phrase code from a server event: an unknown code is not shown as a phrase. */
export function isChatPreset(value: unknown): value is ChatPresetId {
    return typeof value === 'string' && (QUICK_CHAT_PRESETS as readonly string[]).includes(value);
}

/** A pawn move to the last rank that awaits a piece choice; isPremove means the promotion was set by a premove. */
export interface PendingPromotion {
    from: string;
    to: string;
    color: 'w' | 'b';
    isPremove?: boolean;
}

/** Open challenge in the lobby (a row of the GET /profile/matchmaking/queue response). */
export interface QueuePlayer {
    /** null - a child this viewer may not see (task 39.214a): no number follows the child from challenge to challenge. */
    user_id: number | null;
    /** The challenge's opaque handle, new with every challenge: the lobby accepts by it (task 39.214a). */
    ticket: string;
    /** null - a child this viewer may not see (task 44.5); the row keeps its place. */
    username: string | null;
    hidden?: boolean;
    rating: number | null;
    base_time_ms: number;
    increment_ms: number;
    /** false means a challenge to a friendly game. */
    rated?: boolean;
    /** Time-control category computed by the server (the lobby filter). */
    category?: RatingCategory;
    /** The challenger's rating is still provisional: "?" after it (task 46.6); null for a hidden child, like the rating. */
    provisional?: boolean | null;
    /**
     * What accepting would change the viewer's rating by (task 53.13), computed by the server; absent for a guest, for
     * one's own or a casual challenge, for a viewer with the fair-play flag and for a child the viewer may not see.
     */
    stakes?: RatingStakes;
}

/** A rating change for each result of a game, from the viewer's side (src/services/rating.py rating_stakes). */
export interface RatingStakes {
    win: number;
    draw: number;
    loss: number;
}

/**
 * The server's refusals that end the player's own lobby challenge (task 41.26) - the matchmaker's answers to join_queue
 * itself (src/services/matchmaker.py: the player is already playing, the control is not valid; tests/
 * test_search_ending_codes.py walks join_queue's calls for them). They end the search only as the answer to this tab's
 * join (serverRefusal.ts, TabGames.joinPending; task 39.132): the refusal names no action and reaches every tab of the
 * player, and the same codes answer other requests too - another tab's join, an invitation, an arena round. Any other
 * error - of a chat line, an offer, a spectated game, an accept (rating_out_of_range), a rate limit, an internal error -
 * leaves the challenge in the lobby and the board searching. The opposite rule (end the search on every code but a list)
 * closed a waiting challenge whenever an unrelated refusal arrived; a join that really failed is repeated over HTTP
 * anyway (useGameSocket, SOCKET_FALLBACK_MS), and its own search-ending refusal ends the search there too (task 39.132).
 */
export const SEARCH_ENDING_CODES: ReadonlySet<string> = new Set([
    'self_in_game',
    'invalid_time_control',
]);

/**
 * The server's refusals that only pause the player's own lobby search (task 39.130): new games wait while an update
 * hands over to the new API, a few seconds (server_draining, src/services/drain.py; owner decision of 22.12.2026 - an
 * update must not make players wait). The search stays on and joins again when the drain ends (useGameSocket:
 * server_drain_ended, or DRAIN_REJOIN_MS later); after DRAIN_PATIENCE refusals in a row it ends like the codes above.
 */
export const SEARCH_PAUSING_CODES: ReadonlySet<string> = new Set([
    'server_draining',
]);

/** A player of the game on the board: the name, the rating as shown, and the sponsor badge (task 25.4). */
export interface GamePlayer {
    username: string;
    rating: string;
    sponsor?: boolean;
    /** Today's best tournament place, 1-3 (src/services/player_marks.py). */
    podium?: number | null;
    /** The player is a bot (house bots in arenas, task 41.36). */
    bot?: boolean;
    /** The rating in this game's category is still provisional (fewer than 30 rated games, task 46.6). */
    provisional?: boolean;
}
