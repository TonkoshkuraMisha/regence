// The invite link of a coaching club (task 25.3), route /clubs/join/:code: the club, its coach and how many students it
// has, a note that the coach will see the student's progress, and the join button. A guest is asked to sign in first
// (the page reloads the preview once a token appears). A child (kid mode) is not let in at once (task 36.2b): the page
// says a letter went to the guardian and that the request waits for the consent. A request that already waits (task
// 39.173): a child may send the guardian the letter again; with kid mode off the page offers the join button, and the
// player's own join brings the membership back at once. Data: services/clubs.ts.

import {useEffect, useState} from 'react';
import {useNavigate, useParams} from 'react-router-dom';
import {School} from 'lucide-react';
import {renderUiMessage, useI18n} from '../../i18n';
import type {UiMessage} from '../../i18n';
import {errorMessage} from '../../services/apiErrors';
import {getToken} from '../../services/authToken';
import {useKidMode} from '../../services/kidMode';
import {clubsApi, isPending} from '../../services/clubs';
import type {ClubPending, ClubPreview} from '../../services/clubs';
import {GuestNotice} from '../GuestNotice';
import {Button, ButtonLink, Page, PageHeader, Section} from '../ui';
import {coachName} from './coachName';

export function ClubJoinPage() {
    const {t, tp} = useI18n();
    const navigate = useNavigate();
    const {code = ''} = useParams();
    const signedIn = Boolean(getToken());
    const kidMode = useKidMode();
    const [club, setClub] = useState<ClubPreview | null>(null);
    const [error, setError] = useState<UiMessage | null>(null);
    const [pending, setPending] = useState<ClubPending | null>(null);

    useEffect(() => {
        if (!signedIn) return;
        clubsApi.preview(code).then(setClub, (err) => setError(errorMessage(err, 'common.networkError')));
    }, [code, signedIn]);

    const join = async () => {
        try {
            const joined = await clubsApi.join(code);
            if (isPending(joined)) setPending(joined);
            else navigate(`/clubs/${joined.id}`);
        } catch (err) {
            setError(errorMessage(err, 'common.networkError'));
        }
    };

    return (
        <Page width="narrow" testId="club-join-page">
            <PageHeader icon={<School size={22}/>} title={club?.name ?? t('clubs.invitation')}
                        description={club ? t('clubs.coachLine', {coach: coachName(club, t)}) : undefined}/>
            {!signedIn && <GuestNotice text="clubs.guestJoin"/>}
            {error && <p role="alert" className="text-rose-300 text-sm mb-3">{renderUiMessage(error, t)}</p>}
            {club && (
                <Section title={tp('clubs.studentsCount', club.students)}>
                    {club.about && <p className="text-sm text-boxwood-light whitespace-pre-line">{club.about}</p>}
                    {pending ? (
                        <p role="status" className="text-sm text-emerald-200" data-testid="club-guardian-sent">
                            {t('clubs.guardianSent', {email: pending.email, club: pending.club})}
                        </p>
                    ) : club.pending_guardian && kidMode ? (
                        <>
                            <p role="status" className="text-sm text-amber-200" data-testid="club-guardian-waiting">{t('clubs.guardianWaiting')}</p>
                            <Button className="self-start" onClick={() => void join()} data-testid="club-ask-again">
                                {t('clubs.askAgain')}
                            </Button>
                        </>
                    ) : club.joined ? (
                        <ButtonLink to={`/clubs/${club.id}`} variant="primary" className="self-start">{t('clubs.open')}</ButtonLink>
                    ) : (
                        <>
                            <p className="text-sm text-boxwood/80">{t('clubs.consent')}</p>
                            <Button variant="primary" className="self-start" onClick={() => void join()} data-testid="club-join-confirm">
                                {t('clubs.join')}
                            </Button>
                        </>
                    )}
                </Section>
            )}
        </Page>
    );
}
