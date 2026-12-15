// --- FILE: frontend/src/services/events.ts ---
// Custom tournaments any player organises (sprint 47; concept - docs/owner-decisions/README.md, section 15): the card,
// the lists, announcing, entering, check-in, a requested bye, leaving and cancelling; the organiser's list of players,
// removing one with a reason and the organiser's log (task 47.5). All requests go to /api/v1/events
// (routes in src/api/events.py); who may enter, the limits and the rounds are the server's (src/services/events.py,
// event_rules.py) - the client only shows. The games and the table are the tournament's arena page (/arenas/:id). The
// lists and the card are checked on arrival against the shape events._view builds (task 48.16).

import {isArenaInfo} from './arenas';
import type {ArenaInfo} from './arenas';
import {apiChecked, apiRequest} from './http';
import {arrayOf, isBoolean, isNumber, isString, nullable, shape} from './responseShape';
import type {Guard} from './responseShape';

/** Who may enter: anyone, a club, a league team, the invited players, whoever has the code (never by strength). */
export type EventAudience = 'open' | 'club' | 'team' | 'invited' | 'code';
export type EventFormat = 'arena' | 'swiss';
export type EventScope = 'open' | 'for_me' | 'mine';

/** The viewer's own state on a card (signed in only). */
export interface EventMe {
    joined: boolean;
    organizer: boolean;
    /** Entering would work now (audience, cap, not cancelled or closed); a player who left may come back. */
    may_enter: boolean;
    /** The audience is a code the viewer has not given yet - the page asks for it. */
    needs_code: boolean;
    checked_in: boolean;
    withdrawn: boolean;
    checkin_open: boolean;
    /** The round the viewer asked to sit out; null - none pending. */
    skip_round: number | null;
    requested_byes: number;
    /** The organiser removed the viewer (task 47.5): they cannot enter again. */
    removed: boolean;
}

/** A Swiss's tie-breaks - the server's codes (src/services/tiebreaks.py, TIEBREAKS) in its default order. */
export const TIEBREAKS = ['buchholz_cut1', 'buchholz', 'sonneborn_berger', 'wins', 'direct_encounter'] as const;
export type Tiebreak = typeof TIEBREAKS[number];

/** Why the organiser removes a player - the server's codes (src/models/event.py, REMOVE_REASONS). */
export const REMOVE_REASONS = ['no_show', 'conduct', 'request', 'other'] as const;
export type RemoveReason = typeof REMOVE_REASONS[number];

/** A player in the organiser's list: the entry is the handle of removing (never the account id). */
export interface EventPlayer {
    entry: number;
    /** null - a hidden child (shown as "Hidden player"). */
    username: string | null;
    hidden?: boolean;
    withdrawn: boolean;
    checked_in: boolean;
}

/**
 * The organiser's list (events.roster): the entered players, a Swiss's forbidden pairs as pairs of their entries
 * (task 47.3c, smaller entry first) and how many pairs may be kept apart.
 */
export interface EventRoster {
    players: EventPlayer[];
    forbidden_pairs: [number, number][];
    forbidden_max: number;
}

/**
 * One entry of the organiser's log (events.log): the action, when, the player it was about and why. A forbidden or
 * allowed pair (task 47.3c) names nobody: the players learn that the pairing changed, not whom it concerns.
 */
export interface EventLogEntry {
    kind: 'created' | 'cancelled' | 'removed' | 'pair_forbidden' | 'pair_allowed' | 'withdrawn';
    at: string;
    username: string | null;
    /** The name is a hidden child's (kid_mode masks it). */
    hidden?: boolean;
    reason: RemoveReason | null;
}

/** A tournament card as the server builds it (events._view). */
export interface EventCard {
    id: number;
    title: string;
    description: string;
    audience: EventAudience;
    /** The club or team of the audience - only for those it lets in. */
    audience_ref?: number | null;
    max_players: number;
    players: number;
    /** null - the organiser is a child this viewer may not see (or an erased account). */
    organizer_id: number | null;
    organizer: string | null;
    organizer_hidden?: boolean;
    checkin_minutes: number;
    late_rounds: number;
    round_gap_s: number;
    /** A Swiss's tie-breaks in the organiser's order (task 47.3); an arena has none. */
    tiebreaks?: Tiebreak[];
    next_round_at: string | null;
    cancelled: boolean;
    arena: ArenaInfo;
    me?: EventMe;
    /** The organiser only: the code to share. */
    entry_code?: string | null;
}

/** A new tournament, as POST /events takes it (src/api/events.py, EventIn). */
export interface EventBody {
    format: EventFormat;
    title: string;
    description: string;
    base_time_ms: number;
    increment_ms: number;
    starts_at: string;
    max_players: number;
    minutes: number;
    rounds: number;
    audience: EventAudience;
    audience_ref: number | null;
    invites: string[];
    checkin_minutes: number;
    late_rounds: number | null;
    round_gap_s: number;
    tiebreaks: Tiebreak[];
}

const call = <T>(path: string, init: RequestInit = {}) => apiRequest<T>(`/events${path}`, init);

/** The viewer's own state on a card (events._view, "me"): every flag is sent to a signed-in viewer. */
const isEventMe: Guard<EventMe> = shape<EventMe>({
    joined: isBoolean, organizer: isBoolean, may_enter: isBoolean, needs_code: isBoolean, checked_in: isBoolean,
    withdrawn: isBoolean, checkin_open: isBoolean, skip_round: nullable(isNumber), requested_byes: isNumber,
    removed: isBoolean,
});

/**
 * A tournament card (events._view): its own fields and its arena's. The organiser is null for a hidden child or a
 * deleted account; "me" only for a signed-in viewer, the club or team id only for those let in, the code only for the
 * organiser.
 */
export const isEventCard: Guard<EventCard> = shape<EventCard>({
    id: isNumber, title: isString, description: isString, audience: isString, max_players: isNumber, players: isNumber,
    organizer_id: nullable(isNumber), organizer: nullable(isString), checkin_minutes: isNumber, late_rounds: isNumber,
    round_gap_s: isNumber, next_round_at: nullable(isString), cancelled: isBoolean, arena: isArenaInfo,
}, {
    me: isEventMe, organizer_hidden: isBoolean, audience_ref: nullable(isNumber), entry_code: nullable(isString),
});

/** A list of tournament cards. */
export const isEventList: Guard<{ events: EventCard[] }> = shape<{ events: EventCard[] }>({events: arrayOf(isEventCard)});
const post = <T>(path: string, body?: unknown) =>
    call<T>(path, {method: 'POST', ...(body === undefined ? {} : {body: JSON.stringify(body)})});

/** Event endpoints; list and get are open without sign-in, the rest need it. */
export const eventsApi = {
    list: (scope: EventScope) => apiChecked(`/events?scope=${scope}`, isEventList),
    get: (id: number) => apiChecked(`/events/${id}`, isEventCard),
    create: (body: EventBody) => post<EventCard>('', body),
    join: (id: number, code?: string) => post<EventCard>(`/${id}/join`, code ? {code} : undefined),
    checkIn: (id: number) => post<EventCard>(`/${id}/check-in`),
    skip: (id: number) => post<EventCard>(`/${id}/skip`),
    unskip: (id: number) => call<EventCard>(`/${id}/skip`, {method: 'DELETE'}),
    leave: (id: number) => post<EventCard>(`/${id}/leave`),
    cancel: (id: number) => post<EventCard>(`/${id}/cancel`),
    /** The organiser's list; a server older than task 47.3c sends no pairs - none, and the page shows no pairs block. */
    players: (id: number) => call<Partial<EventRoster> & { players: EventPlayer[] }>(`/${id}/players`)
        .then((r): EventRoster => ({players: r.players, forbidden_pairs: r.forbidden_pairs ?? [],
            forbidden_max: r.forbidden_max ?? 0})),
    /** Keep two entered players of a Swiss apart, or let them meet again (task 47.3c); answers the organiser's list. */
    forbidPair: (id: number, first: number, second: number) => post<EventRoster>(`/${id}/forbidden-pairs`, {first, second}),
    allowPair: (id: number, first: number, second: number) =>
        post<EventRoster>(`/${id}/forbidden-pairs/remove`, {first, second}),
    remove: (id: number, entry: number, reason: RemoveReason) => post<EventCard>(`/${id}/remove`, {entry, reason}),
    log: (id: number) => call<{ entries: EventLogEntry[] }>(`/${id}/log`),
};
