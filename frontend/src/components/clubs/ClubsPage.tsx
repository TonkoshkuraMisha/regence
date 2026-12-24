// Coaching clubs (task 25.3, owner decision 28.11.2026: free for everyone), route /clubs: the clubs the player studies
// in and leads as cards, the form to join with a coach's invite code and the form to open a club, and - for everyone,
// guests too - the catalogue of the clubs their coaches listed (task 26.2). A club opens on its own page (ClubPage).
// In kid mode the form to open a club is a short note instead (task 39.171): the server refuses a child opening one
// (club_kid_mode), and joining with a code stays.
// Data: services/clubs.ts; the club limit comes from the server.

import {useCallback, useEffect, useState} from 'react';
import type {FormEvent} from 'react';
import {useNavigate} from 'react-router-dom';
import {School} from 'lucide-react';
import {renderUiMessage, useI18n} from '../../i18n';
import type {UiMessage} from '../../i18n';
import {errorMessage} from '../../services/apiErrors';
import {getToken} from '../../services/authToken';
import {clubsApi} from '../../services/clubs';
import type {ClubCard, MyClubs} from '../../services/clubs';
import {GuestNotice} from '../GuestNotice';
import {Badge, Button, Card, CardGrid, EmptyState, Page, PageHeader, Section} from '../ui';
import {useKidMode} from '../../services/kidMode';
import {coachName} from './coachName';

const FIELD = 'field';

function ClubCards({clubs, empty}: { clubs: ClubCard[]; empty: string }) {
    const {t, tp} = useI18n();
    if (clubs.length === 0) return <EmptyState title={empty}/>;
    return (
        <CardGrid cols={2}>
            {clubs.map((club) => (
                <Card key={club.id} to={`/clubs/${club.id}`} testId={`club-card-${club.id}`} title={club.name}
                      description={club.about || t('clubs.coachLine', {coach: coachName(club, t)})}
                      badge={<Badge tone={club.is_coach ? 'accent' : 'neutral'}>
                          {tp('clubs.studentsCount', club.students)}
                      </Badge>}/>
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
