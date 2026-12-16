// --- FILE: frontend/src/services/presence.ts ---
// The player status dot (task 44.1): one shared store of who is online, playing or offline, for every name a page shows.
// The server decides (GET /api/v1/social/presence, src/services/presence.py): connections and live games from Redis, and
// who may see whom - a child only to the players the child follows, a player who hid the status only to themselves.
// A hidden or unknown status is null and the dot is not drawn.
//
// How it asks: components call usePresence(name); the names a page shows are gathered for PRESENCE_BATCH_DELAY_MS and
// asked in one request (up to MAX_PRESENCE_BATCH names each), then every name still on screen is asked again every
// PRESENCE_POLL_MS while the tab is visible - and at once when the tab becomes visible again. A name no longer on screen
// is not asked; a name that comes back on screen is asked again at once. Guests ask nothing (the endpoint needs a login).
// Another player signing in (or a sign-out) forgets the old answers and drops replies still in flight - they were made
// with the other player's view of who may see whom; the silent refresh of the same player's token changes nothing, so
// the dots do not blink. A reply that comes after a newer one is ignored, so a slow request cannot paint an old status
// over a fresh one. A failed request keeps the last answer for a while - one lost poll must not blink the dots - but an
// answer older than PRESENCE_STALE_ANSWER_MS is dropped when the next request fails too: no dot rather than an "online"
// that may have ended minutes ago (review 08.12.2026, A-11).

import {useEffect, useSyncExternalStore} from 'react';
import {getToken, onTokenChange, tokenSubject} from './authToken';
import {apiRequest} from './http';
import {quietFailure} from './failures';

export type PresenceStatus = 'online' | 'playing' | 'offline';

/** One player's status; game_id is the live game to watch while playing. */
export interface Presence {
    status: PresenceStatus;
    game_id: number | null;
}

/** How often the names on screen are asked again: about the server's staleness window (PRESENCE_STALE_MS, 35 s). */
export const PRESENCE_POLL_MS = 30_000;
/** How long the names of one render are gathered before the request, so a list of 50 rows is one request. */
export const PRESENCE_BATCH_DELAY_MS = 50;
/** The most names in one request - the server's presence_rules.MAX_PRESENCE_BATCH. */
export const MAX_PRESENCE_BATCH = 100;
/** A failed request drops the answers older than this, ms: two polls, so a single lost poll changes nothing on screen. */
export const PRESENCE_STALE_ANSWER_MS = 2 * PRESENCE_POLL_MS;

const watchers = new Map<string, number>();
const known = new Map<string, Presence | null>();
const answeredBy = new Map<string, number>();
const answeredAt = new Map<string, number>();
const listeners = new Set<() => void>();
let pending = new Set<string>();
let batchTimer: ReturnType<typeof setTimeout> | null = null;
let pollTimer: ReturnType<typeof setInterval> | null = null;
let requestSeq = 0;
let started = false;
// The signed-in player the answers belong to, and a counter bumped when that player changes (replies of an older one
// are dropped).
let viewer = tokenSubject(getToken());
let epoch = 0;

const key = (name: string) => name.trim().toLowerCase();
const visible = () => typeof document === 'undefined' || document.visibilityState !== 'hidden';
const emit = () => listeners.forEach((listener) => listener());

async function ask(names: string[]): Promise<void> {
    for (let i = 0; i < names.length; i += MAX_PRESENCE_BATCH) {
        const chunk = names.slice(i, i + MAX_PRESENCE_BATCH);
        const seq = ++requestSeq;
        const askedIn = epoch;
        const query = chunk.map((name) => `u=${encodeURIComponent(name)}`).join('&');
        const reply = await apiRequest<{players: Record<string, Presence | null>}>(`/social/presence?${query}`)
            .catch(quietFailure('presence'));
        const players = reply?.players;                    // a malformed answer (a proxy page, an old server) is no answer
        if (!getToken() || askedIn !== epoch) continue;
        if (!players || typeof players !== 'object') {
            forgetStale(chunk);
            continue;
        }
        for (const name of chunk) {
            if ((answeredBy.get(name) ?? 0) > seq) continue;     // a newer reply already answered this name
            answeredBy.set(name, seq);
            answeredAt.set(name, Date.now());
            known.set(name, players[name] ?? null);
        }
        emit();
    }
}

/** After a failed request: the names whose last answer is older than PRESENCE_STALE_ANSWER_MS lose their dot. */
function forgetStale(names: string[]): void {
    const now = Date.now();
    const stale = names.filter((name) => known.get(name) != null && now - (answeredAt.get(name) ?? 0) >= PRESENCE_STALE_ANSWER_MS);
    for (const name of stale) known.delete(name);
    if (stale.length > 0) emit();
}

function flush(): void {
    batchTimer = null;
    const names = [...pending].filter((name) => watchers.has(name));
    pending = new Set();
    if (names.length > 0 && getToken()) void ask(names);
}

function queue(names: Iterable<string>): void {
    for (const name of names) pending.add(name);
    if (batchTimer === null) batchTimer = setTimeout(flush, PRESENCE_BATCH_DELAY_MS);
}

function pollAll(): void {
    if (visible() && watchers.size > 0) queue(watchers.keys());
}

function onVisibility(): void {
    if (visible()) pollAll();
}

function start(): void {
    if (started) return;
    started = true;
    pollTimer = setInterval(pollAll, PRESENCE_POLL_MS);
    if (typeof document !== 'undefined') document.addEventListener('visibilitychange', onVisibility);
}

function stop(): void {
    if (!started) return;
    started = false;
    if (pollTimer !== null) clearInterval(pollTimer);
    pollTimer = null;
    if (typeof document !== 'undefined') document.removeEventListener('visibilitychange', onVisibility);
}

onTokenChange((token) => {
    const subject = tokenSubject(token);
    if (token && subject !== null && subject === viewer) return;   // the same player's refreshed token
    viewer = subject;
    epoch += 1;
    known.clear();
    answeredBy.clear();
    answeredAt.clear();
    emit();
    pollAll();
});

/** Start showing a player's dot: their status is asked in the next batch and kept fresh while watched. */
export function watchPresence(name: string): () => void {
    const k = key(name);
    if (!k) return () => {};
    const before = watchers.get(k) ?? 0;
    watchers.set(k, before + 1);
    start();
    if (before === 0) queue([k]);                       // new on screen, or back after a while: ask now
    return () => {
        const left = (watchers.get(k) ?? 1) - 1;
        if (left > 0) watchers.set(k, left);
        else watchers.delete(k);
        if (watchers.size === 0) stop();
    };
}

/** The player's status as last answered, or null (hidden, unknown, a guest or not answered yet). */
export function presenceOf(name: string): Presence | null {
    return known.get(key(name)) ?? null;
}

function subscribe(listener: () => void): () => void {
    listeners.add(listener);
    return () => listeners.delete(listener);
}

/** React hook: the player's status, kept fresh while the component is on screen. */
export function usePresence(name: string | null | undefined): Presence | null {
    useEffect(() => (name ? watchPresence(name) : undefined), [name]);
    return useSyncExternalStore(subscribe, () => (name ? presenceOf(name) : null), () => null);
}

/** For tests: forget everything and stop polling. */
export function resetPresence(): void {
    stop();
    if (batchTimer !== null) clearTimeout(batchTimer);
    batchTimer = null;
    watchers.clear();
    known.clear();
    answeredBy.clear();
    answeredAt.clear();
    pending = new Set();
    requestSeq = 0;
    viewer = tokenSubject(getToken());
    epoch += 1;
    emit();
}
