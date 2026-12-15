// --- FILE: frontend/src/services/account.ts ---
// Login, registration and the account: POST /api/v1/auth/login (OAuth2 form and the long-login refresh cookie),
// /auth/register, /auth/change-password (src/api/auth.py); email linking and unlinking, confirmation by link, password
// reset, data export, deletion, kid mode and re-acceptance of the terms — /api/v1/account/* (src/api/account.py), restoring an account waiting for
// deletion — /auth/restore; two-step sign-in — /auth/2fa (twoStepApi, task 35.13); the email address and profile flags —
// GET /profile/me. Used by AuthModal.tsx, Settings.tsx and EmailLinkPages.tsx. Request and errors — apiRequest (http.ts);
// every answer the client reads goes through apiChecked with its shape below (task 48.16);
// storing the token is the caller's job (authToken.setToken).

import type {Language, UiMessage} from '../i18n';
import {apiChecked, apiRequest} from './http';
import {arrayOf, isBoolean, isNumber, isString, nullable, shape} from './responseShape';
import type {Guard} from './responseShape';

/** The player's own profile data needed by the settings page. */
export interface OwnAccount {
    id?: number;
    blitz_rating?: number;
    username?: string;
    email: string | null;
    translation_helper?: boolean;
    /** Whether others see my status dot (task 44.1). */
    show_presence?: boolean;
    avatar?: string | null;
    /** Kid mode (task 23.1) and whether turning it off needs the guardian code. */
    kid_mode?: boolean;
    kid_guardian_code?: boolean;
}

/**
 * The fields of one's own profile the client reads, checked on arrival (task 48.16): each one, when present, has its type.
 * None is required here, so a field the server stops sending degrades to the client's default instead of an error.
 */
export const isOwnAccount: Guard<OwnAccount> = shape<OwnAccount>(
    {},
    {
        email: nullable(isString), id: isNumber, blitz_rating: isNumber, username: isString, translation_helper: isBoolean, show_presence: isBoolean,
        avatar: nullable(isString), kid_mode: isBoolean, kid_guardian_code: isBoolean,
    },
);

/** A signed-in device (task 36.12, GET /auth/sessions): browser and system codes, Unix-second dates, this one or not. */
export interface SignedInDevice {
    id: string;
    browser: string;
    system: string;
    signed_in_at: number;
    last_used_at: number;
    current: boolean;
}

/** A device of GET /auth/sessions, checked on arrival (task 48.16): its codes name a message key, its dates are numbers. */
const isSignedInDevice: Guard<SignedInDevice> = shape<SignedInDevice>({
    id: isString, browser: isString, system: isString, signed_in_at: isNumber, last_used_at: isNumber, current: isBoolean,
});

/** Who confirms an e-mail change: the account password, or the guardian code on a child's account (task 39.2). */
export type EmailSecret = { password: string } | { guardian_code: string };

/** Kid mode state after a change (POST /account/kid-mode). */
export interface KidModeState {
    kid_mode: boolean;
    kid_guardian_code: boolean;
    /** The account's address after the change: setting the first guardian code unlinks it (task 39.21). */
    email: string | null;
}

/** The kid mode answer, checked on arrival (task 48.16): the settings page sets all three fields from it. */
const isKidModeState: Guard<KidModeState> = shape<KidModeState>({
    kid_mode: isBoolean, kid_guardian_code: isBoolean, email: nullable(isString),
});

/** Strength answers at registration (task 17.8): the server derives the starting rating from them; everything is optional. */
export interface RegisterRequest {
    username: string;
    password: string;
    experience?: string;
    strength?: string;
    invite_code?: string;
    /** Consent to the community rules and privacy policy (task 23.1). */
    accept_terms: boolean;
    /** A player under 16 (task 23.1): only with a guardian's consent and code; the account starts in kid mode. */
    under_16?: boolean;
    guardian_consent?: boolean;
    guardian_code?: string;
    /** The Turnstile token of the sign-up's bot check (task 41.2), when the check is on. */
    captcha_token?: string;
}

/** Response of login and password change: the new access token. */
interface TokenResponse {
    access_token: string;
}

/**
 * The answers of the account requests, checked on arrival (task 48.16): only the fields the client reads are required, so
 * a field added by the server passes and a missing token or address is the «unexpected answer» message, not a token
 * stored as undefined or a page showing «undefined». Deletion and re-acceptance of the terms are not checked: the client
 * reads nothing from their answers, and refusing a step the server has already done would leave the page in between.
 */
const isTokenResponse: Guard<TokenResponse> = shape<TokenResponse>({access_token: isString});
const isRegistered = shape<{ blitz_rating: number }>({blitz_rating: isNumber});
const isEmailAnswer = shape<{ email: string }>({email: isString});
const isUsernameAnswer = shape<{ username: string }>({username: isString});
const isDeviceList = shape<{ sessions: SignedInDevice[] }>({sessions: arrayOf(isSignedInDevice)});

/** POST with a JSON body. */
const post = (body: unknown, init: RequestInit = {}): RequestInit => ({method: 'POST', body: JSON.stringify(body), ...init});

/** HTTP 429: login attempt limit exceeded. */
const TOO_MANY_REQUESTS = 429;

/**
 * The login form (OAuth2) to /auth/login or /auth/restore; returns the access token, the browser stores the refresh cookie.
 * otp - the two-step sign-in code (task 35.13), sent once the server has asked for it (two_factor_required).
 */
async function signInAt(path: '/auth/login' | '/auth/restore', username: string, password: string, otp?: string): Promise<string> {
    const form = new URLSearchParams({username, password, ...(otp ? {otp} : {})});
    const data = await apiChecked(path, isTokenResponse, {
        method: 'POST', body: form, credentials: 'include',
        headers: {'Content-Type': 'application/x-www-form-urlencoded'},
    },
        (status) => (status === TOO_MANY_REQUESTS ? 'auth.tooManyAttempts' : 'auth.wrongCredentials'));
    return data.access_token;
}

export const accountApi = {
    /**
     * Login by name and password. 429 without a server code — «too many attempts»; an account waiting for deletion —
     * the code account_deletion_pending (the caller offers restore).
     */
    login: (username: string, password: string, otp?: string) => signInAt('/auth/login', username, password, otp),
    /** Cancel a requested account deletion during the grace period and log in (task 23.1). */
    restore: (username: string, password: string, otp?: string) => signInAt('/auth/restore', username, password, otp),
    register: (request: RegisterRequest) =>
        apiChecked('/auth/register', isRegistered, post(request), 'auth.registrationFailed'),
    /** Changing the password revokes earlier sessions; returns a new token (and a new refresh cookie). */
    changePassword: async (currentPassword: string, newPassword: string): Promise<string> => {
        const data = await apiChecked('/auth/change-password', isTokenResponse,
            post({current_password: currentPassword, new_password: newPassword}, {credentials: 'include'}),
            'settings.passwordChangeFailed');
        return data.access_token;
    },
    me: () => apiChecked('/profile/me', isOwnAccount),
    /** Link an email (the message with a link arrives in the player's language) or unlink it: the password, or the
     *  guardian code on a child's account (task 39.2). */
    linkEmail: (email: string, secret: EmailSecret, language: Language) =>
        apiRequest<unknown>('/account/email', post({email, ...secret, language}), 'settings.emailFailed'),
    removeEmail: (secret: EmailSecret) => apiRequest<unknown>('/account/email/remove', post(secret), 'settings.emailFailed'),
    /** Confirm the email via the link from the message; returns the confirmed address. */
    verifyEmail: (token: string) =>
        apiChecked('/account/email/verify', isEmailAnswer, post({token}), 'serverErrors.email_link_invalid'),
    requestPasswordReset: (email: string, language: Language) =>
        apiRequest<unknown>('/account/password-reset', post({email, language}), 'auth.resetFailed'),
    confirmPasswordReset: (token: string, newPassword: string) =>
        apiRequest<unknown>('/account/password-reset/confirm', post({token, new_password: newPassword}),
            'serverErrors.email_link_invalid'),
    /** A forgotten guardian code (task 41.11): a letter to the guardian's address; email only when none is bound. */
    forgotGuardianCode: () =>
        apiChecked('/account/guardian-code/forgot', isEmailAnswer, post({}), 'settings.kidForgotFailed'),
    /** The guardian's link from the letter: a new code (no login needed). */
    confirmGuardianCode: (token: string, newCode: string) =>
        apiChecked('/account/guardian-code/confirm', isUsernameAnswer, post({token, new_code: newCode}),
            'serverErrors.email_link_invalid'),
    /** All of one's data as a single JSON (the right to export). */
    exportData: () => apiRequest<unknown>('/account/export', {}, 'settings.exportFailed'),
    /** Request deletion: the account closes at once and is erased after the grace period (the answer's delete_after, ISO,
     *  is not read: the page logs out at once). */
    /** Delete one's own account: the password, or on a child's account the guardian code instead (task 39.88). */
    deleteAccount: (secret: {password: string} | {guardian_code: string}) =>
        apiRequest<unknown>('/account/delete', post(secret), 'settings.deleteFailed'),
    /** Accept the current edition of the terms, rules and privacy summary (re-acceptance, task 36.4). */
    acceptTerms: () =>
        apiRequest<unknown>('/account/accept-terms', post({}), 'terms.updateFailed'),
    /** The signed-in devices; the cookie goes along, so the server can mark this one. */
    devices: () => apiChecked('/auth/sessions', isDeviceList, {credentials: 'include'}),
    /** Sign one device out. */
    signOutDevice: (id: string) =>
        apiRequest<unknown>(`/auth/sessions/${encodeURIComponent(id)}`, {method: 'DELETE'}, 'settings.devices.signOutFailed'),
    /** Kid mode on (password, optional guardian code) or off (the guardian code if one is set, otherwise the password). */
    setKidMode: (enabled: boolean, secret: { password?: string; guardian_code?: string }) =>
        apiChecked('/account/kid-mode', isKidModeState, post({enabled, ...secret}), 'settings.kidModeFailed'),
};

/** Two-step sign-in state (GET /auth/2fa): on or off, whether the moderator role requires it, recovery codes left. */
export interface TwoStepStatus {
    enabled: boolean;
    required: boolean;
    recovery_left: number;
}

/** The two-step answers, checked on arrival (task 48.16): a token or a recovery list missing is not stored as undefined. */
const isTwoStepStatus: Guard<TwoStepStatus> = shape<TwoStepStatus>({enabled: isBoolean, required: isBoolean, recovery_left: isNumber});
const isTwoStepSetup = shape<{ secret: string; otpauth_uri: string }>({secret: isString, otpauth_uri: isString});
const isTwoStepEnabled = shape<{ recovery_codes: string[]; access_token: string }>({
    recovery_codes: arrayOf(isString), access_token: isString,
});

/** Two-step sign-in (task 35.13, /api/v1/auth/2fa): a new secret, turning it on with a code, turning it off. */
export const twoStepApi = {
    status: () => apiChecked('/auth/2fa', isTwoStepStatus),
    /** The password is asked first (an account made with Google sets one before, task 39.8). */
    setup: (password: string) =>
        apiChecked('/auth/2fa/setup', isTwoStepSetup, post({password}), 'settings.twoStep.failed'),
    /** Turning it on revokes the earlier sessions: the answer carries a new access token (and sets a new refresh cookie). */
    enable: (code: string) =>
        apiChecked('/auth/2fa/enable', isTwoStepEnabled,
            post({code}, {credentials: 'include'}), 'settings.twoStep.failed'),
    disable: (password: string, code: string) =>
        apiRequest<unknown>('/auth/2fa/disable', post({password, code}), 'settings.twoStep.failed'),
};

/** Whether the sign-in refusal asks for the two-step code (the form then shows the code field). */
export function needsTwoStepCode(ui: UiMessage): boolean {
    return 'key' in ui && (ui.key === 'serverErrors.two_factor_required' || ui.key === 'serverErrors.two_factor_invalid');
}

/** Whether a sign-in refusal is «wrong name or password» (the server's code, or a bare 401): the form then offers
 *  registration, as a newcomer with no account yet gets exactly this refusal. */
export function isWrongCredentials(ui: UiMessage): boolean {
    return 'key' in ui && (ui.key === 'serverErrors.login_failed' || ui.key === 'auth.wrongCredentials');
}

/** Whether a refusal is «the account is waiting for deletion» (the login form then offers restore). */
export function isDeletionPending(ui: UiMessage): boolean {
    return 'key' in ui && ui.key === 'serverErrors.account_deletion_pending';
}
