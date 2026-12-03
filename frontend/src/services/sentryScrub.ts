// --- FILE: frontend/src/services/sentryScrub.ts ---
// Personal data out of the page's Sentry events (GDPR, task 41.12): the same rules as the server's
// src/core/privacy_scrub.py. In any text: e-mail addresses keep only the first letter and the domain, IPv4 addresses lose
// the last octet, JWTs and bearer tokens and the values of token-like URL parameters (the password reset, e-mail and
// guardian links carry a token) are masked. An event keeps of the user only the numeric id and loses cookies and auth
// headers. Used by services/sentry.ts as beforeSend, beforeSendTransaction and beforeBreadcrumb.

export const MASK = '[masked]';

const EMAIL = /\b([A-Za-z0-9])[A-Za-z0-9._%+-]*@([A-Za-z0-9.-]+\.[A-Za-z]{2,})\b/g;
const IPV4 = /\b(\d{1,3}\.\d{1,3}\.\d{1,3})\.\d{1,3}\b/g;
const JWT = /\beyJ[A-Za-z0-9_-]{5,}\.[A-Za-z0-9_-]{5,}\.[A-Za-z0-9_-]{5,}\b/g;
const BEARER = /\b(bearer)\s+[A-Za-z0-9._~+/=-]{8,}/gi;
const SECRET_PARAM = /\b(token|code|secret|password|key|signature|sig)=([^&\s"']+)/gi;
/** Request headers that carry secrets as a whole. */
const DROPPED_HEADERS = new Set(['authorization', 'cookie', 'set-cookie', 'x-csrf-token']);

/** The text with e-mail addresses, IPv4 addresses, tokens and secret URL parameters masked. */
export function scrubText(text: string): string {
    return text
        .replace(JWT, MASK)
        .replace(BEARER, (_, word: string) => `${word} ${MASK}`)
        .replace(SECRET_PARAM, (_, name: string) => `${name}=${MASK}`)
        .replace(EMAIL, (_, first: string, domain: string) => `${first}***@${domain}`)
        .replace(IPV4, (_, head: string) => `${head}.x`);
}

/** Every string inside a value (objects and arrays walked), masked. */
export function scrubValue<T>(value: T): T {
    if (typeof value === 'string') return scrubText(value) as T;
    if (Array.isArray(value)) return value.map((item) => scrubValue(item)) as T;
    if (value && typeof value === 'object') {
        return Object.fromEntries(Object.entries(value as Record<string, unknown>).map(([key, item]) => [key, scrubValue(item)])) as T;
    }
    return value;
}

type Scrubbable = { user?: Record<string, unknown>; request?: { cookies?: unknown; headers?: Record<string, string> } };

/** A Sentry event or transaction: the user reduced to the id, no cookies or auth headers, every string masked. */
export function scrubEvent<T extends object>(event: T): T {
    const copy = {...event} as T & Scrubbable;
    if (copy.user) copy.user = 'id' in copy.user ? {id: copy.user.id} : {};
    if (copy.request) {
        const {cookies: _cookies, ...request} = copy.request;
        if (request.headers) {
            request.headers = Object.fromEntries(Object.entries(request.headers)
                .filter(([name]) => !DROPPED_HEADERS.has(name.toLowerCase())));
        }
        copy.request = request;
    }
    return scrubValue(copy);
}
