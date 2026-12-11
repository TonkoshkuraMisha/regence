// --- FILE: frontend/src/components/EmailLinkPages.tsx ---
// Pages of links from emails (task 17.5): e-mail confirmation (/verify-email?token=...) and a new password
// (/reset-password?token=...), and a new guardian code for a child's account (/guardian-code?token=..., task 41.11). The
// token goes to the server (POST /account/email/verify, /account/password-reset/confirm and /account/guardian-code/confirm,
// src/api/account.py); it is one-time and expiring. Routes are App.tsx.

import {useEffect, useRef, useState} from 'react';
import {Link, useSearchParams} from 'react-router-dom';
import {KeyRound, MailCheck, ShieldCheck} from 'lucide-react';
import {accountApi} from '../services/account';
import {errorMessage} from '../services/apiErrors';
import {renderUiMessage, useI18n} from '../i18n';
import type {UiMessage} from '../i18n';
import {clearToken} from '../services/authToken';
import {MIN_PASSWORD_LENGTH} from '../config/passwordRules';

/** The guardian code's length limits (src/services/kid_mode.py, GUARDIAN_CODE_MIN_LENGTH / _MAX_LENGTH). */
const GUARDIAN_CODE_MIN = 4;
const GUARDIAN_CODE_MAX = 32;

// Shared styling classes of the window and the input field on both pages.
const boxClass = 'w-full max-w-md bg-acacia-dark border border-amber-900/40 p-6 rounded shadow-heavy text-boxwood-light flex flex-col gap-3';
const inputClass = 'w-full px-3 py-2 rounded bg-black/40 border border-amber-900/60 text-boxwood-light text-sm outline-none focus:border-amber-500';

/**
 * The link's token, read once and then taken out of the address (task 43.15): it no longer stays in the browser history,
 * on a shared screen or in the page address of an error report. Other parameters of the address are kept.
 */
function useLinkToken(): string {
    const [params] = useSearchParams();
    const [token] = useState(() => params.get('token') ?? '');
    useEffect(() => {
        const query = new URLSearchParams(window.location.search);
        if (!query.has('token')) return;
        query.delete('token');
        const rest = query.toString();
        window.history.replaceState(window.history.state, '', `${window.location.pathname}${rest ? `?${rest}` : ''}`);
    }, []);
    return token;
}

/** E-mail confirmation: on opening, sends the token from the address once and shows the result. */
export function VerifyEmailPage() {
    const {t} = useI18n();
    const token = useLinkToken();
    const [state, setState] = useState<{ email?: string; error?: UiMessage } | null>(null);
    const sent = useRef(false);

    useEffect(() => {
        if (sent.current) return;  // in StrictMode the effect fires twice, and the link is one-time
        sent.current = true;
        void (async () => {
            try {
                setState({email: (await accountApi.verifyEmail(token)).email});
            } catch (err) {
                setState({error: errorMessage(err, 'serverErrors.email_link_invalid')});
            }
        })();
    }, [token]);

    return (
        <div className={boxClass} data-testid="verify-email-page">
            <h1 className="text-xl font-bold text-amber-200 flex items-center gap-2"><MailCheck size={20}/> {t('emailLinks.verifyTitle')}</h1>
            {!state && <p className="text-sm">{t('emailLinks.verifying')}</p>}
            {state?.email && <p className="text-sm text-emerald-300" role="status">{t('emailLinks.verified', {email: state.email})}</p>}
            {state?.error && <p className="text-sm text-red-300" role="alert">{renderUiMessage(state.error, t)}</p>}
            <Link to="/" className="text-amber-400 hover:underline text-sm">{t('emailLinks.toHome')}</Link>
        </div>
    );
}

/**
 * New password from an email link. After success the local token is cleared: the server revoked all previous sessions.
 */
export function ResetPasswordPage() {
    const {t} = useI18n();
    const token = useLinkToken();
    const [password, setPassword] = useState('');
    const [repeat, setRepeat] = useState('');
    const [error, setError] = useState<UiMessage | null>(null);
    const [done, setDone] = useState(false);
    const [saving, setSaving] = useState(false);

    const submit = async (e: React.FormEvent) => {
        e.preventDefault();
        if (password.length < MIN_PASSWORD_LENGTH) {
            setError({key: 'settings.passwordTooShort', params: {min: MIN_PASSWORD_LENGTH}});
            return;
        }
        if (password !== repeat) {
            setError({key: 'settings.passwordsDiffer'});
            return;
        }
        setError(null);
        setSaving(true);
        try {
            await accountApi.confirmPasswordReset(token, password);
            clearToken();
            setDone(true);
        } catch (err) {
            setError(errorMessage(err, 'serverErrors.email_link_invalid'));
        } finally {
            setSaving(false);
        }
    };

    return (
        <div className={boxClass} data-testid="reset-password-page">
            <h1 className="text-xl font-bold text-amber-200 flex items-center gap-2"><KeyRound size={20}/> {t('emailLinks.resetTitle')}</h1>
            {done ? (
                <p className="text-sm text-emerald-300" role="status">{t('emailLinks.resetDone')}</p>
            ) : (
                <form onSubmit={(e) => void submit(e)} className="flex flex-col gap-2">
                    <label className="text-xs text-boxwood/80" htmlFor="reset-new">{t('emailLinks.newPassword', {min: MIN_PASSWORD_LENGTH})}</label>
                    <input id="reset-new" type="password" autoComplete="new-password" value={password}
                           onChange={(e) => setPassword(e.target.value)} className={inputClass}/>
                    <label className="text-xs text-boxwood/80" htmlFor="reset-repeat">{t('emailLinks.repeatPassword')}</label>
                    <input id="reset-repeat" type="password" autoComplete="new-password" value={repeat}
                           onChange={(e) => setRepeat(e.target.value)} className={inputClass}/>
                    <button type="submit" disabled={saving || !password}
                            className="mt-1 px-4 py-2 rounded-md bg-amber-800 hover:bg-amber-700 text-white text-sm font-bold disabled:opacity-40 cursor-pointer">
                        {t('emailLinks.save')}
                    </button>
                </form>
            )}
            {error && <p className="text-sm text-red-300" role="alert">{renderUiMessage(error, t)}</p>}
            <Link to="/" className="text-amber-400 hover:underline text-sm">{t('emailLinks.toHome')}</Link>
        </div>
    );
}

/**
 * A new guardian code from the guardian's letter. No login: the guardian may open it on their own device. The page sends
 * nothing until the button is pressed (mail scanners open links). Kid mode stays on; the child's sessions are untouched.
 */
export function GuardianCodePage() {
    const {t} = useI18n();
    const token = useLinkToken();
    const [code, setCode] = useState('');
    const [repeat, setRepeat] = useState('');
    const [error, setError] = useState<UiMessage | null>(null);
    const [username, setUsername] = useState<string | null>(null);
    const [saving, setSaving] = useState(false);

    const submit = async (e: React.FormEvent) => {
        e.preventDefault();
        if (code !== repeat) {
            setError({key: 'emailLinks.guardianCodesDiffer'});
            return;
        }
        setError(null);
        setSaving(true);
        try {
            setUsername((await accountApi.confirmGuardianCode(token, code)).username);
        } catch (err) {
            setError(errorMessage(err, 'serverErrors.email_link_invalid'));
        } finally {
            setSaving(false);
        }
    };

    return (
        <div className={boxClass} data-testid="guardian-code-page">
            <h1 className="text-xl font-bold text-amber-200 flex items-center gap-2"><ShieldCheck size={20}/> {t('emailLinks.guardianTitle')}</h1>
            {username ? (
                <p className="text-sm text-emerald-300" role="status">{t('emailLinks.guardianDone', {username})}</p>
            ) : (
                <form onSubmit={(e) => void submit(e)} className="flex flex-col gap-2">
                    <label className="text-xs text-boxwood/80" htmlFor="guardian-new">
                        {t('emailLinks.guardianNewCode', {min: GUARDIAN_CODE_MIN, max: GUARDIAN_CODE_MAX})}
                    </label>
                    <input id="guardian-new" type="password" autoComplete="off" value={code} maxLength={GUARDIAN_CODE_MAX}
                           onChange={(e) => setCode(e.target.value)} className={inputClass}/>
                    <label className="text-xs text-boxwood/80" htmlFor="guardian-repeat">{t('emailLinks.guardianRepeat')}</label>
                    <input id="guardian-repeat" type="password" autoComplete="off" value={repeat} maxLength={GUARDIAN_CODE_MAX}
                           onChange={(e) => setRepeat(e.target.value)} className={inputClass}/>
                    <button type="submit" disabled={saving || code.length < GUARDIAN_CODE_MIN}
                            className="mt-1 px-4 py-2 rounded-md bg-amber-800 hover:bg-amber-700 text-white text-sm font-bold disabled:opacity-40 cursor-pointer">
                        {t('emailLinks.guardianSave')}
                    </button>
                </form>
            )}
            {error && <p className="text-sm text-red-300" role="alert">{renderUiMessage(error, t)}</p>}
            <Link to="/" className="text-amber-400 hover:underline text-sm">{t('emailLinks.toHome')}</Link>
        </div>
    );
}
