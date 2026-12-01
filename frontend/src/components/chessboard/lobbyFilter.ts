// --- FILE: frontend/src/components/chessboard/lobbyFilter.ts ---
// Lobby filter by game type (pure rules, no React): the time-control category and rated/casual. The category of a
// challenge or a Live game is computed by the server (`category` in GET /profile/matchmaking/queue and
// GET /profile/games/live, src/services/rating.classify_time_control); the client never classifies by itself.
// The chosen filter is remembered per browser in localStorage (a viewer convenience; a missing or broken value means
// "show everything").

import type {RatingCategory} from '../../services/profile';

/** Category chips in display order; 'all' disables the category condition. */
export const LOBBY_CATEGORIES: readonly ('all' | RatingCategory)[] = ['all', 'bullet', 'blitz', 'rapid', 'classical'];
/** Game type chips; 'all' disables the rated/casual condition. */
export const LOBBY_RATED_MODES = ['all', 'rated', 'casual'] as const;

export type LobbyRatedMode = typeof LOBBY_RATED_MODES[number];

export interface LobbyFilter {
    category: 'all' | RatingCategory;
    rated: LobbyRatedMode;
}

export const NO_LOBBY_FILTER: LobbyFilter = {category: 'all', rated: 'all'};

/** The fields of a lobby row the filter looks at (challenges say `rated`, Live games say `is_rated`). */
export interface LobbyFilterable {
    category?: RatingCategory;
    rated?: boolean;
    is_rated?: boolean;
}

/** Whether a row passes the filter. A row without the field (an older server) is unrated only when it says so. */
export function matchesLobbyFilter(row: LobbyFilterable, filter: LobbyFilter): boolean {
    if (filter.category !== 'all' && row.category !== filter.category) return false;
    if (filter.rated === 'all') return true;
    const isRated = (row.rated ?? row.is_rated) !== false;
    return filter.rated === 'rated' ? isRated : !isRated;
}

/** Whether the filter hides anything at all (for the "show all" reset). */
export function isLobbyFilterActive(filter: LobbyFilter): boolean {
    return filter.category !== 'all' || filter.rated !== 'all';
}

const STORAGE_KEY = 'regence_lobby_filter';

/** The saved filter, or no filter when storage is unavailable or holds an unknown value. */
export function readLobbyFilter(): LobbyFilter {
    try {
        const saved = JSON.parse(localStorage.getItem(STORAGE_KEY) ?? 'null') as Partial<LobbyFilter> | null;
        if (saved && LOBBY_CATEGORIES.includes(saved.category as LobbyFilter['category'])
            && LOBBY_RATED_MODES.includes(saved.rated as LobbyRatedMode)) {
            return {category: saved.category as LobbyFilter['category'], rated: saved.rated as LobbyRatedMode};
        }
    } catch {
        // Private window or blocked storage: the lobby simply starts unfiltered.
    }
    return NO_LOBBY_FILTER;
}

/** Remembers the filter for the next visit; a storage failure is harmless (the filter still applies now). */
export function saveLobbyFilter(filter: LobbyFilter): void {
    try {
        localStorage.setItem(STORAGE_KEY, JSON.stringify(filter));
    } catch {
        // See readLobbyFilter.
    }
}
