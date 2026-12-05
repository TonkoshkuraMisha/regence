// --- FILE: frontend/src/components/clubs/ClubGuardianPage.tsx ---
// The guardian's link from the consent letter (task 36.2b), route /clubs/guardian?token=...: the page explains what the
// consent means and confirms the child's club membership only when the guardian presses "I agree" (POST
// /clubs/guardian-confirm, no sign-in - the one-time link is the proof), then says which child joined which club, or why
// the link no longer works. Nothing is sent on opening (cold audit 03.12.2026, task 39.16): a mail scanner or a link
// preview that runs scripts must not give consent in the guardian's place. Data: services/clubs.ts.

import {useState} from 'react';
import {useSearchParams} from 'react-router-dom';
import {School} from 'lucide-react';
import {renderUiMessage, useI18n} from '../../i18n';
import type {UiMessage} from '../../i18n';
import {errorMessage} from '../../services/apiErrors';
import {clubsApi} from '../../services/clubs';
import {Button, Page, PageHeader} from '../ui';

export function ClubGuardianPage() {
    const {t} = useI18n();
    const [params] = useSearchParams();
    const token = params.get('token') ?? '';
    const [sending, setSending] = useState(false);
    const [done, setDone] = useState<{ club: string; username: string } | null>(null);
    const [error, setError] = useState<UiMessage | null>(null);

    const agree = () => {
        setSending(true);
        clubsApi.guardianConfirm(token)
            .then(setDone, (err) => setError(errorMessage(err, 'common.networkError')))
            .finally(() => setSending(false));
    };

    return (
        <Page width="narrow" testId="club-guardian-page">
            <PageHeader icon={<School size={22}/>} title={t('clubs.guardianTitle')}/>
            {done && (
                <p role="status" className="text-emerald-200" data-testid="club-guardian-done">
                    {t('clubs.guardianDone', {username: done.username, club: done.club})}
                </p>
            )}
            {error && <p role="alert" className="text-rose-300" data-testid="club-guardian-error">{renderUiMessage(error, t)}</p>}
            {!done && !error && (
                <div className="flex flex-col gap-4">
                    <p className="text-boxwood-light">{t('clubs.guardianAsk')}</p>
                    <p className="text-boxwood/80 text-sm">{t('clubs.guardianDecline')}</p>
                    <Button variant="primary" onClick={agree} disabled={sending || !token} data-testid="club-guardian-agree"
                            className="self-start">
                        {sending ? t('clubs.guardianChecking') : t('clubs.guardianAgree')}
                    </Button>
                </div>
            )}
        </Page>
    );
}
