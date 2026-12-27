// --- FILE: frontend/src/services/social.ts ---
// Players and notifications (task 17.1): search, follows and "friends", who is online, direct challenge, notification center.
// All requests go to /api/v1/social and require sign-in (routes in src/api/social.py; notifications —
// src/services/notifications.py). Besides writing a new notification to the database, the server delivers it to open tabs over
// WebSocket — the list here is needed for the first load and in case an event did not arrive. The inbox (polled on every
// page by the bell) is checked on arrival against the shape notifications.view builds (task 48.16): a broken answer
// leaves the bell as it was.

import {PUSH_TEXTS, fillLink} from './pushTexts';
import {apiChecked, apiRequest} from './http';
import {arrayOf, isBoolean, isNumber, isRecord, isString, nullable, shape} from './responseShape';
import type {Guard} from './responseShape';
import {quietFailure} from './failures';

/** A player in search results and in the follow list. */
export interface PlayerCard {
    username: string;
    online: boolean;
    blitz_rating: number;
    rapid_rating: number;
    avatar?: string | null;
    /** The sponsor badge (task 25.4, components/SponsorBadge.tsx). */
    sponsor?: boolean;
    /** Today's best tournament place, 1-3 (components/PodiumCup.tsx, src/services/player_marks.py). */
    podium?: number | null;
    /** Mutual follow; the field is present only in the follow list (GET /social/following). */
    friend?: boolean;
    /**
     * The viewer's results against this player over the games played between them (task 44.13, src/services/head_to_head.py);
     * present only in the follow list.
     */
    score?: {wins: number; draws: number; losses: number};
}

/** The viewer's relation to a player: whether they follow, whether the player follows them; together — "friends". */
export interface Relation {
    username: string;
    /** This is the viewer themselves. */
    self: boolean;
    following: boolean;
    followed_by: boolean;
    friends: boolean;
    online: boolean;
    /** The viewer has blocked this player (task 46.8); whether they blocked the viewer is never told. */
    blocked: boolean;
}

/** Notification kinds; the text is assembled on the client from the catalog by kind and payload fields. */
export type NotificationKind = 'challenge' | 'rematch' | 'tournament_round' | 'report_answer' | 'workout_reminder' | 'post_comment'
    | 'arena_reminder' | 'arena_podium' | 'legends_week' | 'correspondence_challenge' | 'correspondence_accepted'
    | 'correspondence_move' | 'correspondence_draw' | 'correspondence_over' | 'correspondence_reminder' | 'simul_started'
    | 'club_joined'
    | 'club_assignment' | 'moderation_action' | 'fair_play_flag' | 'event_invite' | 'event_cancelled'
    | 'event_removed' | 'rating_returned';

/** A notification-center notification (notifications table). The payload fields depend on the kind — see notificationLink. */
export interface AppNotification {
    id: number;
    kind: NotificationKind;
    payload: Record<string, string | number | boolean | null>;
    created_at: string | null;
    read: boolean;
}

/** The notification list and the unread count. */
export interface Inbox {
    unread: number;
    items: AppNotification[];
}

/** Request to /api/v1/social through the shared http.ts wrapper (token, JSON, errors). */
const call = <T>(path: string, init: RequestInit = {}) => apiRequest<T>(`/social${path}`, init);

/**
 * The notification list and the unread count (notifications.view per item). The kind is any word - an unknown one leads
 * home (notificationLink) - and the payload any object: each kind's text reads its own fields.
 */
export const isInbox: Guard<Inbox> = shape<Inbox>({
    unread: isNumber,
    items: arrayOf(shape<AppNotification>({
        id: isNumber, kind: isString, payload: isRecord, created_at: nullable(isString), read: isBoolean,
    })),
});

const user = (name: string) => encodeURIComponent(name);

/** Achievement in the server response: code (catalog key), goal and progress, date earned (null — not unlocked), "new" flag. */
export interface AchievementItem {
    code: string;
    target: number;
    progress: number;
    earned_at: string | null;
    new: boolean;
}

/** Response of GET /profile/{name}/achievements: club title (catalog key achievements.titles.*) and achievements. */
export interface AchievementsData {
    title: string;
    achievements: AchievementItem[];
}

/**
 * Player achievements (GET /api/v1/profile/{name}/achievements, src/api/profile.py; open without sign-in).
 * Any failure (server, network, wrong response shape) — null: the profile block is simply not rendered.
 */
export async function fetchAchievements(username: string): Promise<AchievementsData | null> {
    const data = await apiRequest<AchievementsData>(`/profile/${encodeURIComponent(username)}/achievements`).catch(quietFailure('achievements'));
    return data && Array.isArray(data.achievements) ? data : null;
}

export const socialApi = {
    /** Players whose name starts with q (case-insensitive); an exact match first. */
    search: (q: string) => call<{ players: PlayerCard[] }>(`/search?q=${encodeURIComponent(q)}`),
    relation: (name: string) => call<Relation>(`/relation/${user(name)}`),
    follow: (name: string) => call<Relation>(`/follow/${user(name)}`, {method: 'POST'}),
    unfollow: (name: string) => call<Relation>(`/follow/${user(name)}`, {method: 'DELETE'}),
    /** Whom the player follows; those who are online first. */
    following: () => call<{ players: PlayerCard[] }>('/following'),
    /**
     * Direct challenge: code — the code of a private invite the player has already created on the main board (WebSocket
     * action create_invite); the server turns it into a notification to the opponent with a link /challenge/<code>.
     */
    challenge: (name: string, code: string) => call<{ sent: boolean; online: boolean }>(`/challenge/${user(name)}`, {
        method: 'POST', body: JSON.stringify({code}),
    }),
    notifications: () => apiChecked('/social/notifications', isInbox),
    /** Mark the given notifications as read; without ids — all. */
    markRead: (ids?: number[]) => apiChecked('/social/notifications/read', isInbox,
        {method: 'POST', body: JSON.stringify({ids: ids ?? null})}),
};

/**
 * The page of a private game invitation (/challenge/<code>, task 48.13, step 60: the board's copied link, the invite
 * panel's field and a challenge notification each wrote it by hand). With an origin - the full link a friend opens.
 */
export function challengeLink(code: string, origin = ''): string {
    return `${origin}/challenge/${code}`;
}

/** Where a notification leads; kinds without a page of their own (rematch, complaint reply, warm-up) lead to the home page. */
export function notificationLink(n: AppNotification): string {
    const registered = PUSH_TEXTS[n.kind];
    if (registered) return fillLink(registered.link, n.payload);
    if (n.kind === 'challenge') return challengeLink(String(n.payload.code));
    if (n.kind === 'moderation_action') return `/moderation?appeal=${n.payload.report_id}`;
    // The fair-play flag (task 36.5): the moderation page shows a flagged player the appeal form.
    if (n.kind === 'fair_play_flag') return '/moderation';
    // Rating given back after an opponent was found cheating (task 46.6): the player's own chart shows the point.
    if (n.kind === 'rating_returned') return `/profile/${encodeURIComponent(String(n.payload.username))}`;
    if (n.kind === 'tournament_round') return `/tournaments/${n.payload.tournament_id}`;
    if (n.kind === 'arena_reminder' || n.kind === 'arena_podium') return `/arenas/${n.payload.arena_id}`;
    if (n.kind === 'legends_week') return '/time-machine';
    if (n.kind.startsWith('correspondence_')) return `/correspondence/${n.payload.game_id}`;
    return '/';
}
