// What every new account answers (task 23.1), shared by the password registration (AuthModal) and the Google sign-up
// (GoogleSignupModal, task 23.4): the age - 16 or older, or under 16 with a parent's or guardian's consent and a guardian
// code (the account starts in kid mode) - and the consent to the terms, the community rules and the privacy policy. The
// server checks the same (src/services/registration.py).

import {useI18n} from '../../i18n';

export type AgeAnswer = '' | 'adult' | 'under16';

export interface ConsentState {
    age: AgeAnswer;
    guardianConsent: boolean;
    guardianCode: string;
    acceptTerms: boolean;
}

export const EMPTY_CONSENT: ConsentState = {age: '', guardianConsent: false, guardianCode: '', acceptTerms: false};

/** The registration body fields of the answers (POST /auth/register, POST /auth/oauth/google/signup). */
export function consentBody(state: ConsentState): {
    accept_terms: boolean; under_16?: boolean; guardian_consent?: boolean; guardian_code?: string;
} {
    return {
        accept_terms: state.acceptTerms,
        ...(state.age === 'under16' ? {under_16: true, guardian_consent: state.guardianConsent, guardian_code: state.guardianCode} : {}),
    };
}

const FIELD = 'w-full px-3 py-2 bg-black/40 border border-amber-900/60 rounded text-amber-100 text-sm focus:outline-none focus:border-amber-600';

export function ConsentFields({value, onChange}: { value: ConsentState; onChange: (next: ConsentState) => void }) {
    const {t} = useI18n();
    const set = (patch: Partial<ConsentState>) => onChange({...value, ...patch});
    return (
        <>
            <fieldset className="flex flex-col gap-1 text-xs text-boxwood/85" data-testid="auth-age">
                <legend className="text-boxwood/80 mb-1">{t('auth.ageLabel')}</legend>
                {(['adult', 'under16'] as const).map((age) => (
                    <label key={age} className="flex items-start gap-2">
                        <input type="radio" name="auth-age" value={age} required checked={value.age === age}
                               onChange={() => set({age})} data-testid={'auth-age-' + age} className="mt-0.5"/>
                        {t(age === 'adult' ? 'auth.age16Plus' : 'auth.ageUnder16')}
                    </label>
                ))}
            </fieldset>
            {value.age === 'under16' && (
                <div className="flex flex-col gap-2 p-2 rounded border border-amber-800/50 bg-black/20" data-testid="auth-guardian">
                    <label className="flex items-start gap-2 text-xs text-boxwood/85">
                        <input type="checkbox" required checked={value.guardianConsent} data-testid="auth-guardian-consent"
                               onChange={(e) => set({guardianConsent: e.target.checked})} className="mt-0.5"/>
                        <span>{t('auth.guardianConsent')}</span>
                    </label>
                    <div>
                        <label htmlFor="auth-guardian-code" className="block text-xs text-boxwood/80 mb-1">{t('auth.guardianCode')}</label>
                        <input id="auth-guardian-code" type="password" autoComplete="off" required minLength={4} maxLength={32}
                               value={value.guardianCode} onChange={(e) => set({guardianCode: e.target.value})}
                               data-testid="auth-guardian-code" className={FIELD}/>
                        <p className="text-xs text-boxwood/65 mt-1">{t('auth.guardianCodeNote')}</p>
                    </div>
                </div>
            )}
            <label className="flex items-start gap-2 text-xs text-boxwood/85" htmlFor="auth-terms">
                <input id="auth-terms" type="checkbox" required checked={value.acceptTerms} data-testid="auth-terms"
                       onChange={(e) => set({acceptTerms: e.target.checked})} className="mt-0.5"/>
                <span>
                    {t('auth.acceptTermsLead')}{' '}
                    <a href="/terms" target="_blank" rel="noreferrer" className="underline">{t('auth.termsTermsLink')}</a>,{' '}
                    <a href="/rules" target="_blank" rel="noreferrer" className="underline">{t('auth.termsRulesLink')}</a>{' '}
                    {t('auth.termsAnd')}{' '}
                    <a href="/privacy" target="_blank" rel="noreferrer" className="underline">{t('auth.termsPrivacyLink')}</a>
                </span>
            </label>
        </>
    );
}
