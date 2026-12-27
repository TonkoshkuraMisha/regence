// Sign-in with other providers - Google (task 23.4) and Lichess (task 55.2); whether each is set up comes with the site
// config (services/beta.ts): the start address (a full-page navigation to the server, which redirects to the provider),
// linking Lichess to a signed-in account, the sign-up form of a new player and its completion, the player's identities
// and unlinking. Routes - src/api/oauth.py, rules - src/services/google_oauth.py, lichess_oauth.py and oauth_flow.py.
// After a sign-in the server's callback sets the long-login cookie and returns to the page; the access token then comes
// from /auth/refresh like on every load. The answers the client reads are checked on arrival (apiChecked, task 48.16).

import {API_BASE_URL} from '../config/api';
import {apiChecked, apiRequest} from './http';
import {arrayOf, isBoolean, isString, nullable, shape} from './responseShape';
import type {Guard} from './responseShape';
import type {EmailSecret} from './account';

import type {SignInProvider} from './oauthParams';

// The callback's parameters and the providers live in services/oauthParams.ts (App.tsx reads them on the first load).
export {OAUTH_ERROR_PARAM, OAUTH_LINKED_PARAM, OAUTH_PROVIDER_PARAM, OAUTH_SIGNUP_PARAM, PROVIDER_NAMES, parseProvider}
    from './oauthParams';
export type {SignInProvider} from './oauthParams';

export interface ProviderSignupInfo {
    /** A name suggested from the provider's profile; empty - none fits the name rules. */
    username: string;
    /** The e-mail the provider confirmed (Google); Lichess gives none. */
    email: string | null;
}

export interface SignInIdentity {
    /** The provider's code ('google', 'lichess'). */
    provider: string;
    created_at: string | null;
}

/**
 * The answers, checked on arrival (task 48.16): a sign-up answer without a token is the «unexpected answer» message, not
 * a token stored as undefined.
 */
const isSignupInfo: Guard<ProviderSignupInfo> = shape<ProviderSignupInfo>({username: isString, email: nullable(isString)});
const isSignupDone = shape<{ access_token: string; next: string }>({access_token: isString, next: isString});
const isIdentity = shape<SignInIdentity>({provider: isString, created_at: nullable(isString)});
// lichess is optional: a server from before task 55.2 does not send it (the Lichess sign-in is off there).
const isIdentities = shape<{ identities: SignInIdentity[]; google: boolean; lichess?: boolean }>(
    {identities: arrayOf(isIdentity), google: isBoolean}, {lichess: isBoolean});
const isLinkStart = shape<{ url: string }>({url: isString});

export const oauthApi = {
    signupInfo: (token: string, provider: SignInProvider = 'google') =>
        apiChecked(`/auth/oauth/${provider}/signup/${encodeURIComponent(token)}`, isSignupInfo),
    completeSignup: (body: Record<string, unknown>, provider: SignInProvider = 'google') =>
        // credentials: the response sets the long-login cookie, as /auth/login does.
        apiChecked(`/auth/oauth/${provider}/signup`, isSignupDone, {
            method: 'POST', body: JSON.stringify(body), credentials: 'include',
        }),
    identities: () => apiChecked('/auth/oauth/identities', isIdentities),
    unlink: (provider: SignInProvider) => apiRequest<void>(`/auth/oauth/identities/${provider}`, {method: 'DELETE'}),
    unlinkGoogle: () => apiRequest<void>('/auth/oauth/identities/google', {method: 'DELETE'}),
    /** Lichess's consent address for linking it to this account; credentials: the answer sets the state cookie. */
    /** The password (or a child's guardian code) proves the owner: a session alone never adds a way in. */
    linkLichess: (next: string, proof: EmailSecret) =>
        apiChecked(`/auth/oauth/lichess/link?next=${encodeURIComponent(next)}`, isLinkStart, {
            method: 'POST', credentials: 'include', body: JSON.stringify(proof),
        }),
};

/** Where a "Continue with ..." button goes: the server's start, with the page to come back to. */
export function providerStartUrl(provider: SignInProvider, next: string): string {
    return `${API_BASE_URL}/api/v1/auth/oauth/${provider}/start?next=${encodeURIComponent(next)}`;
}

export function googleStartUrl(next: string): string {
    return providerStartUrl('google', next);
}
