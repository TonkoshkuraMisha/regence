// --- FILE: frontend/src/services/sentryScrub.ts ---
// Personal data out of the page's Sentry events (GDPR, task 41.12), by the rules of the server's
// src/core/privacy_scrub.py: in any text e-mail addresses (also URL-encoded) keep only the first letter and the domain,
// IPv4 addresses lose the last octet, JWTs and bearer tokens and the values of secret-like parameters (token=,
// refresh_token=, password=, "token": "...") are masked; the value under a secret-like key goes whole. An event keeps of
// the user only the numeric id and loses cookies and auth headers (a dict or a list of pairs). IPv6 is left to the server:
// the page does not see client addresses. The patterns are linear (bounded repeats around "@"), and a text longer than
// MAX_TEXT is cut first - the scrub runs on the main thread. Used by services/sentry.ts as beforeSend,
// beforeSendTransaction and beforeBreadcrumb.

export const MASK = '[masked]';
/** The longest text masked whole; the rest is cut off with a marker. */
export const MAX_TEXT = 32 * 1024;

const EMAIL = /\b([A-Za-z0-9])[A-Za-z0-9._%+-]{0,63}(?:@|%40)((?:[A-Za-z0-9-]{1,63}\.){1,8}[A-Za-z]{2,24})\b/g;
const IPV4 = /\b(\d{1,3}\.\d{1,3}\.\d{1,3})\.\d{1,3}\b/g;
const JWT = /\beyJ[A-Za-z0-9_-]{5,}\.[A-Za-z0-9_-]{5,}\.[A-Za-z0-9_-]{5,}\b/g;
// A player's name after a path that carries one (task 49.3) - the same rule as src/core/privacy_scrub.NAME_IN_PATH:
// /profile/<name>, /messages/<name>, /messages/with|block/<name>, /feed/user/<name>, /members/<name>, /consents/<name>.
const NAME_IN_PATH = new RegExp(String.raw`(/(?:profile/(?!(?:me|games|leaderboard|matchmaking)(?:[/?#\s"']|$))|messages/(?:with/|block/)?(?!(?:with|block|unread|settings)(?:[/?#\s"']|$))|feed/user/|members/|consents/))[^/?#\s"']+`, 'g');
export const NAME_MASK = '[name]';
const BEARER = /\b(bearer)\s+[A-Za-z0-9._~+/=-]{8,}/gi;
/** A secret-like name: anything ending in token, secret or password, or one of the short link parameters. */
const SECRET_NAME = String.raw`[\w-]{0,40}(?:token|secret|password|passwd)|code|key|signature|sig|api_key`;
const SECRET_PARAM = new RegExp(String.raw`\b(${SECRET_NAME})(=|"?\s*:\s*")([^&\s"',;\x5c]+)`, 'gi');
const SECRET_KEY = new RegExp(String.raw`^(?:${SECRET_NAME})$`, 'i');
/** Request headers that carry secrets as a whole. */
const DROPPED_HEADERS = new Set(['authorization', 'cookie', 'set-cookie', 'x-csrf-token']);

/** The text with e-mail addresses, IPv4 addresses, tokens and secret parameters masked. */
export function scrubText(text: string): string {
    const bounded = text.length > MAX_TEXT ? `${text.slice(0, MAX_TEXT)}...[cut]` : text;
    return bounded
        .replace(JWT, MASK)
        .replace(NAME_IN_PATH, (_, path: string) => `${path}${NAME_MASK}`)
        .replace(BEARER, (_, word: string) => `${word} ${MASK}`)
        .replace(SECRET_PARAM, (_, name: string, separator: string) => `${name}${separator}${MASK}`)
        .replace(EMAIL, (_, first: string, domain: string) => `${first}***@${domain}`)
        .replace(IPV4, (_, head: string) => `${head}.x`);
}

/** Every string inside a value (objects and arrays walked) masked; the value under a secret-like key replaced whole. */
export function scrubValue<T>(value: T): T {
    if (typeof value === 'string') return scrubText(value) as T;
    if (Array.isArray(value)) return value.map((item) => scrubValue(item)) as T;
    if (value && typeof value === 'object') {
        return Object.fromEntries(Object.entries(value as Record<string, unknown>).map(([key, item]) => [key,
            SECRET_KEY.test(key) && item !== null && item !== undefined && item !== '' ? MASK : scrubValue(item)])) as T;
    }
    return value;
}

const keepHeader = (name: unknown) => !(typeof name === 'string' && DROPPED_HEADERS.has(name.toLowerCase()));

type Headers = Record<string, string> | [string, string][];
type Scrubbable = { user?: Record<string, unknown>; request?: { cookies?: unknown; headers?: Headers } };

/** A Sentry event or transaction: the user reduced to the id, no cookies or auth headers, every string masked. */
export function scrubEvent<T extends object>(event: T): T {
    const copy = {...event} as T & Scrubbable;
    if (copy.user) copy.user = 'id' in copy.user ? {id: copy.user.id} : {};
    if (copy.request) {
        const {cookies: _cookies, ...request} = copy.request;
        if (Array.isArray(request.headers)) {
            request.headers = request.headers.filter((pair) => keepHeader(pair[0]));
        } else if (request.headers) {
            request.headers = Object.fromEntries(Object.entries(request.headers).filter(([name]) => keepHeader(name)));
        }
        copy.request = request;
    }
    return scrubValue(copy);
}
