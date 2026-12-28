// --- FILE: frontend/src/components/AuthModal.tsx ---
// Sign-in and registration window. Registration: a name and password (name rules are checked by the server, src/schemas/user.py), two
// optional questions about experience and strength, by which the server sets the starting rating, and an invitation code if registration is
// closed (the beta programme). The age is asked explicitly (task 23.1, the site is for 16+): a player under 16 is registered
// by a parent or guardian, who agrees on their behalf and sets a guardian code - the account starts in kid mode. An account
// waiting for deletion does not log in: the window offers to restore it (POST /auth/restore). Server refusals arrive as
// codes and are shown as text from the serverErrors catalog. After sign-in the access token is kept only in page memory
// (services/authToken.ts). The age and consent fields are shared with the Google sign-up (auth/ConsentFields.tsx); where
// the Google sign-in is set up (task 23.4), "Continue with Google" leads to the server's start (services/oauth.ts).
// Sign-in and registration are two tabs at the top (owner report 13.12.2026); switching keeps the typed name and password,
// and a sign-in refused as a wrong name or password offers registration with them.

import {useEffect, useMemo, useRef, useState, type MouseEvent} from 'react';
import {TurnstileWidget} from './auth/TurnstileWidget';
import {LogIn, UserPlus, X} from 'lucide-react';
import {accountApi, isDeletionPending, isWrongCredentials, needsTwoStepCode} from '../services/account';
import {errorMessage, serverErrorMessage} from '../services/apiErrors';
import {offerGuestPersonalityTransfer} from '../services/personalities';
import {EXPERIENCES, PROVISIONAL_GAMES, STRENGTH_BANDS} from '../services/onboarding';
import type {Experience, StrengthBand} from '../services/onboarding';
import {useI18n} from '../i18n';
import {useDialogFocus} from './ui/useDialogFocus';
import {renderUiMessage, uiMessage} from '../i18n';
import type {UiMessage} from '../i18n';
import {beforeSignIn, setToken} from '../services/authToken';
import {betaApi} from '../services/beta';
import {googleStartUrl, providerStartUrl} from '../services/oauth';
import {ConsentFields, EMPTY_CONSENT, consentBody} from './auth/ConsentFields';
import type {ConsentState} from './auth/ConsentFields';
import {pushFailure, quietFailure, showFailure} from '../services/failures';
import {SegmentedControl} from './ui/SegmentedControl';
import {buttonClasses} from './ui/Button';
import {useEscapeKey} from '../hooks/useEscapeKey';

/** The two tabs at the top of the window. */
type AuthTab = 'login' | 'register';

/** Message under the heading: an error (a server response by code or its own) or registration success. */
type Feedback = { tone: 'error' | 'success'; message: UiMessage };

interface AuthModalProps {
    onSuccess: (token: string) => void;
    /** Closing without signing in: the cross, a click on the backdrop or Esc. */
    onClose?: () => void;
    /** "Play the first game" after registration (task 17.8): the player's starting rating. */
    onFirstGame?: (rating: number) => void;
    /** For a beginner ("just starting"): a jump to the ABC (14.5). */
    onBasics?: () => void;
    /** Closed registration (task 24.4): an account cannot be created without an invitation code. */
    inviteOnly?: boolean;
    /** Code from an invitation link: the window opens straight on registration with the code already filled in. */
    inviteCode?: string;
    /** A message to show at once - the refusal the Google callback returned with (?oauth_error=). */
    notice?: UiMessage | null;
    /** The Google sign-in is set up on the site (task 23.4, the site config): show "Continue with Google". */
    googleSignIn?: boolean;
    /** The Lichess sign-in is switched on (task 55.2, the site config): show "Continue with Lichess". */
    lichessSignIn?: boolean;
    /** The Turnstile site key (task 41.2, the site config): registration shows the bot check and sends its token. */
    turnstileSiteKey?: string | null;
}

/**
 * Sign-in and registration window. Sign-in is POST /auth/login (an OAuth2 form), registration is POST /auth/register, password
 * reset is POST /account/password-reset; after registration a welcome is shown, and sign-in is done at once.
 */

/**
 * A provider button's plain click: a pending logout is settled first (beforeSignIn), or its retry would sign the new
 * session out once the provider sends the player back with the new cookie (task 39.212). Other clicks (a new tab) follow
 * the link as it is.
 */
function goToProvider(event: MouseEvent<HTMLAnchorElement>): void {
    if (event.button !== 0 || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
    event.preventDefault();
    const href = event.currentTarget.href;
    void beforeSignIn().finally(() => window.location.assign(href));
}

export default function AuthModal({onSuccess, onClose: onCloseProp, onFirstGame, onBasics, inviteOnly = false, inviteCode, notice, googleSignIn = false,
                                      lichessSignIn = false, turnstileSiteKey = null}: AuthModalProps) {
    const {t, tp, language} = useI18n();
    // Keyboard focus inside the dialog, back to the opener on close (task 48.8).
    const dialog = useRef<HTMLDivElement>(null);
    useDialogFocus(dialog, true);
    // The bot check's token (task 41.2): registration waits for it while the check is on.
    const [captcha, setCaptcha] = useState<string | null>(null);
    const [isLogin, setIsLogin] = useState(!inviteCode);
    const [invite, setInvite] = useState(inviteCode ?? '');
    // Age and consent to the rules and privacy policy (task 23.1): without them registration is not submitted.
    const [consent, setConsent] = useState<ConsentState>(EMPTY_CONSENT);
    // The login answered "waiting for deletion": the window offers to restore the account with the same password.
    const [canRestore, setCanRestore] = useState(false);
    // The code from the link is checked at once: it is better to learn about an invalid invitation before filling in the form.
    const [inviteValid, setInviteValid] = useState<boolean | null>(null);
    useEffect(() => {
        if (!inviteCode) return;
        let cancelled = false;
        betaApi.checkInvite(inviteCode).then((valid) => {
            if (!cancelled) setInviteValid(valid);
        }).catch(quietFailure('invite code check'));
        return () => {
            cancelled = true;
        };
    }, [inviteCode]);
    const showInvite = inviteOnly || Boolean(inviteCode);
    const [experience, setExperience] = useState<Experience | ''>('');
    const [strength, setStrength] = useState<StrengthBand | ''>('');
    // After registration the player is already signed in: a welcome window, closing the window is also sign-in.
    const [welcome, setWelcome] = useState<{ token: string; rating: number } | null>(null);
    // One identity while welcome and the props stay the same (task 44.10): the modal's own updates (typing) no longer
    // re-register the Esc listener below; a parent that passes new inline callbacks still renews it, harmlessly.
    const onClose = useMemo(() => (welcome ? () => onSuccess(welcome.token) : onCloseProp), [welcome, onSuccess, onCloseProp]);
    // "Forgot password?" (task 17.5): an email with a link to the linked e-mail.
    const [forgot, setForgot] = useState(false);
    const [email, setEmail] = useState('');
    const [username, setUsername] = useState('');
    const [password, setPassword] = useState('');
    // Two-step sign-in (task 35.13): the code field appears once the server asks for it (two_factor_required).
    const [otp, setOtp] = useState('');
    const [needsOtp, setNeedsOtp] = useState(false);
    const [feedback, setFeedback] = useState<Feedback | null>(notice ? {tone: 'error', message: notice} : null);
    const [loading, setLoading] = useState(false);
    // A sign-in was refused as a wrong name or password: most often a newcomer who has no account yet (owner report
    // 13.12.2026), so the refusal offers registration with what was typed.
    const [offerRegister, setOfferRegister] = useState(false);

    // Esc closes a window that can be closed (hooks/useEscapeKey.ts).
    useEscapeKey(() => onClose?.(), Boolean(onClose));

    const requestReset = async (e: React.FormEvent) => {
        e.preventDefault();
        setFeedback(null);
        setLoading(true);
        try {
            await accountApi.requestPasswordReset(email, language);
            setFeedback({tone: 'success', message: uiMessage('auth.resetSent')});
        } catch (err) {
            setFeedback({tone: 'error', message: errorMessage(err, 'common.noConnection')});
        } finally {
            setLoading(false);
        }
    };

    /** Sign-in by name and password from the form: the token is saved, guest opponents are offered for transfer. */
    const signIn = async (restore = false): Promise<string> => {
        // An OAuth2 form and the refresh cookie of a long sign-in (task 17.5); 429 says how long to wait, not "wrong password".
        const accessToken = await (restore ? accountApi.restore : accountApi.login)(username, password, needsOtp ? otp.trim() : undefined);
        setToken(accessToken);
        // Opponents built by a guest in this browser: offer to transfer them to the profile.
        offerGuestPersonalityTransfer(accessToken)
            .then((result) => {
                if (result?.skipped.length) {
                    const list = result.skipped
                        .map((s) => t('auth.importSkippedItem', {
                            name: s.name,
                            reason: renderUiMessage(
                                serverErrorMessage(s.reason, s.params) ?? {text: s.reason}, t,
                            ),
                        }))
                        .join('; ');
                    pushFailure({text: t('auth.importSkipped', {list})});
                }
            })
            .catch(showFailure('workshop.importFailed'));
        return accessToken;
    };

    const handleSubmit = async (e: React.FormEvent) => {
        e.preventDefault();
        setFeedback(null);
        setCanRestore(false);
        setOfferRegister(false);
        setLoading(true);

        try {
            if (isLogin) {
                onSuccess(await signIn());
            } else {
                // Registration; strength answers are optional (task 17.8): the server sets the starting rating from them.
                const created = await accountApi.register({
                    username, password, ...consentBody(consent),
                    ...(experience ? {experience} : {}),
                    ...(strength && experience !== 'new' ? {strength} : {}),
                    ...(showInvite && invite.trim() ? {invite_code: invite.trim()} : {}),
                    ...(captcha ? {captcha_token: captcha} : {}),
                });
                // Sign-in and a welcome with an offer of the first game at once.
                try {
                    setWelcome({token: await signIn(), rating: created.blitz_rating});
                } catch {
                    setIsLogin(true);
                    setFeedback({tone: 'success', message: uiMessage('auth.registered')});
                }
            }
        } catch (err) {
            const message = errorMessage(err, 'common.noConnection');
            setCanRestore(isLogin && isDeletionPending(message));
            if (isLogin && needsTwoStepCode(message)) setNeedsOtp(true);
            setOfferRegister(isLogin && isWrongCredentials(message));
            setFeedback({tone: 'error', message});
        } finally {
            setLoading(false);
        }
    };

    /** Switch between sign-in and registration (the tabs, the link below and the hint after a failed sign-in). The typed name
     *  and password stay: a newcomer who first tried to sign in goes on to registration without typing them again. */
    const switchMode = (toLogin: boolean) => {
        setIsLogin(toLogin);
        setNeedsOtp(false);
        setOtp('');
        setForgot(false);
        setFeedback(null);
        setCanRestore(false);
        setOfferRegister(false);
    };

    /** Restore an account waiting for deletion (task 23.1) with the name and password already typed, then sign in. */
    const restoreAccount = async () => {
        setLoading(true);
        try {
            onSuccess(await signIn(true));
        } catch (err) {
            setFeedback({tone: 'error', message: errorMessage(err, 'common.noConnection')});
        } finally {
            setLoading(false);
        }
    };

    return (
        <div
            className="fixed inset-0 bg-black/70 backdrop-blur-sm flex items-start sm:items-center justify-center z-50 p-3 sm:p-4 overflow-y-auto"
            onMouseDown={(e) => {
                // Only a click on the backdrop itself: a text selection in a field that ended
                // outside the window must not close it.
                if (e.target === e.currentTarget) onClose?.();
            }}
        >
            <div
                ref={dialog}
                role="dialog"
                aria-modal="true"
                aria-labelledby="auth-modal-title"
                className="relative bg-acacia border-2 border-amber-900/80 rounded-lg p-5 w-full max-w-md shadow-heavy text-boxwood-light font-serif my-auto">

                {onClose && (
                    <button
                        type="button"
                        onClick={onClose}
                        title={t('common.closeEsc')}
                        aria-label={t('common.close')}
                        className="absolute top-3 right-3 p-1 rounded text-boxwood/70 hover:text-amber-200 hover:bg-black/30 transition cursor-pointer"
                    >
                        <X size={18}/>
                    </button>
                )}

                {/* The mark sits beside the title, not above it: with the tabs below, the registration window must still fit a
                    1280x600 screen without a scroll (e2e/dialogs-fit.e2e.ts). */}
                <div className="flex items-center justify-center gap-3 mb-3">
                    <div aria-hidden="true"
                         className="w-9 h-9 shrink-0 rounded bg-boxwood flex items-center justify-center text-acacia-dark font-bold text-xl shadow-inner border border-amber-600/40">
                        ♞
                    </div>
                    <h2 id="auth-modal-title" className="text-2xl font-bold text-amber-200">
                        {welcome ? t('auth.welcomeTitle', {name: username})
                            : t(forgot ? 'auth.forgotTitle' : isLogin ? 'auth.loginTitle' : 'auth.registerTitle')}
                    </h2>
                </div>
                {!welcome && !forgot && (
                    // Sign-in and registration are two tabs at the top (owner report 13.12.2026): a newcomer used to type a
                    // name and password into the sign-in form, hit the attempt limit and only then find the link below.
                    <div className="mb-3">
                        <SegmentedControl<AuthTab> stretch label={t('auth.tabsLabel')} testIdPrefix="auth-tab"
                                                  value={isLogin ? 'login' : 'register'}
                                                  onChange={(tab) => switchMode(tab === 'login')}
                                                  options={[{id: 'login', label: t('auth.tabLogin')},
                                                            {id: 'register', label: t('auth.tabRegister')}]}/>
                    </div>
                )}
                {/* Sign-in and registration need no subtitle beside their tabs; the password reset still explains itself. */}
                {forgot && !welcome && <p className="text-xs text-center text-boxwood/70 mb-4">{t('auth.forgotNote')}</p>}

                {feedback && (
                    <div
                        role={feedback.tone === 'error' ? 'alert' : 'status'}
                        className={`p-3 mb-4 rounded text-xs text-center border ${feedback.tone === 'success' ? 'bg-emerald-950/60 border-emerald-600/50 text-emerald-200' : 'bg-red-950/80 border-red-800/50 text-red-200'}`}>
                        {renderUiMessage(feedback.message, t)}
                        {canRestore && (
                            <button type="button" onClick={() => void restoreAccount()} disabled={loading} data-testid="auth-restore"
                                    className={buttonClasses('primary', 'md', 'block mx-auto mt-2')}>
                                {t('auth.restoreAccount')}
                            </button>
                        )}
                        {offerRegister && !inviteOnly && (
                            <button type="button" onClick={() => switchMode(false)} data-testid="auth-offer-register"
                                    className={buttonClasses('primary', 'md', 'block mx-auto mt-2')}>
                                {t('auth.registerWithThese')}
                            </button>
                        )}
                    </div>
                )}

                {welcome ? (
                    <div className="flex flex-col gap-4 mt-4" data-testid="auth-welcome">
                        <p className="text-sm text-center text-boxwood-light">
                            {tp('auth.welcomeRating', PROVISIONAL_GAMES, {rating: welcome.rating})}
                        </p>
                        {experience === 'new' && onBasics && (
                            // Only learned the rules (17.8): ABC 14.5 first, a game optionally after it.
                            <>
                                <p className="text-sm text-center text-boxwood/85">{t('auth.basicsHint')}</p>
                                <button type="button" data-testid="auth-start-basics"
                                        onClick={() => {
                                            onSuccess(welcome.token);
                                            onBasics();
                                        }}
                                        className={buttonClasses('primary', 'lg')}>
                                    {t('auth.startBasics')}
                                </button>
                            </>
                        )}
                        <button type="button" data-testid="auth-first-game"
                                onClick={() => {
                                    onSuccess(welcome.token);
                                    onFirstGame?.(welcome.rating);
                                }}
                                className="py-2.5 bg-boxwood text-acacia-dark font-bold rounded hover:bg-boxwood-light transition shadow border border-amber-600/40">
                            {t('auth.playFirstGame')}
                        </button>
                        <button type="button" onClick={() => onSuccess(welcome.token)}
                                className="text-xs text-amber-400 hover:underline">
                            {t('auth.later')}
                        </button>
                    </div>
                ) : forgot ? (
                    <form onSubmit={(e) => void requestReset(e)} className="flex flex-col gap-4" data-testid="forgot-form">
                        <div>
                            <label htmlFor="auth-email" className="block text-xs text-boxwood/80 mb-1">{t('auth.email')}</label>
                            <input id="auth-email" type="email" autoComplete="email" required value={email}
                                   onChange={(e) => setEmail(e.target.value)}
                                   className="field w-full py-2"/>
                        </div>
                        <button type="submit" disabled={loading}
                                className="mt-2 py-2.5 bg-boxwood text-acacia-dark font-bold rounded hover:bg-boxwood-light transition shadow border border-amber-600/40 disabled:opacity-50">
                            {loading ? t('auth.loading') : t('auth.sendResetLink')}
                        </button>
                    </form>
                ) : (
                <form onSubmit={handleSubmit} className="flex flex-col gap-3">
                    <div>
                        <label htmlFor="auth-username" className="block text-xs text-boxwood/80 mb-1">{t('auth.username')}</label>
                        <input
                            id="auth-username"
                            autoComplete="username"
                            type="text"
                            required
                            value={username}
                            onChange={(e) => setUsername(e.target.value)}
                            className="field w-full py-2"
                            placeholder={t('auth.usernamePlaceholder')}
                        />
                    </div>

                    <div>
                        <label htmlFor="auth-password" className="block text-xs text-boxwood/80 mb-1">{t('auth.password')}</label>
                        <input
                            id="auth-password"
                            autoComplete={isLogin ? 'current-password' : 'new-password'}
                            type="password"
                            required
                            value={password}
                            onChange={(e) => setPassword(e.target.value)}
                            className="field w-full py-2"
                            placeholder="••••••••"
                        />
                    </div>

                    {isLogin && needsOtp && (
                        <div>
                            <label htmlFor="auth-otp" className="block text-xs text-boxwood/80 mb-1">{t('auth.twoStepCode')}</label>
                            <input id="auth-otp" type="text" inputMode="numeric" autoComplete="one-time-code" required autoFocus
                                   maxLength={32} value={otp} onChange={(e) => setOtp(e.target.value)} data-testid="auth-otp"
                                   className="field w-full py-2 font-mono"/>
                        </div>
                    )}

                    {!isLogin && showInvite && (
                        <div>
                            <label htmlFor="auth-invite" className="block text-xs text-boxwood/80 mb-1">{t('auth.inviteCode')}</label>
                            <input id="auth-invite" type="text" autoComplete="off" autoCapitalize="characters" spellCheck={false}
                                   required={inviteOnly} maxLength={32} value={invite} data-testid="auth-invite"
                                   onChange={(e) => {
                                       setInvite(e.target.value);
                                       setInviteValid(null);
                                   }}
                                   className="field w-full py-2 font-mono"/>
                            {inviteValid !== null && (
                                <p className={`text-xs mt-1 ${inviteValid ? 'text-emerald-300' : 'text-rose-300'}`} data-testid="auth-invite-status">
                                    {t(inviteValid ? 'auth.inviteValid' : 'auth.inviteNotValid')}
                                </p>
                            )}
                            {inviteOnly && <p className="text-xs text-boxwood/65 mt-1" data-testid="auth-invite-only">{t('auth.inviteOnlyNote')}</p>}
                        </div>
                    )}

                    {!isLogin && (
                        <>
                            {/* The two optional questions side by side: the registration window fits a 600 px high screen
                                without a scroll (owner's remark of 02.12). */}
                            <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                            <div>
                                <label htmlFor="auth-experience" className="block text-xs text-boxwood/80 mb-1">{t('auth.experienceLabel')}</label>
                                <select id="auth-experience" value={experience}
                                        onChange={(e) => setExperience(e.target.value as Experience | '')}
                                        className="field w-full py-2">
                                    <option value="">{t('auth.notAnswered')}</option>
                                    {EXPERIENCES.map((value) => <option key={value} value={value}>{t(`auth.experience.${value}`)}</option>)}
                                </select>
                            </div>
                            {experience !== 'new' && (
                                <div>
                                    <label htmlFor="auth-strength" className="block text-xs text-boxwood/80 mb-1">{t('auth.strengthLabel')}</label>
                                    <select id="auth-strength" value={strength}
                                            onChange={(e) => setStrength(e.target.value as StrengthBand | '')}
                                            className="field w-full py-2">
                                        <option value="">{t('auth.notAnswered')}</option>
                                        {STRENGTH_BANDS.map((value) => <option key={value} value={value}>{t(`auth.strength.${value}`)}</option>)}
                                    </select>
                                </div>
                            )}
                            </div>
                            <ConsentFields value={consent} onChange={setConsent}/>
                            {turnstileSiteKey && <TurnstileWidget siteKey={turnstileSiteKey} onToken={setCaptcha}/>}
                        </>
                    )}

                    <button
                        type="submit"
                        disabled={loading || (!isLogin && Boolean(turnstileSiteKey) && !captcha)}
                        className="mt-2 flex items-center justify-center gap-2 py-2.5 bg-boxwood text-acacia-dark font-bold rounded hover:bg-boxwood-light transition shadow border border-amber-600/40 disabled:opacity-50"
                    >
                        {isLogin ? <LogIn size={18}/> : <UserPlus size={18}/>}
                        {loading ? t('auth.loading') : t(isLogin ? 'auth.submitLogin' : 'auth.submitRegister')}
                    </button>
                </form>
                )}

                {!welcome && !forgot && googleSignIn && (
                    <a href={googleStartUrl(window.location.pathname + window.location.search)} data-testid="auth-google" onClick={goToProvider}
                       className="mt-3 flex items-center justify-center gap-2 py-2.5 rounded bg-white text-[#1f1f1f] font-sans font-medium text-sm border border-[#747775] hover:bg-[#f2f2f2]">
                        <svg aria-hidden="true" width="18" height="18" viewBox="0 0 48 48">
                            <path fill="#EA4335" d="M24 9.5c3.5 0 6.6 1.2 9.1 3.6l6.8-6.8C35.8 2.4 30.3 0 24 0 14.6 0 6.6 5.4 2.6 13.3l7.9 6.1C12.4 13.7 17.7 9.5 24 9.5z"/>
                            <path fill="#4285F4" d="M46.1 24.5c0-1.6-.1-3.1-.4-4.5H24v9h12.4c-.5 2.9-2.2 5.3-4.6 7l7.2 5.6c4.2-3.9 7.1-9.6 7.1-17.1z"/>
                            <path fill="#FBBC05" d="M10.5 28.6c-.5-1.4-.8-3-.8-4.6s.3-3.2.8-4.6l-7.9-6.1C1 16.6 0 20.2 0 24s1 7.4 2.6 10.7l7.9-6.1z"/>
                            <path fill="#34A853" d="M24 48c6.5 0 11.9-2.1 15.9-5.8l-7.2-5.6c-2 1.4-4.7 2.3-8.7 2.3-6.3 0-11.6-4.2-13.5-10l-7.9 6.1C6.6 42.6 14.6 48 24 48z"/>
                        </svg>
                        {t('auth.google.button')}
                    </a>
                )}

                {!welcome && !forgot && lichessSignIn && (
                    // A text button: no provider logo is drawn or copied here (task 55.1, content rules).
                    <a href={providerStartUrl('lichess', window.location.pathname + window.location.search)}
                       data-testid="auth-lichess" onClick={goToProvider}
                       className="mt-3 flex items-center justify-center gap-2 py-2.5 rounded bg-neutral-800 text-white font-sans font-medium text-sm border border-neutral-500 hover:bg-neutral-700">
                        {t('auth.lichess.button')}
                    </a>
                )}

                {!welcome && <div className="mt-4 text-center text-xs flex flex-col gap-2">
                    {isLogin && (
                        <button type="button" data-testid="auth-forgot"
                                onClick={() => {
                                    setForgot(!forgot);
                                    setFeedback(null);
                                }}
                                className="text-amber-400 hover:underline">
                            {t(forgot ? 'auth.backToLogin' : 'auth.forgotPassword')}
                        </button>
                    )}
                    <button
                        type="button"
                        onClick={() => switchMode(!isLogin)}
                        className="text-amber-400 hover:underline"
                    >
                        {t(isLogin ? 'auth.toRegister' : 'auth.toLogin')}
                    </button>
                </div>}

            </div>
        </div>
    );
}