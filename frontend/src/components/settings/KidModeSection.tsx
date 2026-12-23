// --- FILE: frontend/src/components/settings/KidModeSection.tsx ---
// Kid mode in the settings (task 23.1; rules — src/services/kid_mode.py): what it turns off, and turning it on (the account
// password and an optional guardian code) or off (the guardian code when one is set, otherwise the password). The request is
// POST /account/kid-mode (services/account.ts); the shared flag (services/kidMode.ts) is updated at once so menus and
// chats follow. Rendered in Settings.tsx for a signed-in player. A forgotten guardian code (task 41.11): "Forgot the code?"
// sends a letter with a link to the guardian's address (POST /account/guardian-code/forgot; the guardian types an address
// only when the account has none); the link opens GuardianCodePage (EmailLinkPages.tsx). Next to the account password
// the form carries the account's name for the password manager (AccountNameField, task 41.21); a form that asks only for
// the guardian code has none, so nothing there looks like a sign-in.

import {useState} from 'react';
import {Baby} from 'lucide-react';
import {accountApi} from '../../services/account';
import {errorMessage} from '../../services/apiErrors';
import {setKidModeOn} from '../../services/kidMode';
import {renderUiMessage, useI18n} from '../../i18n';
import type {UiMessage} from '../../i18n';
import {buttonClasses} from '../ui/Button';
import {AccountNameField} from './AccountNameField';

/** Shortest guardian code the server accepts (kid_mode.GUARDIAN_CODE_MIN_LENGTH). */
const GUARDIAN_CODE_MIN = 4;
const GUARDIAN_CODE_MAX = 32;

interface KidModeSectionProps {
    sectionClass: string;
    headingClass: string;
    inputClass: string;
    /** State from the profile (GET /profile/me). */
    enabled: boolean;
    guardianCodeSet: boolean;
    /** The new state from the server, with the account's address (the first guardian code unlinks it). */
    onChange: (enabled: boolean, guardianCodeSet: boolean, email: string | null) => void;
    /** Whether the account has a confirmed e-mail (the guardian's on a child's account) - where the letter goes. */
    emailBound: boolean;
    /** The account's name, for the password manager next to the password field (task 41.21). */
    username: string | null;
}

/**
 * "Forgot the guardian code?": one button, then the note. The letter goes only to the guardian's bound address; without
 * one the note says so and there is nothing to send (task 39.21: a typed address let the child mail it to themselves).
 */
function ForgotGuardianCode({emailBound}: { emailBound: boolean }) {
    const {t} = useI18n();
    const [open, setOpen] = useState(false);
    const [sentTo, setSentTo] = useState<string | null>(null);
    const [error, setError] = useState<UiMessage | null>(null);
    const [busy, setBusy] = useState(false);

    const send = async (e: React.FormEvent) => {
        e.preventDefault();
        setError(null);
        setBusy(true);
        try {
            setSentTo((await accountApi.forgotGuardianCode()).email);
        } catch (err) {
            setError(errorMessage(err, 'settings.kidForgotFailed'));
        } finally {
            setBusy(false);
        }
    };

    if (!open) {
        return (
            <button type="button" onClick={() => setOpen(true)} data-testid="settings-kid-forgot"
                    className="self-start text-sm text-amber-400 hover:underline cursor-pointer mt-2">
                {t('settings.kidForgotCode')}
            </button>
        );
    }
    return (
        <form onSubmit={(e) => void send(e)} className="flex flex-col gap-2 max-w-sm mt-3" data-testid="settings-kid-forgot-form">
            <p className="text-sm text-boxwood/80" data-testid="settings-kid-forgot-note">
                {t(emailBound ? 'settings.kidForgotBound' : 'settings.kidForgotUnbound')}
            </p>
            {emailBound && (
                <button type="submit" disabled={busy || sentTo !== null} data-testid="settings-kid-forgot-send"
                        className={buttonClasses('primary', 'md', 'self-start')}>
                    {t('settings.kidForgotSend')}
                </button>
            )}
            {sentTo && <p className="text-sm text-emerald-300" role="status">{t('settings.kidForgotSent', {email: sentTo})}</p>}
            {error && <p className="text-sm text-red-300" role="alert">{renderUiMessage(error, t)}</p>}
        </form>
    );
}

/** The "Kid mode" section: a note, the current state and one form to turn it on or off. */
export function KidModeSection({sectionClass, headingClass, inputClass, enabled, guardianCodeSet, onChange, emailBound,
                                   username}: KidModeSectionProps) {
    const {t} = useI18n();
    const [password, setPassword] = useState('');
    const [guardianCode, setGuardianCode] = useState('');
    const [error, setError] = useState<UiMessage | null>(null);
    const [busy, setBusy] = useState(false);
    // Turning off with a guardian code needs only the code; everything else needs the account password.
    const needsCodeOnly = enabled && guardianCodeSet;
    const ready = needsCodeOnly ? guardianCode.length >= GUARDIAN_CODE_MIN : Boolean(password)
        && (guardianCode === '' || guardianCode.length >= GUARDIAN_CODE_MIN);

    const submit = async (e: React.FormEvent) => {
        e.preventDefault();
        setError(null);
        setBusy(true);
        try {
            const secret = needsCodeOnly ? {guardian_code: guardianCode}
                : {password, ...(!enabled && guardianCode ? {guardian_code: guardianCode} : {})};
            const state = await accountApi.setKidMode(!enabled, secret);
            setKidModeOn(state.kid_mode);
            onChange(state.kid_mode, state.kid_guardian_code, state.email);
            setPassword('');
            setGuardianCode('');
        } catch (err) {
            setError(errorMessage(err, 'settings.kidModeFailed'));
        } finally {
            setBusy(false);
        }
    };

    return (
        <section className={sectionClass} data-testid="settings-kid-mode">
            <h2 className={headingClass}><Baby size={18} className="text-amber-400"/> {t('settings.kidMode')}</h2>
            <p className="text-sm text-boxwood/80 mb-2 max-w-xl">{t('settings.kidModeNote')}</p>
            <p className="text-sm mb-3 font-bold" data-testid="settings-kid-mode-state">
                {t(enabled ? 'settings.kidModeOn' : 'settings.kidModeOff')}
            </p>
            <form onSubmit={(e) => void submit(e)} className="flex flex-col gap-2 max-w-sm">
                {!needsCodeOnly && (
                    <>
                        <AccountNameField username={username}/>
                        <input type="password" autoComplete="current-password" value={password}
                               onChange={(e) => setPassword(e.target.value)} className={inputClass}
                               placeholder={t('settings.currentPassword')} data-testid="settings-kid-password"/>
                    </>
                )}
                {(needsCodeOnly || !enabled) && (
                    <input type="password" autoComplete="off" value={guardianCode} maxLength={GUARDIAN_CODE_MAX}
                           onChange={(e) => setGuardianCode(e.target.value)} className={inputClass}
                           placeholder={t(needsCodeOnly ? 'settings.kidGuardianCodeNeeded' : 'settings.kidGuardianCodeOptional')}
                           data-testid="settings-kid-code"/>
                )}
                {!needsCodeOnly && !enabled && (
                    <p className="text-xs text-boxwood/65" data-testid="settings-kid-code-hint">{t('settings.kidGuardianCodeHint')}</p>
                )}
                <button type="submit" disabled={!ready || busy} data-testid="settings-kid-toggle"
                        className={buttonClasses('primary', 'md', 'self-start')}>
                    {t(enabled ? 'settings.kidModeDisable' : 'settings.kidModeEnable')}
                </button>
            </form>
            {error && <p className="text-sm text-red-300 mt-2" role="alert">{renderUiMessage(error, t)}</p>}
            {needsCodeOnly && !emailBound && (
                <p className="text-sm text-amber-300 mt-2" data-testid="settings-kid-link-email">{t('settings.kidLinkGuardianEmail')}</p>
            )}
            {needsCodeOnly && <ForgotGuardianCode emailBound={emailBound}/>}
        </section>
    );
}
