// --- FILE: frontend/src/services/profile.ts ---
// Player profile and leaderboard: GET /api/v1/profile/<name> (profile, ladder, arena trophies), /stats (totals over all
// games), /games (paged; for master champions — their PGN archive), /rating-history (rating values saved by the
// server when games finish), /profile/leaderboard. Routes — src/api/profile.py; everything is open without login.
// Used by Profile.tsx, ChampionGames.tsx and Leaderboard.tsx. Request and errors — the common apiRequest (http.ts); the
// profile, the games page, the rating chart and the leaderboard are checked on arrival (apiChecked - task 48.16).

import {apiChecked, apiRequest} from './http';
import {arrayOf, isBoolean, isNumber, isString, nullable, shape} from './responseShape';
import type {Guard} from './responseShape';

/** "+12", "-8", "0": a signed rating change (profile chart, game summary). */
export function formatRatingDelta(delta: number): string {
    if (delta > 0) return `+${delta}`;
    if (delta < 0) return `${delta}`;
    return '0';
}

/** Rating category by time control; the same codes on the server. */
export type RatingCategory = 'bullet' | 'blitz' | 'rapid' | 'classical';

/** Player profile as served by GET /profile/<name>. */
export interface UserProfile {
    id: number;
    username: string;
    avatar?: string | null;
    /** The sponsor badge (task 25.4, components/SponsorBadge.tsx). */
    sponsor?: boolean;
    /** Today's best tournament place, 1-3 (components/PodiumCup.tsx, src/services/player_marks.py). */
    podium?: number | null;
    /** Kid mode (task 23.1): messages to this player are closed, so "Message" is hidden. */
    kid_mode?: boolean;
    bullet_rating: number;
    blitz_rating: number;
    rapid_rating: number;
    classical_rating: number;
    /** The categories still provisional, fewer than 30 rated games (src/services/rating.provisional_categories, task 46.6). */
    provisional?: string[];
    created_at: string;
    /** Club ladder: a separate rating of games against bots without hints and takebacks. */
    ladder?: { rating: number; games: number; step: number; total: number };
    /** The club title code (task 17.6; the profile header shows it, task 44.2): achievements.titles.<code>. */
    title?: string;
    /** Arena trophies (task 33.5): first, second and third places — src/services/arena_awards.py. */
    arena_trophies?: { gold: number; silver: number; bronze: number };
}

/** Player totals over all games (GET /stats): computed by the server, not by the client from a loaded page. */
export interface PlayerStats {
    total: number;
    wins: number;
    draws: number;
    losses: number;
    rated_games: Record<RatingCategory, number>;
}

/** Game in a player's history or in a champion's archive. */
export interface ProfileGame {
    game_id: number;
    /** null - a player the viewer may not see (a child, task 44.5); the client shows "Hidden player" (PlayerNameLink). */
    white_username: string | null;
    white_rating: number | null;
    white_hidden?: boolean;
    black_username: string | null;
    black_rating: number | null;
    black_hidden?: boolean;
    status: string;
    is_rated: boolean;
    /** The player used the mentor (task 11.3). */
    assisted?: boolean;
    /** Blindfold play (task 19.5): level and peeks. */
    blindfold?: number | null;
    peeks?: number | null;
    result: string;
    /**
     * An arena first-move no-show (task 42.17): aborted, with no moves, and counted by the arena as a win for the side
     * that moved - result is that count.
     */
    no_show?: boolean;
    pgn_date: string | null;
    site: string | null;
    eco: string | null;
    finished_at: string | null;
}

/** Page of games: items and total count. */
export interface ProfileGamesPage {
    items: ProfileGame[];
    total: number;
}

/** Rating after a game and its change from that game (GET /rating-history). */
export interface RatingPoint {
    /** null - a forfeit in a tournament with bots: no game exists (kind "forfeit", cold audit 16.12.2026, item 5). */
    game_id: number | null;
    finished_at: string;
    rating: number;
    delta: number;
    /** What changed the rating: a game, a compensation after a cheater, a tournament forfeit. */
    kind?: 'game' | 'compensation' | 'forfeit';
    /** The tournament of a forfeit (kind "forfeit"). */
    tournament_id?: number;
}

/** Leaderboard row. */
export interface LeaderboardEntry {
    rank: number;
    avatar?: string | null;
    /** The sponsor badge (task 25.4, components/SponsorBadge.tsx). */
    sponsor?: boolean;
    /** Today's best tournament place, 1-3 (components/PodiumCup.tsx, src/services/player_marks.py). */
    podium?: number | null;
    username: string;
    rating: number;
    /** The rating is still provisional in this category: "?" after it (task 46.6). */
    provisional?: boolean;
}

/**
 * The profile fields the profile page reads (task 48.16): the name and the four ratings must be there; the badges, the
 * ladder and the trophies are checked when present, so the page shows a broken answer as a message instead of crashing.
 */
export const isUserProfile: Guard<UserProfile> = shape<UserProfile>(
    {id: isNumber, username: isString, bullet_rating: isNumber, blitz_rating: isNumber, rapid_rating: isNumber,
        classical_rating: isNumber},
    {avatar: nullable(isString), sponsor: isBoolean, podium: nullable(isNumber), kid_mode: isBoolean, created_at: isString,
        provisional: arrayOf(isString),
        ladder: shape({rating: isNumber, games: isNumber, step: isNumber, total: isNumber}),
        arena_trophies: shape({gold: isNumber, silver: isNumber, bronze: isNumber})},
);

/**
 * A page of a player's games (GET /profile/{username}/games): each row's id, status and result are drawn. The total may be
 * missing: the pages then count the rows they got (Profile.tsx, ChampionGames.tsx).
 */
export const isProfileGamesPage: Guard<ProfileGamesPage> = shape<ProfileGamesPage>({
    items: arrayOf(shape<ProfileGame>(
        {game_id: isNumber, status: isString, result: isString},
        {white_username: nullable(isString), black_username: nullable(isString), white_rating: nullable(isNumber),
            black_rating: nullable(isNumber), is_rated: isBoolean, pgn_date: nullable(isString), eco: nullable(isString),
            finished_at: nullable(isString)},
    )),
}, {total: isNumber});

/** The rating chart's points (GET /profile/{username}/rating-history). */
export const isRatingHistory: Guard<{ points: RatingPoint[] }> = shape<{ points: RatingPoint[] }>({
    points: arrayOf(shape<RatingPoint>({game_id: nullable(isNumber), rating: isNumber, delta: isNumber},
        {finished_at: isString, tournament_id: isNumber})),
});

/** The leaderboard (GET /profile/leaderboard): rank, name and rating of each row. */
export const isLeaderboard: Guard<LeaderboardEntry[]> = arrayOf(shape<LeaderboardEntry>(
    {rank: isNumber, username: isString, rating: isNumber},
    {avatar: nullable(isString), sponsor: isBoolean, podium: nullable(isNumber), provisional: isBoolean},
));

/** Player profile path: the name is encoded (master names may contain spaces and commas). */
const playerPath = (username: string) => `/profile/${encodeURIComponent(username)}`;

/**
 * The activity calendar (GET /profile/{username}/activity, src/services/activity.py): only active days are sent, plus
 * today's games and the runs of consecutive game days (computed by the server; absent from an older server).
 */
export interface ActivityCalendarData {
    from: string;
    to: string;
    days: { day: string; games: number; visited: boolean }[];
    today_games?: number;
    streak?: number;
    best_streak?: number;
}

export const profileApi = {
    /** A game link's id, numeric or random public (task 35.14b) -> both; unknown - game_not_found. */
    gameRef: (ref: string) => apiRequest<{ id: number; public_id: string | null }>(`/profile/games/ref/${encodeURIComponent(ref)}`),
    /** Profile; no player — UiError with text user_not_found, any other refusal — profile.loadFailed. */
    get: (username: string) => apiChecked(playerPath(username), isUserProfile, {}, 'profile.loadFailed'),
    stats: (username: string) => apiRequest<PlayerStats>(`${playerPath(username)}/stats`),
    /** Games by day over the last year; the player themselves also gets the days they were on the site. */
    activity: (username: string) => apiRequest<ActivityCalendarData>(`${playerPath(username)}/activity`),
    /** Games by page; sort='asc' — from first to last (champion archive). */
    games: (username: string, limit: number, offset: number, sort?: 'asc') => {
        const params = new URLSearchParams({limit: String(limit), offset: String(offset)});
        if (sort) params.set('sort', sort);
        return apiChecked(`${playerPath(username)}/games?${params}`, isProfileGamesPage, {}, 'championGames.loadFailed');
    },
    /** The rating after each rated game of the category, oldest first; limit - only the latest games (server: 200). */
    ratingHistory: (username: string, category: RatingCategory, limit?: number) =>
        apiChecked(`${playerPath(username)}/rating-history?category=${category}${limit ? `&limit=${limit}` : ''}`,
            isRatingHistory),
    /**
     * Mark blindfold play (task 19.5) in a finished unrated game: level and number of peeks. The server accepts
     * the mark only from a participant of such a game; a failure does not matter to the player — the caller swallows it.
     */
    markBlindfold: (gameId: number | string, level: number, peeks: number) =>
        apiRequest<unknown>(`/profile/games/${gameId}/blindfold`, {method: 'POST', body: JSON.stringify({level, peeks})}),
    /** Leaderboard of a category: the first `limit` players. */
    leaderboard: (category: RatingCategory, limit: number) =>
        apiChecked(`/profile/leaderboard?limit=${limit}&category=${category}`, isLeaderboard, {}, 'leaderboard.loadFailed'),
};
