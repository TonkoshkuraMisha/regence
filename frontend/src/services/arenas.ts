// --- FILE: frontend/src/services/arenas.ts ---
// Arenas — tournaments between humans (task 17.2): schedule, joining, «Play» (waiting for a pairing), standings, reminder.
// All requests go to /api/v1/arenas (routes in src/api/arenas.py); rules, points, statuses and standings are computed by the server
// (src/services/arena.py), the per-conference schedule — src/services/arena_schedule.py. The client only displays.

import {apiChecked, apiRequest} from './http';
import {arrayOf, isBoolean, isNumber, isString, nullable, recordOf, shape} from './responseShape';
import type {Guard} from './responseShape';

/** closing (33.1): no more pairings — the last games are finishing or time until the end is running; results — in finished. */
export type ArenaStatus = 'scheduled' | 'running' | 'closing' | 'finished';

/**
 * Arena card — as the server builds it (arena.view in src/services/arena.py). Comes in the list (GET /arenas),
 * in the lobby announcement (GET /arenas/current) and as the basis of the arena page (ArenaDetail).
 */
export interface ArenaInfo {
    id: number;
    /** Schedule slot key; null — the arena was not created by the schedule. */
    schedule_key: string | null;
    /** arena — by time, swiss — by rounds (17.2). */
    format?: 'arena' | 'swiss' | 'match';
    /** Swiss only: total rounds and the number of the current one. */
    rounds?: number;
    current_round?: number;
    base_time_ms: number;
    increment_ms: number;
    /** Start and end — ISO time with zone (UTC); the server derives the status from them and from the number of running games. */
    starts_at: string;
    ends_at: string;
    status: ArenaStatus;
    /** Number of participants: present in the list and the announcement; on the arena page the standings length replaces it. */
    players?: number;
    /** «Berserk» is available in arena games (33.3): half the time without increment for an extra point for a win. */
    berserk?: boolean;
    /** Last start: pairings are created until then (arena format only). */
    last_start_at?: string;
    /** Running arena games — the results wait for them. */
    open_games?: number;
    /** Division on overflow (33.2): 1 — the main one. */
    division?: number;
    /** The main arena this division was split from; null — this is the main one. */
    parent_id?: number | null;
    /** Conference whose schedule the arena follows (33.4): central | western | northern | southern | eastern. */
    conference?: string | null;
    /** Conference match: the guest conference (the host is conference). */
    opponent_conference?: string | null;
    /** Evening 5+3 arena — the main arena of the day for its conference (33.4). */
    evening?: boolean;
}

/** Keys of the five conferences — the same as on the server (src/services/conferences.py); names — the conferences catalog. */
export const CONFERENCES = ['central', 'western', 'northern', 'southern', 'eastern'] as const;
export type ConferenceKey = typeof CONFERENCES[number];

/** Server string → conference key; null — empty or a key the client does not know (the server is newer). */
export function conferenceKey(value: string | null | undefined): ConferenceKey | null {
    return (CONFERENCES as readonly string[]).includes(value ?? '') ? value as ConferenceKey : null;
}

/** Arena standings row (arena.standings on the server): places are already assigned by the server. */
export interface ArenaStanding {
    /** Counted among people only (task 39.48): null for a house bot, which keeps its row and order. */
    place: number | null;
    /** null - a child this viewer may not see (task 44.5); the row keeps its place. */
    username: string | null;
    hidden?: boolean;
    /** A house bot (task 41.36): marked in the table, never on the podium. */
    bot?: boolean;
    /** Arena points: win 2, draw 1; during a «fire» streak — doubled. */
    score: number;
    games: number;
    wins: number;
    /** «Fire»: the win streak at which the next game's points are doubled. */
    fire: boolean;
    /** The player's rating in the arena's time control at the moment of joining; null - a child the viewer may not see
     * (kid_mode.mask_hidden_players hides the rating with the name, task 39.191). */
    rating: number | null;
    /** The player's rating in this category is still provisional: "?" after it (task 46.6). */
    provisional?: boolean | null;
    /** Performance in the arena — the first tiebreak on equal points. */
    performance?: number | null;
    /** The player's conference at the moment of joining the arena (33.6); null — no country in the profile. */
    conference?: string | null;
    /** The points of each finished game in turn (33.7). */
    sheet?: number[];
    /** For each game of sheet: whether its points were doubled by «fire» (39.19; a doubled draw is 2, like a plain win). */
    fire_sheet?: boolean[];
    /** The points of each Swiss bye (39.19): a round without a game; games counts byes too. */
    bye_points?: number[];
    /** How many games the player started with berserk (33.7). */
    berserks?: number;
    /** A custom Swiss's tie-breaks (task 47.3), code -> value in the organiser's order; absent in any other arena. */
    tiebreaks?: Record<string, number>;
}

/** The tournament's numbers under the podium (33.7, src/services/arena_results.py); shares are whole percent, null - no games. */
export interface ArenaSummary {
    players: number;
    average_rating: number | null;
    games: number;
    /** Half-moves recorded since 33.7. */
    moves: number;
    white_wins: number | null;
    black_wins: number | null;
    draws: number | null;
    berserk_rate: number | null;
}

/** Conference standings row of an arena (33.6): the sum of points of the conference's best participants. */
export interface ArenaConferenceRow {
    conference: string;
    score: number;
    /** How many players count toward the standings and how many players of the conference are in the arena in total. */
    counted: number;
    players: number;
}

/** Player on a conference match board: points in match units (win 1, draw ½). */
export interface MatchSeat {
    /** null - a child this viewer may not see (task 44.5); the row keeps its place. */
    username: string | null;
    hidden?: boolean;
    rating: number;
    score: number;
}

/**
 * Conference match (arena.match_view on the server): host and guest, score, how many signed up on each side, whether
 * sign-up is open, and boards (before the start — a provisional lineup by rating).
 */
export interface MatchDetail {
    home: string;
    guest: string;
    home_score: number;
    guest_score: number;
    home_players: number;
    guest_players: number;
    entry_open: boolean;
    boards: { board: number; home: MatchSeat; guest: MatchSeat }[];
}

/** Arena page (GET /arenas/{id}): card, standings, conference standings and the joined player's state. */
export interface ArenaDetail extends ArenaInfo {
    standings: ArenaStanding[];
    /**
     * How equal points are decided, in order (src/services/arena.tiebreak_codes, task 46.6): a custom Swiss's own
     * tie-breaks, then performance, fewer games, the earlier entry.
     */
    tiebreaks?: string[];
    /** The tournament's numbers: only for a finished arena (null while it runs, task 39.13). */
    summary?: ArenaSummary | null;
    conferences?: ArenaConferenceRow[];
    /** Only for a conference match (format 'match'). */
    match?: MatchDetail | null;
    /**
     * Player state; null — request without login. waiting — waiting for a pairing, current_game_id — their running arena game.
     * division_arena_id: the player is in another division of this arena — the client navigates there (33.2).
     * reminder: the player asked to be reminded of this arena's start (33.4).
     * podium_place: prize place 1–3 after the final results (33.5); null — not a prizewinner or no results yet.
     * username: the player's name — the results screen uses it to highlight their row in the standings.
     */
    /** The custom tournament this arena runs (sprint 47): it is entered from /events/:id, not here. */
    event_id?: number | null;
    me: {
        username?: string;
        joined: boolean; waiting: boolean; current_game_id: number | null; division_arena_id?: number | null;
        /** Left a player tournament after its start: the entry stays for the results, the arena pairs them no more. */
        withdrawn?: boolean;
        reminder?: boolean; podium_place?: number | null;
        /**
         * The score against the opponent of the player's latest game here, in game points (a win 1, a draw ½; owner
         * request 19.12.2026, beside the board); null - no game yet. username null - a child this viewer may not see.
         */
        versus?: {username: string | null; mine: number; theirs: number} | null;
    } | null;
}

/** League time-control category (like the rating categories). */
export type LeagueCategory = 'bullet' | 'blitz' | 'rapid' | 'classical';

/** Row of the monthly arena league (src/services/arena_league.py): places are assigned by the server. */
export interface LeagueRow {
    place: number;
    /** null - a child this viewer may not see (task 44.5); the row keeps its place. */
    username: string | null;
    hidden?: boolean;
    /** Sum of the season's arena points in the category. */
    score: number;
    /** Points of the best arena — the first tiebreak on equal sums. */
    best: number;
    /** In how many arenas the player played at least one game. */
    arenas: number;
}

/** Response of GET /arenas/league: the season's league «YYYY-MM» in a category; me — the joined player's row or null. */
export interface ArenaLeague {
    season: string;
    category: LeagueCategory;
    /** Categories in which the schedule sets up arenas — the league tabs. */
    categories: LeagueCategory[];
    /** How many players are in the league in total (table has only the first rows). */
    players: number;
    table: LeagueRow[];
    me: LeagueRow | null;
}

/** Request to /api/v1/arenas through the shared http.ts wrapper (token, JSON, errors). */
/** A line of the tournament chat (src/services/arena_chat.py): id is the server's stream id, used as the poll cursor. */
export interface ArenaChatLine {
    id: string;
    from: string | null;          // null - a hidden child's name (kid_mode.mask_hidden_players)
    text: string;
    at: number;                   // seconds since the epoch
    mine: boolean;
}

/** The tournament chat as this player may see it: kid_mode - a child gets no chat at all. */
export interface ArenaChat {
    lines: ArenaChatLine[];
    can_write: boolean;
    kid_mode: boolean;
}

const call = <T>(path: string, init: RequestInit = {}) => apiRequest<T>(`/arenas${path}`, init);

// Shape checks of the arena answers the pages poll (task 48.16): the card fields every arena view draws, and for the
// arena page its standings and the player's state. Other fields are checked when present; status and format words are
// strings, so a word a newer server adds does not refuse the answer.
const ARENA_CARD = {id: isNumber, status: isString, starts_at: isString, ends_at: isString, base_time_ms: isNumber,
    increment_ms: isNumber};
const ARENA_CARD_OPTIONAL = {schedule_key: nullable(isString), format: isString, rounds: isNumber, current_round: isNumber,
    players: isNumber, berserk: isBoolean, open_games: isNumber, division: isNumber, parent_id: nullable(isNumber),
    conference: nullable(isString), opponent_conference: nullable(isString), evening: isBoolean};
export const isArenaInfo: Guard<ArenaInfo> = shape<ArenaInfo>(ARENA_CARD, ARENA_CARD_OPTIONAL);
const isArenaStanding: Guard<ArenaStanding> = shape<ArenaStanding>(
    {place: nullable(isNumber), score: isNumber},
    {username: nullable(isString), bot: isBoolean, games: isNumber, wins: isNumber, fire: isBoolean, rating: nullable(isNumber),
        provisional: nullable(isBoolean), performance: nullable(isNumber), sheet: arrayOf(isNumber),
        fire_sheet: arrayOf(isBoolean), bye_points: arrayOf(isNumber),
        // A custom Swiss's tie-breaks by code: the page renders the values as they come (cold audit 16.12).
        tiebreaks: recordOf(isNumber)},
);
/** The arena page (GET /arenas/{id}): the card, the standings and the player's state. */
export const isArenaDetail: Guard<ArenaDetail> = shape<ArenaDetail>(
    {...ARENA_CARD, standings: arrayOf(isArenaStanding)},
    {...ARENA_CARD_OPTIONAL, event_id: nullable(isNumber), tiebreaks: arrayOf(isString),
        me: nullable(shape<NonNullable<ArenaDetail['me']>>({joined: isBoolean, waiting: isBoolean},
            {current_game_id: nullable(isNumber)}))},
);
/** The arena list (GET /arenas). */
export const isArenaList: Guard<{ arenas: ArenaInfo[] }> = shape<{ arenas: ArenaInfo[] }>({arenas: arrayOf(isArenaInfo)});

/** A side of a top board (task 48.34): the player, their arena rating and score, and their clock when the board was read. */
export interface ArenaBoardSide {
    username: string;
    bot: boolean;
    rating: number;
    score: number;
    time_ms: number;
}

/** One of the arena's top boards: a leader's game in progress (src/services/arena_live.py). */
export interface ArenaBoard {
    game_id: number;
    fen: string;
    /** The last move in UCI (e2e4), null - no move yet. */
    last_move: string | null;
    turn: 'white' | 'black';
    state_version: number;
    white: ArenaBoardSide;
    black: ArenaBoardSide;
}

/** A game of one player in an arena, seen by that player (the card of a name in the table, task 48.34). */
export interface ArenaPlayerGame {
    game_id: number;
    color: 'white' | 'black';
    /** null - the game is in progress. */
    outcome: 'win' | 'draw' | 'loss' | null;
    points: number | null;
    berserk: boolean;
    /** username null - a child the viewer may not see (hidden). */
    opponent: { username: string | null; rating: number | null; bot: boolean; hidden?: boolean };
}

const isBoardSide: Guard<ArenaBoardSide> = shape<ArenaBoardSide>(
    {username: isString, bot: isBoolean, rating: isNumber, score: isNumber, time_ms: isNumber});
/** GET /arenas/{id}/boards. */
export const isArenaBoards: Guard<{ boards: ArenaBoard[] }> = shape<{ boards: ArenaBoard[] }>({boards: arrayOf(
    shape<ArenaBoard>({game_id: isNumber, fen: isString, last_move: nullable(isString), turn: isString,
        state_version: isNumber, white: isBoardSide, black: isBoardSide}))});
/** GET /arenas/{id}/players/{name}. */
export const isArenaPlayerGames: Guard<{ username: string; games: ArenaPlayerGame[] }> =
    shape<{ username: string; games: ArenaPlayerGame[] }>({username: isString, games: arrayOf(shape<ArenaPlayerGame>(
        {game_id: isNumber, color: isString, outcome: nullable(isString), points: nullable(isNumber), berserk: isBoolean,
            opponent: shape<ArenaPlayerGame['opponent']>({username: nullable(isString), rating: nullable(isNumber),
                bot: isBoolean})}))});

/** Arena endpoints. list, current, get and league are open without login; the rest require a token. */
export const arenasApi = {
    /** Running, upcoming (6 hours ahead) and recently finished arenas. */
    list: () => apiChecked('/arenas', isArenaList),
    /** Lobby announcement: the running arena with the most players, otherwise the nearest by start; null — no arenas. */
    current: () => call<{ arena: ArenaInfo | null }>('/current'),
    /** The running arena the signed-in player is in, null - none (task 48.24: another game pauses it). */
    mine: () => call<{ arena: ArenaInfo | null }>('/mine'),
    get: (id: number) => apiChecked(`/arenas/${id}`, isArenaDetail),
    /** The leaders' games in progress, best first (task 48.34); open without login. */
    boards: (id: number) => apiChecked(`/arenas/${id}/boards`, isArenaBoards),
    /** One player's games in this arena with their opponents (task 48.34); open without login. */
    playerGames: (id: number, username: string) =>
        apiChecked(`/arenas/${id}/players/${encodeURIComponent(username)}`, isArenaPlayerGames),
    /** Monthly arena league of the current season in a time-control category. */
    league: (category: LeagueCategory) => call<ArenaLeague>(`/league?category=${category}`),
    /** arena_id — the division the player landed in (on overflow — not the arena that was requested). */
    join: (id: number) => call<{ joined: boolean; arena_id?: number }>(`/${id}/join`, {method: 'POST'}),
    /** «Play»: either an immediate pairing (game_id) or waiting (waiting) — then the client repeats the request. */
    ready: (id: number) => call<{ waiting?: boolean; game_id?: number }>(`/${id}/ready`, {method: 'POST'}),
    /** Leave the pairing queue while remaining an arena participant. */
    leaveWaiting: (id: number, keepalive = false) =>
        call<{ waiting: boolean }>(`/${id}/leave-waiting`, {method: 'POST', ...(keepalive ? {keepalive: true} : {})}),
    /** «Remind»: a notification arrives shortly before the arena starts; forgetReminder — cancel. */
    /** The tournament chat: lines newer than `since` (a line id), or all kept ones. */
    chat: (id: number, since?: string) =>
        call<ArenaChat>(`/${id}/chat${since ? `?since=${encodeURIComponent(since)}` : ''}`),
    /** Write a line in the tournament chat (participants only); the answer is the line as stored. */
    say: (id: number, text: string) =>
        call<ArenaChatLine>(`/${id}/chat`, {method: 'POST', body: JSON.stringify({text})}),
    /** Leave the arena (owner report 13.12.2026): before the start the entry is gone, after it the results stay. */
    leave: (id: number) => call<{ left: boolean }>(`/${id}/leave`, {method: 'POST'}),
    remind: (id: number) => call<{ reminder: boolean }>(`/${id}/remind`, {method: 'POST'}),
    forgetReminder: (id: number) => call<{ reminder: boolean }>(`/${id}/remind`, {method: 'DELETE'}),
};

/** Time control as a label «minutes+increment seconds», for example «3+2». */
export function controlLabel(a: Pick<ArenaInfo, 'base_time_ms' | 'increment_ms'>): string {
    return `${Math.round(a.base_time_ms / 60000)}+${Math.round(a.increment_ms / 1000)}`;
}

/** Seconds until a moment (not less than zero). */
export function secondsUntil(iso: string, now = Date.now()): number {
    return Math.max(0, Math.round((new Date(iso).getTime() - now) / 1000));
}

/** Seconds → «m:ss», and from one hour — «h:mm:ss» (countdown to the start and end of an arena). */
export function clock(seconds: number): string {
    const h = Math.floor(seconds / 3600);
    const m = Math.floor((seconds % 3600) / 60);
    const s = seconds % 60;
    return h ? `${h}:${String(m).padStart(2, '0')}:${String(s).padStart(2, '0')}` : `${m}:${String(s).padStart(2, '0')}`;
}
