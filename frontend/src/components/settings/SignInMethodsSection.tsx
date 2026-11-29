// Settings -> "Sign-in with Google" (task 23.4): whether this account signs in with Google, and unlinking it. Shown only
// where the Google sign-in is set up (the site config, services/beta.ts) - elsewhere it asks the server nothing. Unlinking needs a confirmed e-mail (the server answers oauth_last_method otherwise),
// so the player can still sign in by a password reset. Linking happens by signing in with Google: an account with the
// same confirmed e-mail is linked automatically. Data: services/oauth.ts.

import {useCallback, useEffect, useState} from 'react';
import {KeyRound} from 'lucide-react';
import {renderUiMessage, useI18n} from '../../i18n';
import type {UiMessage} from '../../i18n';
import {errorMessage} from '../../services/apiErrors';
import {useLoadedSiteConfig} from '../../services/beta';
import {oauthApi} from '../../services/oauth';

export function SignInMethodsSection({sectionClass, headingClass}: { sectionClass: string; headingClass: string }) {
    const {t} = useI18n();
    const {googleSignIn} = useLoadedSiteConfig();
    const [state, setState] = useState<{ google: boolean; linked: boolean } | null>(null);
    const [error, setError] = useState<UiMessage | null>(null);

    const load = useCallback(() => {
        if (!googleSignIn) return;
        oauthApi.identities().then((r) => setState({
            google: r?.google === true, linked: Array.isArray(r?.identities) && r.identities.some((i) => i.provider === 'google'),
        }), () => setState(null));
    }, [googleSignIn]);
    useEffect(load, [load]);

    if (!googleSignIn || !state || (!state.google && !state.linked)) return null;

    const unlink = async () => {
        setError(null);
        try {
            await oauthApi.unlinkGoogle();
            load();
        } catch (err) {
            setError(errorMessage(err, 'common.networkError'));
        }
    };

    return (
        <section className={sectionClass} data-testid="settings-signin">
            <h2 className={headingClass}><KeyRound size={18} className="text-amber-400"/> {t('auth.google.settingsTitle')}</h2>
            <p className="text-sm mb-3" data-testid="settings-signin-state">
                {t(state.linked ? 'auth.google.linked' : 'auth.google.notLinked')}
            </p>
            {error && <p role="alert" className="text-sm text-rose-300 mb-2">{renderUiMessage(error, t)}</p>}
            {state.linked && (
                <button type="button" onClick={() => void unlink()} data-testid="settings-signin-unlink"
                        className="px-3 py-1.5 rounded bg-black/40 border border-amber-800/60 hover:border-amber-500 text-sm">
                    {t('auth.google.unlink')}
                </button>
            )}
        </section>
    );
}
