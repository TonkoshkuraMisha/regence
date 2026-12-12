// Notification texts and links that need nothing but the payload (task 24.2): one registry for the bell
// (social/SocialHeader notificationText, services/social notificationLink) and for system notifications. The service
// worker cannot read the catalogs, so when push is turned on the client stores the templates of the player's language
// (pushTemplates) and public/sw.js fills them with the payload fields. The kinds here are exactly the server's
// web_push.PUSH_KINDS (checked by tests/test_web_push.py).

import type {MessageKey} from '../i18n';

/** A text template: the catalog key, its parameters by payload field, and the link with {field} placeholders. */
export interface PushText {
    key: MessageKey;
    params: Record<string, string>;
    link: string;
}

export const PUSH_TEXTS: Record<string, PushText> = {
    correspondence_challenge: {key: 'social.notify.correspondenceChallenge', params: {from: 'from', days: 'days'}, link: '/correspondence'},
    correspondence_accepted: {key: 'social.notify.correspondenceAccepted', params: {opponent: 'opponent'}, link: '/correspondence/{game_id}'},
    correspondence_move: {key: 'social.notify.correspondenceMove', params: {opponent: 'opponent'}, link: '/correspondence/{game_id}'},
    correspondence_draw: {key: 'social.notify.correspondenceDraw', params: {opponent: 'opponent'}, link: '/correspondence/{game_id}'},
    correspondence_over: {key: 'social.notify.correspondenceOver', params: {result: 'result'}, link: '/correspondence/{game_id}'},
    correspondence_reminder: {key: 'social.notify.correspondenceReminder', params: {opponent: 'opponent', hours: 'hours'}, link: '/correspondence/{game_id}'},
    simul_started: {key: 'social.notify.simulStarted', params: {host: 'host'}, link: '/simuls/{simul_id}'},
    club_assignment: {key: 'social.notify.clubAssignment', params: {club: 'club', title: 'title'}, link: '/clubs/{club_id}'},
    club_joined: {key: 'social.notify.clubJoined', params: {username: 'username', club: 'club'}, link: '/clubs/{club_id}'},
    post_comment: {key: 'social.notify.postComment', params: {from: 'from'}, link: '/feed/post/{post_id}'},
    // Custom tournaments (sprint 47): the title only - an organiser's name could be a hidden child's.
    event_invite: {key: 'social.notify.eventInvite', params: {title: 'title'}, link: '/events/{event_id}'},
    event_cancelled: {key: 'social.notify.eventCancelled', params: {title: 'title'}, link: '/events/{event_id}'},
    // The reason is on the tournament's page (the organiser's log): a push template fills fields, it cannot translate codes.
    event_removed: {key: 'social.notify.eventRemoved', params: {title: 'title'}, link: '/events/{event_id}'},
};

const FIELD = /\{(\w+)\}/g;

/** A link template with the payload filled in (the same rule as the service worker's). */
export function fillLink(link: string, payload: Record<string, unknown>): string {
    return link.replace(FIELD, (whole, name: string) => (name in payload ? encodeURIComponent(String(payload[name])) : whole));
}

/** The catalog parameters of a registry text from the payload. */
export function textParams(entry: PushText, payload: Record<string, unknown>): Record<string, string | number> {
    return Object.fromEntries(Object.entries(entry.params).map(([param, field]) => {
        const value = payload[field];
        return [param, typeof value === 'number' ? value : String(value ?? '')];
    }));
}

/** What the service worker stores: per kind the template of the current language, its parameters and the link. */
export interface PushTemplates {
    texts: Record<string, { template: string; params: Record<string, string>; link: string }>;
}

/** The templates of the current language: t(key) without parameters returns the template with its {placeholders}. */
export function pushTemplates(t: (key: MessageKey) => string): PushTemplates {
    return {
        texts: Object.fromEntries(Object.entries(PUSH_TEXTS).map(([kind, entry]) => [kind, {
            template: t(entry.key), params: entry.params, link: entry.link,
        }])),
    };
}
