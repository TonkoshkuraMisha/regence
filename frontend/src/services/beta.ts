// --- FILE: frontend/src/services/beta.ts ---
// Beta program (task 24.4): site settings (whether registration is closed, community link, version), invite
// code checking, «Report a problem» and the moderator's work with invites and reports.
// All requests go to /api/v1/beta (routes in src/api/beta.py, rules — src/services/beta.py). Without login the following are available:
// /config, /invites/check and sending a report (POST /feedback); the rest the server gives only to a moderator.

import {useEffect, useSyncExternalStore} from 'react';
import {apiChecked, apiRequest} from './http';
import {arrayOf, isBoolean, isNumber, isString, nullable, recordOf, shape} from './responseShape';
import type {Guard} from './responseShape';

/** Site settings (GET /beta/config), parsed by parseConfig: values come from the server settings. */
export interface SiteConfig {
    /** Registration only with an invite code. */
    inviteOnly: boolean;
    /** Link to the community channel; null — not set, and the site has none. */
    communityUrl: string | null;
    /** Application version on the server (settings.VERSION). */
    version: string | null;
    /** The Google sign-in is set up (task 23.4): the sign-in window shows its button. */
    googleSignIn: boolean;
    /** The Lichess sign-in is switched on (task 55.2): the sign-in window and the settings show it. */
    lichessSignIn: boolean;
    /** The Turnstile site key of the sign-up's bot check (task 41.2); null - the check is off. */
    turnstileSiteKey: string | null;
    /** Custom tournaments are switched on (CUSTOM_EVENTS_ENABLED, sprint 47): the menu shows /events. */
    customEvents: boolean;
}

/** Invite state computed by the server: active, revoked, expired, usage count exhausted. */
export type InviteState = 'active' | 'revoked' | 'expired' | 'used_up';

/** Invite code in the moderator's list (GET /beta/invites). */
export interface Invite {
    id: number;
    code: string;
    /** Moderator's note «for whom» — not shown to players. */
    note: string | null;
    /** How many times the code can be used; null — unlimited. */
    max_uses: number | null;
    uses: number;
    /** How many of those who registered with the code have finished a game (task 26.2: what a partner link brought). */
    active: number;
    expires_at: string | null;
    revoked_at: string | null;
    created_at: string | null;
    state: InviteState;
}

/** Problem report statuses — the same ones the server checks (FeedbackStatusIn in src/api/beta.py). */
export const FEEDBACK_STATUSES = ['new', 'in_progress', 'done', 'rejected'] as const;
export type FeedbackStatus = typeof FEEDBACK_STATUSES[number];

/** Problem report in the moderator's queue: the text and what the client attached on sending (sendFeedback). */
export interface FeedbackItem {
    id: number;
    message: string;
    /** Path of the page the report was sent from. */
    page: string | null;
    app_version: string | null;
    language: string | null;
    /** Browser window size «width x height» (screenSize). */
    screen: string | null;
    status: FeedbackStatus;
    /** Player name; null — the report is from a guest. */
    author: string | null;
    created_at: string | null;
    updated_at: string | null;
}

/** Report queue (GET /beta/feedback): the reports and the number of reports in each status. */
export interface FeedbackQueue {
    items: FeedbackItem[];
    counts: Partial<Record<FeedbackStatus, number>>;
}

/** The personal invite card (GET /beta/my-invite). */
export interface MyInvite {
    code: string;
    uses: number;
    max_uses: number | null;
    state: InviteState;
}

/**
 * The answers the client reads, checked on arrival (task 48.16): a broken list is the page's error line instead of a
 * table of «undefined». States and statuses are words checked as strings (a new one from the server still shows).
 * Answers the client does not read (a sent report, a created or revoked invite, a new status) are not checked.
 */
const isInvite: Guard<Invite> = shape<Invite>({
    id: isNumber, code: isString, note: nullable(isString), max_uses: nullable(isNumber), uses: isNumber, active: isNumber,
    expires_at: nullable(isString), revoked_at: nullable(isString), created_at: nullable(isString), state: isString,
});
const isInviteList = shape<{ invite_only: boolean; invites: Invite[] }>({invite_only: isBoolean, invites: arrayOf(isInvite)});
const isMyInvite: Guard<MyInvite> = shape<MyInvite>({code: isString, uses: isNumber, max_uses: nullable(isNumber), state: isString});
const isFeedbackItem: Guard<FeedbackItem> = shape<FeedbackItem>({
    id: isNumber, message: isString, page: nullable(isString), app_version: nullable(isString), language: nullable(isString),
    screen: nullable(isString), status: isString, author: nullable(isString), created_at: nullable(isString),
    updated_at: nullable(isString),
});
const isFeedbackQueue: Guard<FeedbackQueue> = shape<FeedbackQueue>({items: arrayOf(isFeedbackItem), counts: recordOf(isNumber)});
const isInviteCheck = shape<{ valid: boolean }>({valid: isBoolean});

/** Request to /api/v1/beta through the shared http.ts wrapper (token, JSON, errors). */
const call = <T>(path: string, init: RequestInit = {}) => apiRequest<T>(`/beta${path}`, init);

/** Browser window size («390x844»): shows on which screen the layout broke. */
export function screenSize(): string {
    return `${Math.round(window.innerWidth)}x${Math.round(window.innerHeight)}`;
}

/** Invite link: opens the site straight on the registration form with the code filled in. */
export function inviteLink(code: string): string {
    return `${window.location.origin}/?invite=${encodeURIComponent(code)}`;
}

/** Beta endpoints. checkInvite and sendFeedback work without login; the rest — moderator only. */
export const betaApi = {
    /** Whether the code is valid (a hint in the registration form); the code itself is not consumed by the check. */
    checkInvite: (code: string) =>
        apiChecked(`/beta/invites/check?code=${encodeURIComponent(code)}`, isInviteCheck).then((r) => r.valid),
    /** page — only the page path: URL parameters may hold one-time links (password reset, invite). */
    sendFeedback: (body: { message: string; page: string; language: string; screen: string }) =>
        call<unknown>('/feedback', {method: 'POST', body: JSON.stringify(body)}),
    /** Personal code for inviting friends and how many people came through it (GET /beta/my-invite). */
    myInvite: () => apiChecked('/beta/my-invite', isMyInvite),
    invites: () => apiChecked('/beta/invites', isInviteList),
    createInvite: (body: { note?: string; max_uses?: number; expires_in_days?: number }) =>
        call<unknown>('/invites', {method: 'POST', body: JSON.stringify(body)}),
    revokeInvite: (id: number) => call<unknown>(`/invites/${id}/revoke`, {method: 'POST'}),
    feedback: (status?: FeedbackStatus) =>
        apiChecked(`/beta/feedback${status ? `?status=${status}` : ''}`, isFeedbackQueue),
    setFeedbackStatus: (id: number, status: FeedbackStatus) =>
        call<unknown>(`/feedback/${id}/status`, {method: 'POST', body: JSON.stringify({status})}),
};

// --- site settings: one request per tab ---------------------------------------------------------------------

const DEFAULT_CONFIG: SiteConfig = {inviteOnly: false, communityUrl: null, version: null, googleSignIn: false, lichessSignIn: false,
    turnstileSiteKey: null, customEvents: false};
let config: SiteConfig = DEFAULT_CONFIG;
let pending: Promise<SiteConfig> | null = null;
const listeners = new Set<() => void>();

function parseConfig(raw: unknown): SiteConfig {
    const data = (raw && typeof raw === 'object' ? raw : {}) as Record<string, unknown>;
    const url = typeof data.community_url === 'string' && /^https?:\/\//.test(data.community_url) ? data.community_url : null;
    return {
        inviteOnly: data.invite_only === true,
        communityUrl: url,
        version: typeof data.version === 'string' ? data.version : null,
        googleSignIn: data.google_sign_in === true,
        lichessSignIn: data.lichess_sign_in === true,
        turnstileSiteKey: typeof data.turnstile_site_key === 'string' && data.turnstile_site_key ? data.turnstile_site_key : null,
        customEvents: data.custom_events === true,
    };
}

/** Site settings from the server. Without a network or on error — defaults: registration open, no link. */
export function loadSiteConfig(): Promise<SiteConfig> {
    pending ??= (async () => {
        try {
            config = parseConfig(await apiRequest<unknown>('/beta/config'));
            listeners.forEach((notify) => notify());
        } catch {
            // the defaults remain
        }
        return config;
    })();
    return pending;
}

function subscribe(listener: () => void): () => void {
    listeners.add(listener);
    return () => listeners.delete(listener);
}

/** Hook: site settings. Until the server responds — defaults; one request per tab for all hooks. */
export function useSiteConfig(): SiteConfig {
    const current = useSyncExternalStore(subscribe, () => config, () => config);
    useEffect(() => {
        void loadSiteConfig();
    }, []);
    return current;
}

/**
 * Hook: the site settings as already loaded by the app (App.tsx loads them at start through useSiteConfig); it asks the
 * server nothing itself, so a section deep in a page does not add a request of its own.
 */
export function useLoadedSiteConfig(): SiteConfig {
    return useSyncExternalStore(subscribe, () => config, () => config);
}

/** Tests only: forget the loaded settings. */
export function resetSiteConfig(): void {
    config = DEFAULT_CONFIG;
    pending = null;
}

/** Community platform by link address — for the label. */
export function communityPlatform(url: string): 'telegram' | 'discord' | 'generic' {
    let host = '';
    try {
        host = new URL(url).hostname.toLowerCase();
    } catch {
        return 'generic';
    }
    if (host === 't.me' || host === 'telegram.me' || host.endsWith('.t.me')) return 'telegram';
    if (host === 'discord.gg' || host === 'discord.com' || host.endsWith('.discord.com')) return 'discord';
    return 'generic';
}
