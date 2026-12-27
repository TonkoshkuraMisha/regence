// Finishing a sign-up with a provider - Google (task 23.4) or Lichess (task 55.2): the server's callback sent a new
// player to /?oauth_signup=<token>&oauth_provider=<provider>. The window shows Google's e-mail (Lichess gives none), asks
// for a name (the provider's name is suggested), the age and the consent (ConsentFields) and an invite code while
// registration is closed - the same rules as a password registration - and signs the player in. Data: services/oauth.ts.

import {useEffect, useState} from 'react';
import type {FormEvent} from 'react';
import {UserPlus, X} from 'lucide-react';
import {renderUiMessage, useI18n} from '../../i18n';
import type {UiMessage} from '../../i18n';
import {errorMessage} from '../../services/apiErrors';
import {setToken} from '../../services/authToken';
import {oauthApi} from '../../services/oauth';
import type {SignInProvider} from '../../services/oauth';
import {ConsentFields, EMPTY_CONSENT, consentBody} from './ConsentFields';
import type {ConsentState} from './ConsentFields';

interface Props {
    token: string;
    /** Whose sign-up it is; Google when not given. */
    provider?: SignInProvider;
    inviteOnly: boolean;
    onDone: (accessToken: string, next: string) => void;
    onClose: () => void;
}

const FIELD = 'field w-full py-2';

export function GoogleSignupModal({token, provider = 'google', inviteOnly, onDone, onClose}: Props) {
    const {t} = useI18n();
    const [email, setEmail] = useState<string | null>(null);
    const [username, setUsername] = useState('');
    const [invite, setInvite] = useState('');
    const [consent, setConsent] = useState<ConsentState>(EMPTY_CONSENT);
    const [error, setError] = useState<UiMessage | null>(null);
    const [busy, setBusy] = useState(false);

    useEffect(() => {
        oauthApi.signupInfo(token, provider).then((info) => {
            setEmail(info.email);
            setUsername((current) => current || info.username);
        }, (err) => setError(errorMessage(err, 'common.networkError')));
    }, [token, provider]);

    const submit = async (event: FormEvent) => {
        event.preventDefault();
        setError(null);
        setBusy(true);
        try {
            const result = await oauthApi.completeSignup({
                token, username, ...consentBody(consent), ...(inviteOnly && invite.trim() ? {invite_code: invite.trim()} : {}),
            }, provider);
            setToken(result.access_token);
            onDone(result.access_token, result.next);
        } catch (err) {
            setError(errorMessage(err, 'common.networkError'));
        } finally {
            setBusy(false);
        }
    };

    return (
        <div className="fixed inset-0 z-50 flex items-start sm:items-center justify-center bg-black/70 p-3 sm:p-4 overflow-y-auto" data-testid="google-signup">
            <div className="relative w-full max-w-md my-auto bg-acacia rounded-lg border-2 border-amber-800 p-5 text-boxwood-light">
                <button type="button" onClick={onClose} aria-label={t('common.close')} className="absolute top-3 right-3 text-boxwood/70">
                    <X size={18}/>
                </button>
                <h2 className="text-xl font-bold text-amber-200 mb-1">{t('auth.google.signupTitle')}</h2>
                <p className="text-sm text-boxwood/80 mb-3">
                    {email ? t('auth.google.signupEmail', {email}) : t('auth.google.signupNoEmail')}
                </p>
                {provider === 'lichess' && (
                    // Task 55.3: the account turns on the daily import of the player's Lichess games.
                    <p className="text-xs text-boxwood/70 mb-3" data-testid="signup-import-note">{t('auth.lichess.importNote')}</p>
                )}
                {error && <p role="alert" className="text-sm text-rose-300 mb-3">{renderUiMessage(error, t)}</p>}
                <form onSubmit={(e) => void submit(e)} className="flex flex-col gap-4">
                    <div>
                        <label htmlFor="google-username" className="block text-xs text-boxwood/80 mb-1">{t('auth.username')}</label>
                        <input id="google-username" required minLength={3} maxLength={30} value={username}
                               onChange={(e) => setUsername(e.target.value)} data-testid="google-username" className={FIELD}/>
                    </div>
                    {inviteOnly && (
                        <div>
                            <label htmlFor="google-invite" className="block text-xs text-boxwood/80 mb-1">{t('auth.inviteCode')}</label>
                            <input id="google-invite" required value={invite} onChange={(e) => setInvite(e.target.value)} className={FIELD}/>
                        </div>
                    )}
                    <ConsentFields value={consent} onChange={setConsent}/>
                    <button type="submit" disabled={busy} data-testid="google-signup-submit"
                            className="flex items-center justify-center gap-2 py-2.5 bg-boxwood text-acacia-dark font-bold rounded disabled:opacity-50">
                        <UserPlus size={18}/>{t('auth.submitRegister')}
                    </button>
                </form>
            </div>
        </div>
    );
}
