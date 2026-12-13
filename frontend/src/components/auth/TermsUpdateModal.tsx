// --- FILE: frontend/src/components/auth/TermsUpdateModal.tsx ---
// A new edition of the terms (task 36.4): GET /profile/me says consent_outdated when the player's consent mark is older
// than the current edition (src/services/legal.py). The window links the three documents (they open in a new tab) and
// records the answer with POST /account/accept-terms (services/account.ts). It has no close button: the old edition
// stays in force until the player answers, and a player who does not agree can delete the account in Settings -> My data
// (the link is in the window; App.tsx does not show the window on that page and on the documents themselves).

import {useRef, useState} from 'react';
import {Link} from 'react-router-dom';
import {ScrollText} from 'lucide-react';
import {renderUiMessage, useI18n} from '../../i18n';
import type {UiMessage} from '../../i18n';
import {useDialogFocus} from '../ui/useDialogFocus';
import {accountApi} from '../../services/account';
import {errorMessage} from '../../services/apiErrors';

interface Props {
    /** The edition the player accepts (YYYY-MM-DD, from /profile/me). */
    version: string;
    onAccepted: () => void;
}

export function TermsUpdateModal({version, onAccepted}: Props) {
    const {t} = useI18n();
    // Keyboard focus inside the dialog, back to the opener on close (task 48.8).
    const dialog = useRef<HTMLDivElement>(null);
    useDialogFocus(dialog, true);
    const [busy, setBusy] = useState(false);
    const [error, setError] = useState<UiMessage | null>(null);

    const accept = async () => {
        setBusy(true);
        setError(null);
        try {
            await accountApi.acceptTerms();
            onAccepted();
        } catch (err) {
            setError(errorMessage(err, 'terms.updateFailed'));
        } finally {
            setBusy(false);
        }
    };

    return (
        <div className="fixed inset-0 z-50 flex items-start sm:items-center justify-center bg-black/70 p-3 sm:p-4 overflow-y-auto" data-testid="terms-update">
            <div ref={dialog} role="dialog" aria-modal="true" aria-labelledby="terms-update-title"
                 className="w-full max-w-md my-auto rounded-lg border border-amber-900/60 bg-room-dark p-5 flex flex-col gap-3 shadow-heavy">
                <h2 id="terms-update-title" className="text-lg font-bold text-amber-200 flex items-center gap-2">
                    <ScrollText size={20} aria-hidden/> {t('terms.updateTitle')}
                </h2>
                <p className="text-boxwood/90">{t('terms.updateBody', {version})}</p>
                <ul className="list-disc pl-5 text-amber-100">
                    <li><a href="/terms" target="_blank" rel="noreferrer" className="underline">{t('auth.termsTermsLink')}</a></li>
                    <li><a href="/rules" target="_blank" rel="noreferrer" className="underline">{t('auth.termsRulesLink')}</a></li>
                    <li><a href="/privacy" target="_blank" rel="noreferrer" className="underline">{t('auth.termsPrivacyLink')}</a></li>
                </ul>
                {error && <p role="alert" className="text-red-300 text-sm">{renderUiMessage(error, t)}</p>}
                <button type="button" onClick={accept} disabled={busy} data-testid="terms-accept"
                        className="min-h-11 rounded bg-amber-600 px-4 py-2 font-bold text-black hover:bg-amber-500 disabled:opacity-60">
                    {t('terms.updateAccept')}
                </button>
                <p className="text-sm text-boxwood/75">
                    {t('terms.updateDecline')}{' '}
                    <Link to="/settings" className="underline">{t('terms.updateSettingsLink')}</Link>
                </p>
            </div>
        </div>
    );
}
