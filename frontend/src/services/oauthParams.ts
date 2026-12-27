// The callback's return to the site (task 55.2): the query parameters the server's OAuth callback sets, the providers and
// their brand names. Kept apart from services/oauth.ts on purpose: App.tsx reads these on every first load, while the
// OAuth client itself (its answers' guards, sign-up and linking) is needed only by the lazy sign-in and settings
// windows - the first-load size budget (frontend/scripts/check-bundle-size.mjs, task 36.6) has no room for it.

/** The query parameters the server's callback returns to the site with. */
export const OAUTH_SIGNUP_PARAM = 'oauth_signup';
export const OAUTH_ERROR_PARAM = 'oauth_error';
export const OAUTH_PROVIDER_PARAM = 'oauth_provider';
export const OAUTH_LINKED_PARAM = 'oauth_linked';

export type SignInProvider = 'google' | 'lichess';
/** The providers' names in texts ({provider}): brand names, the same in every language. */
export const PROVIDER_NAMES: Record<SignInProvider, string> = {google: 'Google', lichess: 'Lichess'};

/** The provider of a callback's return; an address from before task 55.2 carries none and was Google's. */
export function parseProvider(raw: string | null): SignInProvider {
    return raw === 'lichess' ? 'lichess' : 'google';
}
