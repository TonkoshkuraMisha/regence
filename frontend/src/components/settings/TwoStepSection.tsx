// --- FILE: frontend/src/components/settings/TwoStepSection.tsx ---
// Settings -> "Two-step sign-in" (task 35.13): after the password, sign-in asks for a code from an authenticator app.
// Off: a button starts the setup - the server makes a secret, the player opens the otpauth:// link on the phone (or types
// the secret into the app) and confirms with a code; only a correct code turns it on, and the answer shows the recovery
// codes once (the server keeps only their hashes). On: how many recovery codes are left and turning it off with the
// password and a code. A moderator sees that the role requires it. Data: services/account.ts (twoStepApi, /auth/2fa).
// Turning it on revokes every earlier session (task 39.4): like a password change, the page drops its WebSocket first
// (the server closes it as "session revoked"; a refused code brings it back - withSessionsRevoked) and takes the new
// access token from the answer.
// Turning it on starts with the password (task 39.8): an account made with Google has none anyone knows and would lock
// itself out, so it sets one first through the e-mail reset. Each password row carries the account's name for the
// password manager (AccountNameField, task 41.21).

import {useCallback, useEffect, useState} from 'react';
import {KeyRound} from 'lucide-react';
import {renderUiMessage, useI18n} from '../../i18n';
import type {UiMessage} from '../../i18n';
import {twoStepApi} from '../../services/account';
import type {TwoStepStatus} from '../../services/account';
import {errorMessage} from '../../services/apiErrors';
import {quietFailure} from '../../services/failures';
import {getToken, setToken} from '../../services/authToken';
import {withSessionsRevoked} from '../../services/gameSocket';
import {AccountNameField} from './AccountNameField';

const INPUT = 'bg-black/40 border border-amber-900/60 rounded px-3 py-2 text-amber-100 text-sm focus:outline-none focus:border-amber-600';
const BUTTON = 'min-h-11 px-3 rounded border text-sm font-bold disabled:opacity-50';

export function TwoStepSection({sectionClass, headingClass, onTokenChange, username}: {
    sectionClass: string;
    headingClass: string;
    /** The account's name, for the password manager next to the password field (task 41.21). */
    username: string | null;
    /** The new access token after turning it on (the earlier sessions are revoked). */
    onTokenChange: (token: string) => void;
}) {
    const {t} = useI18n();
    const [state, setState] = useState<TwoStepStatus | null>(null);
    const [setup, setSetup] = useState<{ secret: string; otpauth_uri: string } | null>(null);
    const [recovery, setRecovery] = useState<string[] | null>(null);
    const [code, setCode] = useState('');
    const [password, setPassword] = useState('');
    const [busy, setBusy] = useState(false);
    const [error, setError] = useState<UiMessage | null>(null);

    const load = useCallback(() => {
        // Not the page's main data: a failed read leaves the section without buttons and is logged quietly.
        twoStepApi.status().then(setState).catch(quietFailure('two-step sign-in status'));
    }, []);
    useEffect(load, [load]);

    const run = (action: () => Promise<void>) => {
        setBusy(true);
        setError(null);
        action().catch((err) => setError(errorMessage(err, 'settings.twoStep.failed'))).finally(() => setBusy(false));
    };

    const begin = () => run(async () => {
        setSetup(await twoStepApi.setup(password));
        setPassword('');
    });
    const confirm = () => run(async () => {
        const result = await withSessionsRevoked(() => twoStepApi.enable(code), getToken());
        setToken(result.access_token);
        onTokenChange(result.access_token);
        setRecovery(result.recovery_codes);
        setSetup(null);
        setCode('');
        load();
    });
    const turnOff = () => run(async () => {
        await twoStepApi.disable(password, code);
        setPassword('');
        setCode('');
        setRecovery(null);
        load();
    });

    return (
        <section className={sectionClass} data-testid="two-step-section" id="two-step">
            <h2 className={headingClass}><KeyRound size={18} className="text-amber-400" aria-hidden/> {t('settings.twoStep.title')}</h2>
            <p className="text-sm text-boxwood/80">{t('settings.twoStep.intro')}</p>
            {state?.required && !state.enabled && (
                <p className="text-sm text-amber-300 font-bold" data-testid="two-step-required">{t('settings.twoStep.required')}</p>
            )}
            {error && <p role="alert" className="text-rose-300 text-sm">{renderUiMessage(error, t)}</p>}

            {recovery && (
                <div className="rounded border border-emerald-700/60 bg-emerald-950/40 p-3 flex flex-col gap-2" data-testid="two-step-recovery">
                    <p className="text-sm text-emerald-100 font-bold">{t('settings.twoStep.recoveryTitle')}</p>
                    <p className="text-xs text-emerald-100/85">{t('settings.twoStep.recoveryNote')}</p>
                    <ul className="grid grid-cols-2 gap-1 font-mono text-sm text-amber-100">
                        {recovery.map((c) => <li key={c}>{c}</li>)}
                    </ul>
                </div>
            )}

            {state && !state.enabled && !setup && (
                <div className="flex flex-col gap-2">
                    {/* The password first (task 39.8): an account made with Google sets one via "Forgot password". */}
                    <p className="text-xs text-boxwood/75">{t('settings.twoStep.passwordFirst')}</p>
                    <div className="flex flex-wrap gap-2">
                        <AccountNameField username={username}/>
                        <input type="password" value={password} onChange={(e) => setPassword(e.target.value)}
                               autoComplete="current-password" aria-label={t('settings.twoStep.passwordLabel')}
                               placeholder={t('settings.twoStep.passwordLabel')} className={`${INPUT} w-44`}
                               data-testid="two-step-begin-password"/>
                        <button type="button" onClick={begin} disabled={busy || !password} data-testid="two-step-begin"
                                className={`${BUTTON} border-amber-600 bg-amber-800 text-white hover:bg-amber-700`}>
                            {t('settings.twoStep.turnOn')}
                        </button>
                    </div>
                </div>
            )}

            {setup && (
                <div className="flex flex-col gap-2" data-testid="two-step-setup">
                    <p className="text-sm text-boxwood/85">{t('settings.twoStep.setupStep1')}</p>
                    <a href={setup.otpauth_uri} className="text-amber-300 underline text-sm self-start" data-testid="two-step-link">
                        {t('settings.twoStep.openInApp')}
                    </a>
                    <p className="text-xs text-boxwood/75">{t('settings.twoStep.secretLabel')}</p>
                    <code className="font-mono text-sm text-amber-100 break-all select-all bg-black/40 rounded px-2 py-1"
                          data-testid="two-step-secret">{setup.secret}</code>
                    <p className="text-sm text-boxwood/85">{t('settings.twoStep.setupStep2')}</p>
                    <div className="flex flex-wrap gap-2">
                        <input value={code} onChange={(e) => setCode(e.target.value)} inputMode="numeric" autoComplete="one-time-code"
                               aria-label={t('settings.twoStep.codeLabel')} placeholder="123456" maxLength={32}
                               className={`${INPUT} w-36`} data-testid="two-step-code"/>
                        <button type="button" onClick={confirm} disabled={busy || !code.trim()} data-testid="two-step-confirm"
                                className={`${BUTTON} border-emerald-600 bg-emerald-800 text-white hover:bg-emerald-700`}>
                            {t('settings.twoStep.confirm')}
                        </button>
                    </div>
                </div>
            )}

            {state?.enabled && (
                <div className="flex flex-col gap-2" data-testid="two-step-on">
                    <p className="text-sm text-emerald-300 font-bold">
                        {t('settings.twoStep.isOn', {left: state.recovery_left})}
                    </p>
                    <div className="flex flex-wrap gap-2">
                        <AccountNameField username={username}/>
                        <input type="password" value={password} onChange={(e) => setPassword(e.target.value)}
                               autoComplete="current-password" aria-label={t('settings.twoStep.passwordLabel')}
                               placeholder={t('settings.twoStep.passwordLabel')} className={`${INPUT} w-44`} data-testid="two-step-password"/>
                        <input value={code} onChange={(e) => setCode(e.target.value)} autoComplete="one-time-code" maxLength={32}
                               aria-label={t('settings.twoStep.codeOrRecovery')} placeholder={t('settings.twoStep.codeOrRecovery')}
                               className={`${INPUT} w-44`} data-testid="two-step-off-code"/>
                        <button type="button" onClick={turnOff} disabled={busy || !password || !code.trim()} data-testid="two-step-off"
                                className={`${BUTTON} border-rose-700/60 text-rose-200 hover:bg-rose-950/50`}>
                            {t('settings.twoStep.turnOff')}
                        </button>
                    </div>
                </div>
            )}
        </section>
    );
}
