// --- FILE: frontend/src/services/http.ts ---
// Common request to the server API (/api/v1/...) for services/*.ts modules: address from config/api.ts (API_BASE_URL), login token
// from authToken.ts if the player is logged in (without login the request goes without it — open sections are served anyway), JSON body
// with a Content-Type header. A server refusal becomes a UiError with text by error code (apiErrors.ts, codes —
// src/core/errors.py); network unavailable — UiError "no connection". Components do not hit the network themselves: they call a service,
// and the service calls apiRequest (JSON response) or apiFetch (whole response: PGN text, headers) (project rule: a component
// renders, services/*.ts goes to the network). apiResponse leaves the status to the caller: the game hooks read 409, 429
// and 5xx themselves (retry the bot move). A 401 to a request that carried a token is answered here (task 43.10): one
// session refresh (shared by every request that got it at once) and one repeat with the new token - after a laptop's
// sleep the first actions used to fail until the refresh timer woke up. The only other fetch is in authToken.ts: http.ts
// reads the token from it, and its refresh and logout requests carry the cookie, not the token.
// apiChecked also checks the answer's shape (services/responseShape.ts, task 48.16): an answer that does not fit is a
// UiError the page shows, not a crash deeper in a component.

import {API_BASE_URL} from '../config/api';
import {uiMessage} from '../i18n';
import type {MessageKey} from '../i18n';
import {readApiErrorOr, UiError} from './apiErrors';
import {beforeSignIn, getToken, refreshOutcome} from './authToken';
import {addBreadcrumb, CLIENT_ERRORS_PATH, newRequestId} from './breadcrumbs';
import type {Guard} from './responseShape';

/** HTTP "no content" response: such a request returns undefined, it has no body. */
const NO_CONTENT = 204;

/** Fallback refusal text: a catalog key or a key by HTTP status (e.g. 429 from a proxy without a body). */
export type Fallback = MessageKey | ((status: number) => MessageKey);

/** Full address of an API path — for links (href of a PGN download etc.), not for requests from code. */
export const apiUrl = (path: string) => `${API_BASE_URL}/api/v1${path}`;

/** HTTP "unauthorised": the access token was refused (expired, revoked). */
const UNAUTHORISED = 401;
/**
 * Paths of the sign-in itself: their 401 is the answer (a wrong password, no session), not an expired token. An exact
 * list, not the /auth/ prefix (review of 11.12.2026): the signed-in /auth/sessions, /auth/logout-all,
 * /auth/change-password, /auth/2fa/* and /auth/oauth/identities answer a wrong secret with 400, so their 401 is an
 * expired token and deserves the refresh and the repeat like any other route.
 */
const SIGN_IN_PATHS = ['/auth/login', '/auth/register', '/auth/restore', '/auth/refresh', '/auth/logout'] as const;
/**
 * The provider sign-in flows (start, callback, sign-up of Google and Lichess): their own redirects and answers, never a
 * refresh. Not /auth/oauth/lichess/link: it is a signed-in request, and its 401 is an expired token.
 */
const SIGN_IN_FLOW = /^\/auth\/oauth\/(google|lichess)\/(start|callback|signup)(\/|$)/;

/** The sign-ins that open a session (set the refresh cookie): they first settle a pending logout (beforeSignIn). */
const OPENS_SESSION = /^\/auth\/(login|register|restore|oauth\/(google|lichess)\/signup)$/;

/** Whether a 401 of this path is the sign-in's own answer (no refresh, no repeat). */
export function isSignInPath(path: string): boolean {
    const bare = path.split('?')[0];
    return (SIGN_IN_PATHS as readonly string[]).includes(bare) || SIGN_IN_FLOW.test(bare);
}

/**
 * Request to /api/v1{path} without a status check: the caller reads the status itself. The token, Content-Type and request
 * number are added as in apiFetch, headers from init extend them (not replace); a network failure is rethrown as fetch does.
 * A 401 to a request that carried a token gets one session refresh and one repeat (task 43.10); with no new token (no
 * session - the player is logged out by authToken, or no answer) the 401 is returned as it came. Repeating is safe: a 401
 * means the server refused the request before doing anything.
 */
export async function apiResponse(path: string, init: RequestInit = {}): Promise<Response> {
    if (OPENS_SESSION.test(path.split('?')[0])) await beforeSignIn();
    const token = getToken();
    const res = await send(path, init, token);
    // Logged out meanwhile (this tab or another): a refresh now would sign the player back in with the cookie the logout
    // has not erased yet - the 401 stays the answer.
    if (res.status !== UNAUTHORISED || !token || isSignInPath(path) || getToken() === null) return res;
    const outcome = await refreshOutcome();
    return outcome.kind === 'token' ? send(path, init, outcome.token, true) : res;
}

/** A caller's headers, without its Authorization when the repeat must carry the new token instead. */
function withoutAuth(headers: Record<string, string> | undefined, drop: boolean): Record<string, string> | undefined {
    if (!drop || !headers) return headers;
    return Object.fromEntries(Object.entries(headers).filter(([name]) => name.toLowerCase() !== 'authorization'));
}

/**
 * One request to /api/v1{path} with this token (or none), traced in the breadcrumbs. replaceAuth - the repeat after a
 * refresh: a caller's own Authorization header (many pass the token they read) would carry the refused token again.
 */
async function send(path: string, init: RequestInit, token: string | null, replaceAuth = false): Promise<Response> {
    // End-to-end request number: the server writes it to every log line and returns it in X-Request-ID; it is also in the reports
    // of page errors (clientErrors.ts). Requests of the reports themselves are not traced.
    const requestId = newRequestId();
    const tracked = path !== CLIENT_ERRORS_PATH;
    const label = `${init.method ?? 'GET'} ${path.split('?')[0]}`;
    let res: Response;
    try {
        res = await fetch(apiUrl(path), {
            ...init,
            headers: {
                ...(typeof init.body === 'string' ? {'Content-Type': 'application/json'} : {}),
                ...(token ? {Authorization: `Bearer ${token}`} : {}),
                'X-Request-ID': requestId,
                ...withoutAuth(init.headers as Record<string, string> | undefined, replaceAuth),
            },
        });
    } catch (err) {
        if (tracked) addBreadcrumb('request', `${label} (no connection)`, {request_id: requestId});
        throw err;
    }
    if (tracked) addBreadcrumb('request', label, {status: res.status, request_id: requestId});
    return res;
}

/**
 * Request to /api/v1{path}; the response is a checked Response (2xx status), the body is read by the caller: text, headers.
 * A refusal becomes a UiError by its code (fallback - without a known code), no network - UiError "no connection".
 */
export async function apiFetch(path: string, init: RequestInit = {}, fallback: Fallback = 'common.networkError'): Promise<Response> {
    let res: Response;
    try {
        res = await apiResponse(path, init);
    } catch {
        throw new UiError(uiMessage('common.noConnection'));
    }
    if (!res.ok) throw new UiError(await readApiErrorOr(res, typeof fallback === 'function' ? fallback(res.status) : fallback));
    return res;
}

/** How long pingServer waits for /health, ms: a hung request is "no connection", not a menu that waits for ever. */
export const PING_TIMEOUT_MS = 5000;

/**
 * Round trip to the server's /health (outside /api/v1) in ms, for the profile menu; -1 - no connection or no answer within
 * PING_TIMEOUT_MS. Measured on the monotonic performance.now(): a jump of the device clock is not latency (task 39.100).
 */
export async function pingServer(): Promise<number> {
    const abort = new AbortController();
    const timer = setTimeout(() => abort.abort(), PING_TIMEOUT_MS);
    const start = performance.now();
    try {
        await fetch(`${API_BASE_URL}/health`, {signal: abort.signal});
        return Math.round(performance.now() - start);
    } catch {
        return -1;
    } finally {
        clearTimeout(timer);
    }
}

/** Request to /api/v1{path}; the response is parsed JSON (204 — undefined). fallback — refusal text without a known code. */
export async function apiRequest<T>(path: string, init: RequestInit = {}, fallback: Fallback = 'common.networkError'): Promise<T> {
    const res = await apiFetch(path, init, fallback);
    if (res.status === NO_CONTENT) return undefined as T;
    return res.json() as Promise<T>;
}

/**
 * Request to /api/v1{path} whose JSON answer must fit `guard` (task 48.16, services/responseShape.ts). An answer that does
 * not fit (or is not JSON) becomes UiError "unexpected answer" - a message the page shows - instead of a crash deeper in
 * a component; the path is left in the breadcrumbs so an error report shows which endpoint answered wrongly.
 */
export async function apiChecked<T>(path: string, guard: Guard<T>, init: RequestInit = {},
                                    fallback: Fallback = 'common.networkError'): Promise<T> {
    const res = await apiFetch(path, init, fallback);
    const body = await readChecked(res, path, guard);
    if (body !== undefined) return body;
    throw new UiError(uiMessage('common.unexpectedAnswer'));
}

/**
 * The JSON body of a response already received, if it fits `guard`; otherwise undefined, with the path left in the
 * breadcrumbs (as apiChecked does). An abort or a network failure while the body is read is thrown, not taken for a
 * broken answer. For a poll that keeps what it showed when one answer is broken (task 48.16: the
 * lobby lists of useGameSocket) - there is nothing to tell the player, the next poll may fix it.
 */
export async function readChecked<T>(res: Response, path: string, guard: Guard<T>): Promise<T | undefined> {
    let body: unknown;
    try {
        body = await res.json();
    } catch (e) {
        // Only a body that is not JSON is a broken answer; an abort or a network drop while reading goes to the caller.
        if (!(e instanceof SyntaxError)) throw e;
        body = undefined;
    }
    if (guard(body)) return body;
    addBreadcrumb('request', `unexpected answer ${path}`, {status: res.status});
    return undefined;
}
