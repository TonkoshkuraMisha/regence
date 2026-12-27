// Coaching clubs (task 25.3): the player's clubs, opening one, the invite preview and joining, leaving, removing a
// student, a new invite code, homework and the coach's progress table; the public catalogue of listed clubs and joining
// a listed club without the code (task 26.2), and the player's memberships that wait for the guardian - a new letter or
// coming back (task 39.173). Requests go to /api/v1/clubs (routes in
// src/api/clubs.py, rules in src/services/clubs.py and club_rules.py). Homework items are the Activity of
// content/programs.ts; whether one is done is matched by services/courseProgress.ts (activityDone).

import {apiRequest} from './http';
import type {CourseFacts} from './courseProgress';
import type {HomeworkItem} from '../content/homework';

/** A club card (clubs._card). */
export interface ClubCard {
    id: number;
    name: string;
    about: string;
    coach: string | null;
    /** A child coach this viewer may not see (task 39.162): no name, and the description is empty. */
    coach_hidden?: boolean;
    students: number;
    is_coach: boolean;
    /** The coach lists the club in the public catalogue (task 26.2). */
    listed: boolean;
}

export interface Assignment {
    id: number;
    title: string;
    note: string;
    /** A child coach this viewer may not see (task 39.162): the title and note are empty, the exercises stay. */
    text_hidden?: boolean;
    items: HomeworkItem[];
    due_at: string | null;
    created_at: string | null;
}

/** The club page (clubs.view) for its coach and students: the coach also gets the invite code. */
export interface ClubView extends ClubCard {
    public: false;
    /** The students' names; null for a child this viewer may not see - "Hidden player" (task 39.91). */
    members: (string | null)[];
    assignments: Assignment[];
    max_students: number;
    max_items: number;
    invite_code?: string;
}

/** The public page of a listed club for anyone outside it, a guest too (task 26.2). */
export interface ClubPublicView extends ClubCard {
    public: true;
}

export interface ClubPreview extends ClubCard {
    joined: boolean;
    /** A child's request waits for the guardian's e-mailed consent (task 36.2b). */
    pending_guardian?: boolean;
}

/** The answer to a child's join (task 36.2b): the letter went to the guardian, shown masked. */
export interface ClubPending {
    pending_guardian: true;
    club_id: number;
    club: string;
    email: string;
}

/** Whether a join answer is a child's pending request rather than the club page. */
export function isPending(answer: ClubView | ClubPending): answer is ClubPending {
    return 'pending_guardian' in answer && answer.pending_guardian === true;
}

export interface MyClubs {
    coached: ClubCard[];
    joined: ClubCard[];
    /** The clubs where the player's membership waits for the guardian's consent (task 39.173); absent from an API older
     * than this client, for the seconds of a deploy. */
    pending?: ClubCard[];
    max_clubs: number;
}

/** One row of the coach's progress table (clubs.progress). */
export interface StudentProgress {
    username: string;
    puzzle_rating: number;
    ratings: { blitz: number; rapid: number; classical: number };
    games_recent: number;
    last_game_at: string | null;
    facts: CourseFacts;
}

export interface ClubProgress {
    club_id: number;
    active_days: number;
    students: StudentProgress[];
}

export interface AssignmentDraft {
    title: string;
    note: string;
    due_at: string | null;
    items: HomeworkItem[];
}

/** The coach's view of the club table for the club's own site (task 41.34). */
export interface ClubTableStatus {
    /** The children whose guardian allowed the table (the coach may take one out). */
    allowed: string[];
    key_set: boolean;
    key_created_at: string | null;
    students: number;
    kids: number;
    kids_allowed: number;
    kids_without_email: number;
}

/**
 * What asking the guardians did: letters sent, letters still waiting from earlier (not sent again), children without a
 * confirmed address, addresses the mail provider refused, letters held by the daily allowance.
 */
export interface ClubTableAsked {
    asked: number;
    pending: number;
    no_email: number;
    undeliverable: number;
    limited: number;
}

const request = <T>(path: string, init: RequestInit = {}) => apiRequest<T>(`/clubs${path}`, init);
const json = (method: string, body: unknown): RequestInit => ({method, body: JSON.stringify(body)});

export const clubsApi = {
    mine: () => request<MyClubs>(''),
    create: (name: string, about: string) => request<ClubView>('', json('POST', {name, about})),
    get: (id: number) => request<ClubView | ClubPublicView>(`/${id}`),
    catalog: () => request<{ clubs: ClubCard[] }>('/catalog'),
    update: (id: number, name: string, about: string, listed: boolean) =>
        request<ClubView>(`/${id}`, json('PATCH', {name, about, listed})),
    joinListed: (id: number) => request<ClubView | ClubPending>(`/${id}/join`, {method: 'POST'}),
    /** The player's own membership that waits for the guardian: a new letter in kid mode, else back in the club. */
    rejoin: (id: number) => request<ClubView | ClubPending>(`/${id}/rejoin`, {method: 'POST'}),
    disband: (id: number) => request<void>(`/${id}`, {method: 'DELETE'}),
    newCode: (id: number) => request<ClubView>(`/${id}/code`, {method: 'POST'}),
    preview: (code: string) => request<ClubPreview>(`/join/${encodeURIComponent(code)}`),
    join: (code: string) => request<ClubView | ClubPending>('/join', json('POST', {code})),
    /** The guardian's link from the letter (no sign-in needed). */
    guardianConfirm: (token: string) => request<{ club: string; username: string }>('/guardian-confirm', json('POST', {token})),
    leave: (id: number) => request<void>(`/${id}/membership`, {method: 'DELETE'}),
    remove: (id: number, username: string) =>
        request<ClubView>(`/${id}/members/${encodeURIComponent(username)}`, {method: 'DELETE'}),
    assign: (id: number, draft: AssignmentDraft) => request<Assignment>(`/${id}/assignments`, json('POST', draft)),
    unassign: (id: number, assignmentId: number) =>
        request<void>(`/${id}/assignments/${assignmentId}`, {method: 'DELETE'}),
    progress: (id: number) => request<ClubProgress>(`/${id}/progress`),
    /** The club table for the club's own site (task 41.34): status, a new key (shown once), revoke, guardian letters. */
    tableStatus: (id: number) => request<ClubTableStatus>(`/${id}/table`),
    tableKey: (id: number) => request<{ key: string; created_at: string }>(`/${id}/table/key`, {method: 'POST'}),
    tableKeyRevoke: (id: number) => request<void>(`/${id}/table/key`, {method: 'DELETE'}),
    tableConsents: (id: number) => request<ClubTableAsked>(`/${id}/table/consents`, {method: 'POST'}),
    tableWithdraw: (id: number, username: string) =>
        request<void>(`/${id}/table/consents/${encodeURIComponent(username)}`, {method: 'DELETE'}),
    /** The guardian's club-table link from the letter (no sign-in needed). */
    tableConsentConfirm: (token: string) =>
        request<{ club: string; username: string }>('/table-consent-confirm', json('POST', {token})),
};

/** The address the club's site asks for the table (with the key in the X-Club-Key header). */
export function clubTableUrl(id: number): string {
    return `${window.location.origin}/api/v1/public/clubs/${id}/table`;
}

/** The invite link a coach shares: it opens the club preview with the join button. */
export function inviteLink(code: string): string {
    return `${window.location.origin}/clubs/join/${code}`;
}
