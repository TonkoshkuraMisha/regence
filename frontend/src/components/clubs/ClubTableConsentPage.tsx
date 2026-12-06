// --- FILE: frontend/src/components/clubs/ClubTableConsentPage.tsx ---
// The guardian's link from the club-table letter (task 41.34), route /clubs/table-consent?token=...: the page says what
// the club's own website will show about the child and allows it only when the guardian presses "I agree" (POST
// /clubs/table-consent-confirm, no sign-in - the one-time link is the proof). Nothing is sent on opening, as on the
// membership consent page (ClubGuardianPage, task 39.16): a mail scanner must not consent in the guardian's place.

import {useState} from 'react';
import {useSearchParams} from 'react-router-dom';
import {School} from 'lucide-react';
import {renderUiMessage, useI18n} from '../../i18n';
import type {UiMessage} from '../../i18n';
import {errorMessage} from '../../services/apiErrors';
import {clubsApi} from '../../services/clubs';
import {Button, Page, PageHeader} from '../ui';

export function ClubTableConsentPage() {
    const {t} = useI18n();
    const [params] = useSearchParams();
    const token = params.get('token') ?? '';
    const [sending, setSending] = useState(false);
    const [done, setDone] = useState<{ club: string; username: string } | null>(null);
    const [error, setError] = useState<UiMessage | null>(null);

    const agree = () => {
        setSending(true);
        clubsApi.tableConsentConfirm(token)
            .then(setDone, (err) => setError(errorMessage(err, 'common.networkError')))
            .finally(() => setSending(false));
    };

    return (
        <Page width="narrow" testId="club-table-consent-page">
            <PageHeader icon={<School size={22}/>} title={t('clubs.table.consentTitle')}/>
            {done && (
                <p role="status" className="text-emerald-200" data-testid="club-table-consent-done">
                    {t('clubs.table.consentDone', {username: done.username, club: done.club})}
                </p>
            )}
            {error && <p role="alert" className="text-rose-300" data-testid="club-table-consent-error">{renderUiMessage(error, t)}</p>}
            {!done && !error && (
                <div className="flex flex-col gap-4">
                    <p className="text-boxwood-light">{t('clubs.table.consentAsk')}</p>
                    <p className="text-boxwood/80 text-sm">{t('clubs.table.consentDecline')}</p>
                    <Button variant="primary" onClick={agree} disabled={sending || !token} className="self-start"
                            data-testid="club-table-consent-agree">
                        {sending ? t('clubs.guardianChecking') : t('clubs.guardianAgree')}
                    </Button>
                </div>
            )}
        </Page>
    );
}
