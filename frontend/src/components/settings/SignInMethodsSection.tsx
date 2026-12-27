// Settings -> sign-in with other providers - Google (task 23.4) and Lichess (task 55.2): whether this account signs in
// with each, linking Lichess and unlinking either. Shown only where a provider is set up (the site config,
// services/beta.ts) or already linked - elsewhere it asks the server nothing. Unlinking needs another way in: a confirmed
// e-mail (for a password reset) or the other provider - the server answers oauth_last_method otherwise. Google links by
// signing in with it (an account with the same confirmed e-mail is linked automatically); Lichess links from here, after
// the account password (the guardian code on a child's account) - a session alone never adds a way in, review of 55.2 -
// then the browser goes to Lichess and comes back to this page (?oauth_linked=lichess). Data: services/oauth.ts.

import {useCallback, useEffect, useState} from 'react';
import {KeyRound} from 'lucide-react';
import {renderUiMessage, useI18n} from '../../i18n';
import type {UiMessage} from '../../i18n';
import {errorMessage} from '../../services/apiErrors';
import {useLoadedSiteConfig} from '../../services/beta';
import type {EmailSecret} from '../../services/account';
import {oauthApi} from '../../services/oauth';
import type {SignInProvider} from '../../services/oauth';
import {buttonClasses} from '../ui/Button';
import {AccountNameField} from './AccountNameField';

interface ProviderState {
    /** Set up on this site. */
    enabled: boolean;
    linked: boolean;
}

type Identities = Record<SignInProvider, ProviderState>;

interface Props {
    sectionClass: string;
    headingClass: string;
    inputClass: string;
    /** A child's account: the guardian code, not the password, proves the owner. */
    guardianCodeSet: boolean;
    /** The account's name for the password manager next to the password field (task 41.21). */
    username: string | null;
}

export function SignInMethodsSection({sectionClass, headingClass, inputClass, guardianCodeSet, username}: Props) {
    const {t} = useI18n();
    const [proving, setProving] = useState(false);
    const [secret, setSecret] = useState('');
    const {googleSignIn, lichessSignIn} = useLoadedSiteConfig();
    const [state, setState] = useState<Identities | null>(null);
    const [error, setError] = useState<UiMessage | null>(null);
    const [busy, setBusy] = useState(false);

    const load = useCallback(() => {
        if (!googleSignIn && !lichessSignIn) return;
        oauthApi.identities().then((r) => {
            const linked = (provider: SignInProvider) => r.identities.some((i) => i.provider === provider);
            setState({
                google: {enabled: r.google, linked: linked('google')},
                lichess: {enabled: r.lichess === true, linked: linked('lichess')},
            });
        }, () => setState(null));
    }, [googleSignIn, lichessSignIn]);
    useEffect(load, [load]);

    if (!state) return null;
    const shown = (provider: SignInProvider) => state[provider].enabled || state[provider].linked;
    if (!shown('google') && !shown('lichess')) return null;

    const unlink = async (provider: SignInProvider) => {
        setError(null);
        try {
            await oauthApi.unlink(provider);
            load();
        } catch (err) {
            setError(errorMessage(err, 'common.networkError'));
        }
    };

    const linkLichess = async (event: React.FormEvent) => {
        event.preventDefault();
        setError(null);
        setBusy(true);
        const proof: EmailSecret = guardianCodeSet ? {guardian_code: secret} : {password: secret};
        try {
            const {url} = await oauthApi.linkLichess(window.location.pathname, proof);
            window.location.assign(url);
        } catch (err) {
            setError(errorMessage(err, 'common.networkError'));
            setBusy(false);
        }
    };

    return (
        <section className={sectionClass} data-testid="settings-signin">
            {error && <p role="alert" className="text-sm text-rose-300 mb-2">{renderUiMessage(error, t)}</p>}
            {shown('google') && (
                <div className="mb-4">
                    <h2 className={headingClass}><KeyRound size={18} className="text-amber-400"/> {t('auth.google.settingsTitle')}</h2>
                    <p className="text-sm mb-3" data-testid="settings-signin-state">
                        {t(state.google.linked ? 'auth.google.linked' : 'auth.google.notLinked')}
                    </p>
                    {state.google.linked && (
                        <button type="button" onClick={() => void unlink('google')} data-testid="settings-signin-unlink"
                                className={buttonClasses('secondary', 'md')}>
                            {t('auth.google.unlink')}
                        </button>
                    )}
                </div>
            )}
            {shown('lichess') && (
                <div>
                    <h2 className={headingClass}><KeyRound size={18} className="text-amber-400"/> {t('auth.lichess.settingsTitle')}</h2>
                    <p className="text-sm mb-3" data-testid="settings-lichess-state">
                        {t(state.lichess.linked ? 'auth.lichess.linked' : 'auth.lichess.notLinked')}
                    </p>
                    {state.lichess.linked ? (
                        <button type="button" onClick={() => void unlink('lichess')} data-testid="settings-lichess-unlink"
                                className={buttonClasses('secondary', 'md')}>
                            {t('auth.lichess.unlink')}
                        </button>
                    ) : state.lichess.enabled && (proving ? (
                        <form onSubmit={(e) => void linkLichess(e)} className="flex flex-col gap-2 max-w-sm">
                            <AccountNameField username={username}/>
                            <input type="password" autoComplete={guardianCodeSet ? 'off' : 'current-password'} value={secret}
                                   onChange={(e) => setSecret(e.target.value)} className={inputClass} required
                                   placeholder={t(guardianCodeSet ? 'settings.emailGuardianCode' : 'settings.currentPassword')}
                                   data-testid="settings-lichess-secret"/>
                            <button type="submit" disabled={busy || !secret} data-testid="settings-lichess-confirm"
                                    className={buttonClasses('primary', 'md')}>
                                {t('auth.lichess.link')}
                            </button>
                        </form>
                    ) : (
                        <button type="button" onClick={() => setProving(true)} data-testid="settings-lichess-link"
                                className={buttonClasses('secondary', 'md')}>
                            {t('auth.lichess.link')}
                        </button>
                    ))}
                </div>
            )}
        </section>
    );
}
