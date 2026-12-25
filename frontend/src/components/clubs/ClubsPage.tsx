// Coaching clubs (task 25.3, owner decision 28.11.2026: free for everyone), route /clubs: the clubs the player studies
// in and leads as cards, the form to join with a coach's invite code and the form to open a club, and - for everyone,
// guests too - the catalogue of the clubs their coaches listed (task 26.2). A club opens on its own page (ClubPage).
// In kid mode the form to open a club is a short note instead (task 39.171): the server refuses a child opening one
// (club_kid_mode), and joining with a code stays. The clubs where the player's membership waits for the guardian have
// their own section (task 39.173): a child sends the guardian the letter again, a player whose kid mode is off comes
// back at once, and either may withdraw the request.
// Data: services/clubs.ts; the club limit comes from the server.

import {useCallback, useEffect, useState} from 'react';
import type {FormEvent, ReactNode} from 'react';
import {useNavigate} from 'react-router-dom';
import {School} from 'lucide-react';
import {renderUiMessage, useI18n} from '../../i18n';
import type {UiMessage} from '../../i18n';
import {errorMessage} from '../../services/apiErrors';
import {getToken} from '../../services/authToken';
import {clubsApi, isPending} from '../../services/clubs';
import type {ClubCard, ClubPending, MyClubs} from '../../services/clubs';
import {GuestNotice} from '../GuestNotice';
import {Badge, Button, Card, CardGrid, EmptyState, Page, PageHeader, Section} from '../ui';
import {useKidMode} from '../../services/kidMode';
import {coachName} from './coachName';

const FIELD = 'field';

/** Club cards. With actions (a membership that waits) a card is not a link: the club page opens once it is real. */
function ClubCards({clubs, empty, actions}: { clubs: ClubCard[]; empty?: string; actions?: (club: ClubCard) => ReactNode }) {
    const {t, tp} = useI18n();
    if (clubs.length === 0) return empty ? <EmptyState title={empty}/> : null;
    return (
        <CardGrid cols={2}>
            {clubs.map((club) => (
                <Card key={club.id} to={actions ? undefined : `/clubs/${club.id}`} testId={`club-card-${club.id}`}
                      title={club.name} description={club.about || t('clubs.coachLine', {coach: coachName(club, t)})}
                      badge={<Badge tone={club.is_coach ? 'accent' : 'neutral'}>
                          {tp('clubs.studentsCount', club.students)}
                      </Badge>}
                      footer={actions?.(club)}/>
            ))}
        </CardGrid>
    );
}

export function ClubsPage() {
    const {t} = useI18n();
    const navigate = useNavigate();
    const signedIn = Boolean(getToken());
    const kidMode = useKidMode();
    const [data, setData] = useState<MyClubs | null>(null);
    const [catalog, setCatalog] = useState<ClubCard[] | null>(null);
    const [code, setCode] = useState('');
    const [name, setName] = useState('');
    const [about, setAbout] = useState('');
    const [error, setError] = useState<UiMessage | null>(null);
    const [sent, setSent] = useState<ClubPending | null>(null);

    const load = useCallback(async () => {
        try {
            setData(await clubsApi.mine());
        } catch (err) {
            setError(errorMessage(err, 'common.networkError'));
        }
    }, []);

    useEffect(() => {
        if (signedIn) void load();
    }, [load, signedIn]);

    useEffect(() => {
        clubsApi.catalog().then((body) => setCatalog(body.clubs), () => setCatalog([]));
    }, [signedIn]);

    const join = (event: FormEvent) => {
        event.preventDefault();
        const clean = code.trim();
        if (clean) navigate(`/clubs/join/${encodeURIComponent(clean)}`);
    };

    const rejoin = async (id: number) => {
        setError(null);
        try {
            const answer = await clubsApi.rejoin(id);
            if (isPending(answer)) setSent(answer);
            else navigate(`/clubs/${answer.id}`);
        } catch (err) {
            setError(errorMessage(err, 'common.networkError'));
        }
    };

    const withdraw = async (id: number) => {
        setError(null);
        setSent(null);
        try {
            await clubsApi.leave(id);
            await load();
        } catch (err) {
            setError(errorMessage(err, 'common.networkError'));
        }
    };

    const waiting = data?.pending ?? [];
    const waitingActions = (club: ClubCard) => (
        <div className="flex flex-wrap gap-2">
            <Button size="sm" variant="primary" onClick={() => void rejoin(club.id)} data-testid={`club-rejoin-${club.id}`}>
                {t(kidMode ? 'clubs.askAgain' : 'clubs.comeBack')}
            </Button>
            <Button size="sm" variant="ghost" onClick={() => void withdraw(club.id)} data-testid={`club-withdraw-${club.id}`}>
                {t('clubs.withdraw')}
            </Button>
        </div>
    );

    const create = async (event: FormEvent) => {
        event.preventDefault();
        try {
            const club = await clubsApi.create(name, about);
            navigate(`/clubs/${club.id}`);
        } catch (err) {
            setError(errorMessage(err, 'common.networkError'));
        }
    };

    return (
        <Page width="narrow" testId="clubs-page">
            <PageHeader icon={<School size={22}/>} title={t('clubs.title')} description={t('clubs.intro')}/>
            {!signedIn && <GuestNotice text="clubs.guest"/>}
            {error && <p role="alert" className="text-rose-300 text-sm mb-3">{renderUiMessage(error, t)}</p>}
            {signedIn && (
                <>
                    <Section title={t('clubs.joined')}>
                        {data && <ClubCards clubs={data.joined} empty={t('clubs.noneJoined')}/>}
                        <form onSubmit={join} className="flex flex-wrap items-end gap-3 text-sm" data-testid="club-join-form">
                            <label className="flex flex-col gap-1">
                                <span className="text-boxwood/80">{t('clubs.code')}</span>
                                <input value={code} onChange={(e) => setCode(e.target.value)} maxLength={20}
                                       data-testid="club-code" className={`${FIELD}  `}/>
                            </label>
                            <Button type="submit" data-testid="club-join">{t('clubs.join')}</Button>
                        </form>
                    </Section>
                    {waiting.length > 0 && (
                        <Section title={t('clubs.waiting')} testId="clubs-waiting">
                            <p className="text-sm text-boxwood/80">{t(kidMode ? 'clubs.waitingKid' : 'clubs.waitingAdult')}</p>
                            {sent && (
                                <p role="status" className="text-sm text-emerald-200" data-testid="club-guardian-sent">
                                    {t('clubs.guardianSent', {email: sent.email, club: sent.club})}
                                </p>
                            )}
                            <ClubCards clubs={waiting} actions={waitingActions}/>
                        </Section>
                    )}
                    <Section title={t('clubs.coached')}
                             aside={data ? t('clubs.limit', {count: data.coached.length, max: data.max_clubs}) : undefined}>
                        {data && <ClubCards clubs={data.coached} empty={t('clubs.noneCoached')}/>}
                        {kidMode ? <p className="text-sm text-boxwood/80" data-testid="club-form-kid-mode">{t('clubs.kidCreateNote')}</p> : (
                        <form onSubmit={(e) => void create(e)} className="flex flex-col gap-2 text-sm" data-testid="club-form">
                            <label className="flex flex-col gap-1">
                                <span className="text-boxwood/80">{t('clubs.name')}</span>
                                <input value={name} onChange={(e) => setName(e.target.value)} maxLength={40} required
                                       data-testid="club-name" className={FIELD}/>
                            </label>
                            <label className="flex flex-col gap-1">
                                <span className="text-boxwood/80">{t('clubs.about')}</span>
                                <textarea value={about} onChange={(e) => setAbout(e.target.value)} maxLength={300} rows={2}
                                          data-testid="club-about" className={FIELD}/>
                            </label>
                            <Button type="submit" variant="primary" className="self-start" data-testid="club-create">
                                {t('clubs.create')}
                            </Button>
                        </form>
                        )}
                    </Section>
                </>
            )}
            <Section title={t('clubs.catalog')}>
                <p className="text-sm text-boxwood/80">{t('clubs.catalogIntro')}</p>
                {catalog && <ClubCards clubs={catalog} empty={t('clubs.catalogEmpty')}/>}
            </Section>
        </Page>
    );
}
