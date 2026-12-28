// --- FILE: frontend/src/services/authToken.ts ---
// Login token (task 17.5). The short-lived access token lives only in page memory — an injected script (XSS) will not find
// it in localStorage; the long login keeps the refresh token in an httpOnly cookie that JavaScript cannot see at all.
// On page load the session is restored from the cookie (restoreSession); a minute before expiry the token
// refreshes itself; a failed refresh means logout (the regence-auth-expired event). A logout the server could not finish
// (503: the session store was down) is retried, and until it goes through no refresh signs the device back in with the
// cookie the server kept for that retry (task 39.212); a sign-in first finishes or drops such a logout (beforeSignIn), so
// a late logout never signs out the new session. With localStorage unavailable the pending mark lives in this page only:
// a reload then signs back in with the kept cookie.
// Server: POST /api/v1/auth/refresh and /auth/logout (src/api/auth.py), sessions — src/services/auth_sessions.py.
// The access token lifetime is set by the server (ACCESS_TOKEN_EXPIRE_MINUTES, 15 minutes); the client reads it from the token's exp field.

import {API_BASE_URL} from '../config/api';
import {quietFailure} from './failures';
import {withTimeLimit} from './timeLimit';

/** localStorage key where the token lived in earlier versions; now it is only erased (dropLegacyToken). */
const LEGACY_STORAGE_KEY = 'token';
/** localStorage key set while a logout has not reached the server: the cookie still names a live session. */
const LOGOUT_PENDING_KEY = 'regence_logout_pending';
/** A logout the server could not finish is tried this many times, LOGOUT_RETRY_MS apart, doubling. */
const LOGOUT_ATTEMPTS = 3;
const LOGOUT_RETRY_MS = 1_000;
/** The longest wait for one logout request: a sign-in waits for it (beforeSignIn), so it must not hang. */
const LOGOUT_TIMEOUT_MS = 5_000;
/** How long before the token expires a new one is requested. */
const REFRESH_AHEAD_MS = 60_000;
/** A refresh the server could not answer (offline, 5xx during a deploy) is retried - never a logout - after a pause from
 * REFRESH_RETRY_MS doubling up to REFRESH_RETRY_MAX_MS, with a random spread so open tabs do not retry in step. */
const REFRESH_RETRY_MS = 15_000;
const REFRESH_RETRY_MAX_MS = 120_000;
/**
 * The longest wait for a session refresh, body included. Unanswered, it counts as "no answer" (retried, never a
 * logout): a refresh hung in a half-open network kept every caller waiting - the WebSocket reconnect too (task 39.28).
 */
export const REFRESH_TIMEOUT_MS = 10_000;
let refreshRetries = 0;
/**
 * window event: the token could not be refreshed (by the timer here or when issuing a WS ticket in gameSocket.ts).
 * The UI logout itself does not happen through it but through onTokenChange: on failure refreshSession sets the token to null,
 * and App.tsx learns about it by subscription. The app has no listeners of the event — only tests check it.
 */
export const AUTH_EXPIRED_EVENT = 'regence-auth-expired';

let current: string | null = null;
let refreshTimer: ReturnType<typeof setTimeout> | null = null;
const listeners = new Set<(token: string | null) => void>();

/** The token from earlier versions in localStorage is no longer used: it lived a day and was accessible to scripts. */
function dropLegacyToken(): void {
    try {
        localStorage.removeItem(LEGACY_STORAGE_KEY);
    } catch {
        // storage unavailable — nothing is stored anyway
    }
}

/** The JWT payload (not verified - the server does that); null — cannot be parsed. */
function payloadOf(token: string): Record<string, unknown> | null {
    try {
        return JSON.parse(atob(token.split('.')[1].replace(/-/g, '+').replace(/_/g, '/')));
    } catch {
        return null;
    }
}

/** JWT expiry moment (ms) from the exp field; null — cannot be parsed. */
function expiresAt(token: string): number | null {
    const exp = payloadOf(token)?.exp;
    return typeof exp === 'number' ? exp * 1000 : null;
}

/**
 * Whose token it is (the sub field, the player id); null — cannot be parsed. A refreshed token of the same player has
 * the same subject: the game socket keeps its connection then and reopens only for another player.
 */
export function tokenSubject(token: string | null): string | null {
    const sub = token ? payloadOf(token)?.sub : undefined;
    return sub === undefined || sub === null ? null : String(sub);
}

/** What a background refresh (the timer, a retry, waking up) does with its outcome: logout, or try again later. */
function onBackgroundOutcome(outcome: RefreshOutcome): void {
    if (outcome.kind === 'none') window.dispatchEvent(new Event(AUTH_EXPIRED_EVENT));
    else if (outcome.kind === 'unavailable') retryLater();
}

/** Refresh timer: fires REFRESH_AHEAD_MS before the token expires, but no sooner than one second from now. */
function schedule(token: string | null): void {
    if (refreshTimer) clearTimeout(refreshTimer);
    refreshTimer = null;
    const exp = token ? expiresAt(token) : null;
    if (exp === null) return;
    refreshTimer = setTimeout(() => {
        void refreshOutcome().then(onBackgroundOutcome);
    }, Math.max(1_000, exp - Date.now() - REFRESH_AHEAD_MS));
}

/**
 * Refreshes the session at once when the token is due (expired or within REFRESH_AHEAD_MS): the page coming back into
 * view or the network coming back (task 43.10) - the timer may have slept with the laptop, and the first request after
 * waking should not be the one that finds out. Not due, or not logged in - nothing.
 */
export function refreshIfDue(now: number = Date.now()): void {
    const exp = current ? expiresAt(current) : null;
    if (exp === null || exp - now > REFRESH_AHEAD_MS) return;
    void refreshOutcome().then(onBackgroundOutcome);
}

/** Listens for the page becoming visible and the network coming back (refreshIfDue); returns the way to stop. */
export function installWakeRefresh(): () => void {
    const onWake = () => {
        if (document.visibilityState !== 'hidden') refreshIfDue();
    };
    document.addEventListener('visibilitychange', onWake);
    window.addEventListener('online', onWake);
    return () => {
        document.removeEventListener('visibilitychange', onWake);
        window.removeEventListener('online', onWake);
    };
}

/** Current access token from page memory; null — the player is not logged in (or login is still being restored). */
export function getToken(): string | null {
    return current;
}

/** The pending mark of this page, for a browser without localStorage. */
let pendingHere = false;
/** The logout request on the wire now: it carries the old cookie, and its answer clears the cookie. */
let logoutRequest: Promise<unknown> | null = null;

/** Whether a logout is still waiting for the server (localStorage, shared by the tabs). */
function logoutPending(): boolean {
    try {
        return localStorage.getItem(LOGOUT_PENDING_KEY) !== null;
    } catch {
        return pendingHere;
    }
}

function markLogoutPending(pending: boolean): void {
    pendingHere = pending;
    try {
        if (pending) localStorage.setItem(LOGOUT_PENDING_KEY, '1');
        else localStorage.removeItem(LOGOUT_PENDING_KEY);
    } catch {
        // storage unavailable: the logout is only retried within this call
    }
}

/** Remember the token (after login, registration or refresh), restart the timer and notify subscribers. */
export function setToken(token: string | null): void {
    current = token;
    schedule(token);
    listeners.forEach((listener) => listener(token));
}

/** Forget the token (logout, expired session). The server cookie is erased by logout(). */
export function clearToken(): void {
    setToken(null);
}

/** Subscribe to token changes (login, logout, refresh); returns an unsubscribe function. */
export function onTokenChange(listener: (token: string | null) => void): () => void {
    listeners.add(listener);
    return () => listeners.delete(listener);
}

/**
 * What a refresh found out: a new token; no session (the server refused the cookie: 401/403 - the only answer that means
 * logout); or unknown (no answer, a 5xx while the server restarts) - then the token is kept and the refresh retried,
 * so a network blip never logs a player out mid-game (review 03.12.2026, independent review of C-03).
 */
export type RefreshOutcome = {kind: 'token'; token: string} | {kind: 'none'} | {kind: 'unavailable'};

let inFlightOutcome: Promise<RefreshOutcome> | null = null;

/** A pending retry after the timer's refresh got no answer (the game socket retries through its own backoff). */
function retryLater(): void {
    if (refreshTimer) clearTimeout(refreshTimer);
    const pause = Math.min(REFRESH_RETRY_MAX_MS, REFRESH_RETRY_MS * 2 ** refreshRetries) * (0.5 + Math.random() / 2);
    refreshRetries += 1;
    refreshTimer = setTimeout(() => {
        void refreshOutcome().then(onBackgroundOutcome);
    }, pause);
}

/** A new access token via the refresh cookie, telling "no session" from "no answer"; concurrent calls share one request. */
export function refreshOutcome(): Promise<RefreshOutcome> {
    if (!inFlightOutcome) {
        const before = current;
        inFlightOutcome = withTimeLimit(REFRESH_TIMEOUT_MS, 'session refresh: no answer in time', async (signal): Promise<RefreshOutcome> => {
            // The player logged out and the server has not deleted the session yet: try once more, and never let the
            // kept cookie sign them back in meanwhile.
            if (logoutPending()) {
                await finishLogout(1);
                return {kind: 'none'};
            }
            const res = await fetch(`${API_BASE_URL}/api/v1/auth/refresh`, {method: 'POST', credentials: 'include', signal});
            if (res.ok) {
                const token = (await res.json().catch(() => ({})))?.access_token;
                // A 200 without a token (a proxy or cache answering) is no answer, never a logout.
                return typeof token === 'string' && token ? {kind: 'token', token} : {kind: 'unavailable'};
            }
            return res.status === 401 || res.status === 403 ? {kind: 'none'} : {kind: 'unavailable'};
        })
            .catch((err): RefreshOutcome => {
                quietFailure('session refresh')(err);
                return {kind: 'unavailable'};
            })
            .then((outcome) => {
                // The player may have logged in again while the request was running — a refusal does not erase the
                // fresh token; an unanswered refresh erases nothing at all.
                if (outcome.kind === 'token' && before !== null && current === null) {
                    // Logged out while the refresh ran: the old cookie must not sign the player back in.
                    return {kind: 'none'} as RefreshOutcome;
                }
                if (outcome.kind === 'token') {
                    refreshRetries = 0;
                    setToken(outcome.token);
                } else if (outcome.kind === 'none' && current === before) {
                    setToken(null);
                }
                return outcome;
            })
            .finally(() => {
                inFlightOutcome = null;
            });
    }
    return inFlightOutcome;
}

/** New access token via the refresh cookie; null — no token now (no session, or no answer: see refreshOutcome). */
export function refreshSession(): Promise<string | null> {
    return refreshOutcome().then((outcome) => (outcome.kind === 'token' ? outcome.token : null));
}

/** On page load: remove the old token from localStorage and restore login via the cookie. */
export function restoreSession(): Promise<string | null> {
    dropLegacyToken();
    return current ? Promise.resolve(current) : refreshSession();
}

/**
 * Logout on this device: the token is forgotten at once, then the server deletes the session. A 503 (the session store
 * was down: the server kept the cookie) or no answer is retried; still unfinished, the logout stays pending - the next
 * refresh tries it again instead of signing the player back in (task 39.212).
 */
export async function logout(): Promise<void> {
    markLogoutPending(true);
    clearToken();  // the UI logs out immediately without waiting for the server
    await finishLogout(LOGOUT_ATTEMPTS);
}

/**
 * Up to `attempts` logout requests; true - the server deleted the session (2xx), and nothing is pending. Anything else
 * (a 503, no answer, a proxy's 4xx) is tried again. A sign-in meanwhile, in this tab or another, ends the retries: it
 * clears the shared mark (beforeSignIn), the cookie is the new session's now, and a late logout would sign it out.
 */
async function finishLogout(attempts: number): Promise<boolean> {
    for (let attempt = 0; attempt < attempts; attempt += 1) {
        if (attempt > 0) await new Promise((resolve) => setTimeout(resolve, LOGOUT_RETRY_MS * 2 ** (attempt - 1)));
        if (current !== null || !logoutPending()) return false;
        if (await sendLogout()) {
            markLogoutPending(false);
            return true;
        }
    }
    return false;
}

/** One logout request, bounded by LOGOUT_TIMEOUT_MS; true - the server deleted the session. */
async function sendLogout(): Promise<boolean> {
    const request = fetch(`${API_BASE_URL}/api/v1/auth/logout`, {
        method: 'POST', credentials: 'include', signal: AbortSignal.timeout(LOGOUT_TIMEOUT_MS),
    }).then((res) => res.ok, () => false);   // no network or no answer in time: tried again, or by the next refresh
    logoutRequest = request;
    try {
        return await request;
    } finally {
        if (logoutRequest === request) logoutRequest = null;
    }
}

/**
 * Called by every sign-in before its request (http.ts for the forms, AuthModal for the provider buttons). A logout on
 * the wire carries the old cookie and its answer clears the cookie: it lands first, or it would delete the new one. A
 * logout still pending is tried once more - the old session should not outlive it - and then dropped either way: the
 * sign-in replaces the cookie, and the mark would make the next refresh sign the new session out (task 39.212).
 */
export async function beforeSignIn(): Promise<void> {
    if (logoutRequest) await logoutRequest;
    else if (logoutPending()) await sendLogout();
    markLogoutPending(false);
}
