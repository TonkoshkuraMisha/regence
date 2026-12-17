// --- FILE: frontend/src/services/watch.ts ---
// "Watch" (task 16.3): ongoing games (/profile/games/live), games of players against bots (/watch/bot-games, owner's
// report of 11.12.2026), master archive with filters, "Game of the day" and "fun collections" (/watch/*).
// Routes - src/api/watch.py and src/api/profile.py (ongoing games); all open without sign-in. The archive - historical
// master games loaded from PGN (src/db/seed.py); collections are precomputed by scripts/build_collections.py
// (table collection_entries), the server only serves them. The two polled lists - games between people and games
// against bots - are checked on arrival against the rows the server builds (task 48.16).

import type {LiveGameItem} from '../components/chessboard/types';
import {apiChecked, apiRequest} from './http';
import {arrayOf, isBoolean, isNumber, isString, shape} from './responseShape';
import type {Guard} from './responseShape';

/** Master archive game in a list: players, year, place, result and opening code. */
export interface ArchiveGame {
    id: number;
    white: string;
    black: string;
    year: string | null;
    site: string | null;
    result: string | null;
    eco: string | null;
}

/**
 * A game of a player against a bot going on now (GET /watch/bot-games, src/services/live_bot_games.py): the position
 * after the bot's last reply, refreshed on every bot move. bot_id - a historical bot or "custom" (a workshop opponent).
 */
export interface BotGameItem {
    username: string;
    bot_id: string;
    player_color: 'white' | 'black';
    fen: string;
    last_move: string;
    move_number: number;
}

/** Archive filters (GET /watch/archive): part of a player's name, years, opening code, result and page offset. */
export interface ArchiveFilters {
    player?: string;
    year_from?: number;
    year_to?: number;
    eco?: string;
    result?: '1-0' | '0-1' | '1/2-1/2';
    offset?: number;
}

/** Keys of the "fun collections" - the same as on the server (src/services/collections.py); titles are in the catalog. */
export const COLLECTIONS = ['shortest', 'checks', 'capture_streak', 'peaceful', 'promotions', 'pawn_wars', 'stalemates'] as const;
export type CollectionKey = typeof COLLECTIONS[number];

/** Games between people in progress: the "Watch" page and the lobby poll of useGameSocket read it. */
export const LIVE_PATH = '/profile/games/live';

/**
 * A game between people in progress (src/api/profile.py get_live_games): the players, their ratings, the control and the
 * spectators; the bot marks, the rating flag and the category are checked when present.
 */
export const isLiveGameList: Guard<LiveGameItem[]> = arrayOf(shape<LiveGameItem>({
    game_id: isNumber, white_username: isString, white_rating: isNumber, black_username: isString, black_rating: isNumber,
    base_time_ms: isNumber, increment_ms: isNumber, spectators_count: isNumber,
}, {is_rated: isBoolean, white_bot: isBoolean, black_bot: isBoolean, white_provisional: isBoolean,
    black_provisional: isBoolean, category: isString}));

/** A game of a player against a bot (src/api/watch.py bot_games): the player, the bot, the position and the last move. */
export const isBotGameList: Guard<BotGameItem[]> = arrayOf(shape<BotGameItem>({
    username: isString, bot_id: isString, player_color: isString, fen: isString, last_move: isString, move_number: isNumber,
}));

/** GET to /api/v1 via the shared http.ts wrapper (the token is sent if the player is signed in; open routes ignore it). */
const get = <T>(path: string) => apiRequest<T>(path);

/** Archive page size (limit parameter). */
export const PAGE_SIZE = 20;

export const watchApi = {
    /** Games between humans in progress right now. */
    live: () => apiChecked(LIVE_PATH, isLiveGameList),
    /** Games of players against bots in progress (positions after the bots' last replies). */
    botGames: () => apiChecked('/watch/bot-games', isBotGameList),
    archive: (filters: ArchiveFilters) => {
        const params = new URLSearchParams({limit: String(PAGE_SIZE)});
        for (const [key, value] of Object.entries(filters)) {
            if (value !== undefined && value !== '' && value !== null) params.set(key, String(value));
        }
        return get<{ total: number; items: ArchiveGame[] }>(`/watch/archive?${params}`);
    },
    /** "Game of the day" - one for everyone: a decisive archive game picked by date; null - the archive is empty. */
    gameOfTheDay: () => get<{ date?: string; game: ArchiveGame | null }>('/watch/game-of-the-day'),
    /** Collections: games by place, value - the collection's metric (number of checks, game length, etc.). */
    collections: () => get<{ collections: Record<CollectionKey, (ArchiveGame & { value: number })[]> }>('/watch/collections'),
};
