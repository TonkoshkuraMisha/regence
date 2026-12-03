// --- FILE: frontend/src/components/clubs/ClubGuardianPage.tsx ---
// The guardian's link from the consent letter (task 36.2b), route /clubs/guardian?token=...: the page confirms the
// child's club membership at once (POST /clubs/guardian-confirm, no sign-in - the one-time link is the proof) and says
// which child joined which club, or why the link no longer works. Data: services/clubs.ts.

import {useEffect, useState} from 'react';
import {useSearchParams} from 'react-router-dom';
import {School} from 'lucide-react';
import {renderUiMessage, useI18n} from '../../i18n';
import type {UiMessage} from '../../i18n';
import {errorMessage} from '../../services/apiErrors';
import {clubsApi} from '../../services/clubs';
import {Page, PageHeader} from '../ui';

export function ClubGuardianPage() {
    const {t} = useI18n();
    const [params] = useSearchParams();
    const token = params.get('token') ?? '';
    const [done, setDone] = useState<{ club: string; username: string } | null>(null);
    const [error, setError] = useState<UiMessage | null>(null);

    useEffect(() => {
        clubsApi.guardianConfirm(token).then(setDone, (err) => setError(errorMessage(err, 'common.networkError')));
    }, [token]);

    return (
        <Page width="narrow" testId="club-guardian-page">
            <PageHeader icon={<School size={22}/>} title={t('clubs.guardianTitle')}/>
            {done && (
                <p role="status" className="text-emerald-200" data-testid="club-guardian-done">
                    {t('clubs.guardianDone', {username: done.username, club: done.club})}
                </p>
            )}
            {error && <p role="alert" className="text-rose-300" data-testid="club-guardian-error">{renderUiMessage(error, t)}</p>}
            {!done && !error && <p className="text-boxwood/80">{t('clubs.guardianChecking')}</p>}
        </Page>
    );
}
