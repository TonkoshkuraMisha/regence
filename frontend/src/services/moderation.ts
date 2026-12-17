// --- FILE: frontend/src/services/moderation.ts ---
// Moderation (task 17.4): reports, appeal, queue and moderator decisions; the audit log of decisions (task 35.5).
// All requests go to /api/v1/moderation and only with login (routes src/api/moderation.py, rules —
// src/services/moderation.py). The queue and decisions are served only to a moderator; automation only creates tickets.

import {apiRequest} from './http';

/** Report reason: unfair play, insults, spam, other (REASONS on the server). */
export type ReportReason = 'cheating' | 'abuse' | 'spam' | 'other';
/**
 * Moderator decision (ACTIONS on the server): dismiss — reject; warn — warning; chat_ban — disable chat
 * for a day; mark_cheater / clear_cheater — confirm or remove the unfair play flag; accept — accept (a translation
 * fix); hide — remove the text; release — release what the filter held back.
 */
export type ModerationAction = 'dismiss' | 'warn' | 'chat_ban' | 'mark_cheater' | 'clear_cheater' | 'accept' | 'hide' | 'release'
    | 'grant_sponsor' | 'overturn';
/** The owner's actions through the server scripts, recorded in the audit log too (gate G-9). */
export type OwnerAction = 'appoint_mod' | 'revoke_mod' | 'reset_2fa' | 'reset_guardian' | 'verify_coach' | 'unverify_coach';

/** Ticket in the moderator queue (GET /moderation/queue). */
export interface QueueItem {
    id: number;
    /**
     * player and message — a report on a player or a game chat message; cheat_review — anti-cheat flag review;
     * appeal — appeal; translation — translation fix; content — a report on a direct message, post or
     * comment; held — text held back by the filter.
     */
    kind: 'player' | 'message' | 'cheat_review' | 'appeal' | 'translation' | 'content' | 'held' | 'sponsor_claim'
        | 'decision_appeal';
    reason: string;
    comment: string | null;
    /** Copy of the text being reported (saved at the moment of the report). */
    message_text: string | null;
    /**
     * A game chat message report: true - the server's copy of the chat holds this text from the reported player, false -
     * it does not (the reporter's words only, task 39.14); null - a text the server recorded itself or an older report.
     */
    message_verified?: boolean | null;
    /** For translation: "language:key" and page. */
    subject?: string | null;
    context?: string | null;
    game_id: number | null;
    created_at: string | null;
    reporter: string | null;
    target: string | null;
    /** Information about the player the ticket is about: anti-cheat flag, trust factor (users.trust_factor), number of reports. */
    target_is_cheater: boolean;
    target_trust: number | null;
    reports_on_target: number;
}

/** State of the player themself (GET /moderation/me): role, unfair play flag, open appeal, chat ban. */
export interface ModerationMe {
    /** The role acts: the moderator role and the two-step setup the owner endorsed (tasks 35.13, 39.1). */
    is_moderator: boolean;
    /** The role is given but waits for two-step sign-in. */
    moderator_needs_two_factor: boolean;
    /** Two-step sign-in is on, but the owner has not endorsed this setup (made after the appointment, task 39.1). */
    moderator_needs_appointment: boolean;
    is_cheater: boolean;
    open_appeal: boolean;
    /** Until when chat is disabled (ISO); null — chat is not disabled. */
    chat_banned_until: string | null;
}

/** A row of the moderators' audit log (GET /moderation/log): who decided what, about whom, when and why. */
export interface ModerationLogEntry {
    id: number;
    report_id: number | null;
    action: ModerationAction | OwnerAction;
    /** The moderator's reason in their own words; null - none was written. */
    note: string | null;
    /** null - the account was deleted (or the owner acted: by_owner). */
    moderator: string | null;
    /** The owner acted through a server script: there is no moderator. Absent from an older server. */
    by_owner?: boolean;
    target: string | null;
    created_at: string | null;
}

/** Request to /api/v1/moderation via the common http.ts wrapper (token, JSON, errors). */
const call = <T>(path: string, init: RequestInit = {}) => apiRequest<T>(`/moderation${path}`, init);

/** Summary of violations over 30 days (GET /moderation/summary, src/services/moderation_report.py). */
export interface ViolationsSummary {
    days: number;
    opened: number;
    resolved: number;
    open_now: number;
    oldest_open_hours: number | null;
    by_kind: Record<string, number>;
    by_action: Record<string, number>;
    cheaters: number;
    top_targets: { username: string; reports: number }[];
}

/** Product metrics (GET /moderation/metrics, src/services/product_metrics.py summary); retention keys are day numbers. */
export interface ProductMetrics {
    retention_days: number[];
    cohorts: {
        day: string; registered: number; activated_fast: number; activated_day: number;
        /** null - the day has not come yet for this cohort. */
        retained: Record<string, number | null>;
    }[];
    totals: { registered: number; activated_fast: number; activated_day: number; retained: Record<string, [number, number]> };
    reached: Record<string, number>;
    total_users: number;
}

/** The periods of the public moderation report, days (src/services/moderation_report.TRANSPARENCY_PERIODS). */
export const TRANSPARENCY_PERIODS = [30, 365] as const;
export type TransparencyPeriod = typeof TRANSPARENCY_PERIODS[number];

/** The public moderation report (task 36.5, DSA): counts only, no names (GET /moderation/transparency). */
export interface ModerationTransparencyReport {
    days: number;
    notices: number;
    notices_by_reason: Record<string, number>;
    /** Requests raised by automation: held (the civility filter) and cheat_review (the fair-play check). */
    automated: Record<string, number>;
    decisions: number;
    decisions_by_action: Record<string, number>;
    appeals_filed: number;
    appeals_upheld: number;
    median_hours_to_decision: number | null;
}

export const moderationApi = {
    /** The public moderation report for 30 or 365 days; open without sign-in. */
    transparency: (days: TransparencyPeriod) => call<ModerationTransparencyReport>(`/transparency?days=${days}`),
    me: () => call<ModerationMe>('/me'),
    /**
     * Report on a player or on a message (message_text — a copy of it) in a game chat (game_id), a study room
     * (study_code, task 46.2) or a tournament chat (arena_id, 13.12.2026).
     */
    report: (body: { target: string; kind: 'player' | 'message'; reason: ReportReason; comment?: string; message_text?: string; game_id?: number | null; study_code?: string; arena_id?: number }) =>
        call<{ id: number }>('/reports', {method: 'POST', body: JSON.stringify(body)}),
    /** Translation fix from "translation helper" mode: catalog key, current text and the proposed one. */
    suggestTranslation: (body: { language: string; key: string; current: string; suggestion: string; context: string }) =>
        call<{ id: number }>('/translations', {method: 'POST', body: JSON.stringify(body)}),
    /** Appeal against an unfair play flag (one open per player). */
    appeal: (comment: string) => call<{ id: number }>('/appeal', {method: 'POST', body: JSON.stringify({comment})}),
    /** Disagree with a moderator's decision against oneself (DSA: the moderation_action notification links here). */
    appealDecision: (reportId: number, comment: string) =>
        call<{ id: number }>('/decision-appeal', {method: 'POST', body: JSON.stringify({report_id: reportId, comment})}),
    /** The oldest open requests (a page, src/services/moderation.QUEUE_PAGE) and how many are open in all (task 39.93). */
    queue: () => call<{ reports: QueueItem[]; total: number }>('/queue'),
    summary: () => call<ViolationsSummary>('/summary'),
    metrics: (days: number) => call<ProductMetrics>(`/metrics?days=${days}`),
    /** Report on a text (tasks 30.3, 46.2): subject — "dm:12", "post:5", "comment:7", "club:3", "homework:8", "team:4". */
    reportText: (subject: string, reason: ReportReason) =>
        call<{ id: number }>('/reports/text', {method: 'POST', body: JSON.stringify({subject, reason})}),
    /** A decision on a ticket; note - the reason for the audit log (the server requires it for mark_cheater). */
    resolve: (id: number, action: ModerationAction, note?: string) =>
        call<{ id: number; action: string }>(`/reports/${id}/resolve`, {method: 'POST', body: JSON.stringify({action, note: note || null})}),
    /** The latest moderator decisions with their reasons (moderators only). */
    log: () => call<{ entries: ModerationLogEntry[] }>('/log'),
};
