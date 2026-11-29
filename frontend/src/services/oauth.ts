// Sign-in with Google (task 23.4; whether it is set up comes with the site config, services/beta.ts): the start address (a full-page navigation to the server, which
// redirects to Google), the sign-up form of a new player and its completion, the player's identities and unlinking.
// Routes - src/api/oauth.py, rules - src/services/google_oauth.py. After a sign-in the server's callback sets the
// long-login cookie and returns to the page; the access token then comes from /auth/refresh like on every load.

import {API_BASE_URL} from '../config/api';
import {apiRequest} from './http';

/** The query parameters the server's callback returns to the site with. */
export const OAUTH_SIGNUP_PARAM = 'oauth_signup';
export const OAUTH_ERROR_PARAM = 'oauth_error';

export interface GoogleSignupInfo {
    /** A name suggested from the Google profile; empty - none fits the name rules. */
    username: string;
    email: string | null;
}

export interface SignInIdentity {
    provider: 'google';
    created_at: string | null;
}

export const oauthApi = {
    signupInfo: (token: string) => apiRequest<GoogleSignupInfo>(`/auth/oauth/google/signup/${encodeURIComponent(token)}`),
    completeSignup: (body: Record<string, unknown>) =>
        // credentials: the response sets the long-login cookie, as /auth/login does.
        apiRequest<{ access_token: string; next: string }>('/auth/oauth/google/signup', {
            method: 'POST', body: JSON.stringify(body), credentials: 'include',
        }),
    identities: () => apiRequest<{ identities: SignInIdentity[]; google: boolean }>('/auth/oauth/identities'),
    unlinkGoogle: () => apiRequest<void>('/auth/oauth/identities/google', {method: 'DELETE'}),
};

/** Where the "Continue with Google" button goes: the server's start, with the page to come back to. */
export function googleStartUrl(next: string): string {
    return `${API_BASE_URL}/api/v1/auth/oauth/google/start?next=${encodeURIComponent(next)}`;
}
