// Sign-in with Google (task 23.4; whether it is set up comes with the site config, services/beta.ts): the start address (a full-page navigation to the server, which
// redirects to Google), the sign-up form of a new player and its completion, the player's identities and unlinking.
// Routes - src/api/oauth.py, rules - src/services/google_oauth.py. After a sign-in the server's callback sets the
// long-login cookie and returns to the page; the access token then comes from /auth/refresh like on every load. The answers
// the client reads are checked on arrival (apiChecked, task 48.16).

import {API_BASE_URL} from '../config/api';
import {apiChecked, apiRequest} from './http';
import {arrayOf, isBoolean, isString, nullable, shape} from './responseShape';
import type {Guard} from './responseShape';

/** The query parameters the server's callback returns to the site with. */
export const OAUTH_SIGNUP_PARAM = 'oauth_signup';
export const OAUTH_ERROR_PARAM = 'oauth_error';

export interface GoogleSignupInfo {
    /** A name suggested from the Google profile; empty - none fits the name rules. */
    username: string;
    email: string | null;
}

export interface SignInIdentity {
    /** The provider's code; only 'google' exists now, a new one is simply not Google here. */
    provider: string;
    created_at: string | null;
}

/**
 * The answers, checked on arrival (task 48.16): a sign-up answer without a token is the «unexpected answer» message, not
 * a token stored as undefined.
 */
const isSignupInfo: Guard<GoogleSignupInfo> = shape<GoogleSignupInfo>({username: isString, email: nullable(isString)});
const isSignupDone = shape<{ access_token: string; next: string }>({access_token: isString, next: isString});
const isIdentity = shape<SignInIdentity>({provider: isString, created_at: nullable(isString)});
const isIdentities = shape<{ identities: SignInIdentity[]; google: boolean }>({identities: arrayOf(isIdentity), google: isBoolean});

export const oauthApi = {
    signupInfo: (token: string) => apiChecked(`/auth/oauth/google/signup/${encodeURIComponent(token)}`, isSignupInfo),
    completeSignup: (body: Record<string, unknown>) =>
        // credentials: the response sets the long-login cookie, as /auth/login does.
        apiChecked('/auth/oauth/google/signup', isSignupDone, {
            method: 'POST', body: JSON.stringify(body), credentials: 'include',
        }),
    identities: () => apiChecked('/auth/oauth/identities', isIdentities),
    unlinkGoogle: () => apiRequest<void>('/auth/oauth/identities/google', {method: 'DELETE'}),
};

/** Where the "Continue with Google" button goes: the server's start, with the page to come back to. */
export function googleStartUrl(next: string): string {
    return `${API_BASE_URL}/api/v1/auth/oauth/google/start?next=${encodeURIComponent(next)}`;
}
