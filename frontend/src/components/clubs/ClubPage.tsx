// A coaching club page (task 25.3), route /clubs/:id. The coach sees the invite link (copy, replace the code), the
// homework form and list, the progress table of the students, the student list with a remove button and the club
// settings (rename, disband). A student sees the homework with checks on what is done (their own course facts), the
// classmates and a leave button. Data: services/clubs.ts and services/courseProgress.ts.

import {useCallback, useEffect, useState} from 'react';
import type {FormEvent} from 'react';
import {Link, useNavigate, useParams} from 'react-router-dom';
import {ArrowLeft, Copy, RefreshCw, School, UserMinus} from 'lucide-react';
import {renderUiMessage, useI18n} from '../../i18n';
import type {UiMessage} from '../../i18n';
import {errorMessage} from '../../services/apiErrors';
import {clubsApi, inviteLink} from '../../services/clubs';
import type {AssignmentDraft, ClubProgress, ClubView} from '../../services/clubs';
import {fetchCourseFacts} from '../../services/courseProgress';
import type {CourseFacts} from '../../services/courseProgress';
import {Button, Page, PageHeader, Section} from '../ui';
import {AssignmentForm} from './AssignmentForm';
import {HomeworkList} from './HomeworkList';
import {ProgressTable} from './ProgressTable';

const FIELD = 'px-2 py-1.5 rounded bg-black/40 border border-amber-900/60 text-boxwood-light';

function ClubSettings({club, onSaved, onDisband}: {
    club: ClubView; onSaved: (name: string, about: string) => void; onDisband: () => void;
}) {
    const {t} = useI18n();
    const [name, setName] = useState(club.name);
    const [about, setAbout] = useState(club.about);
    const save = (event: FormEvent) => {
        event.preventDefault();
        onSaved(name, about);
    };
    return (
        <form onSubmit={save} className="flex flex-col gap-2 text-sm" data-testid="club-settings">
            <label className="flex flex-col gap-1">
                <span className="text-boxwood/80">{t('clubs.name')}</span>
                <input value={name} onChange={(e) => setName(e.target.value)} maxLength={40} required className={FIELD}/>
            </label>
            <label className="flex flex-col gap-1">
                <span className="text-boxwood/80">{t('clubs.about')}</span>
                <textarea value={about} onChange={(e) => setAbout(e.target.value)} maxLength={300} rows={2} className={FIELD}/>
            </label>
            <div className="flex flex-wrap gap-2">
                <Button type="submit">{t('clubs.save')}</Button>
                <Button variant="danger" onClick={onDisband} data-testid="club-disband">{t('clubs.disband')}</Button>
            </div>
        </form>
    );
}

export function ClubPage() {
    const {t} = useI18n();
    const navigate = useNavigate();
    const id = Number(useParams().id);
    const [club, setClub] = useState<ClubView | null>(null);
    const [progress, setProgress] = useState<ClubProgress | null>(null);
    const [facts, setFacts] = useState<CourseFacts | null>(null);
    const [copied, setCopied] = useState(false);
    const [error, setError] = useState<UiMessage | null>(null);

    const fail = (err: unknown) => setError(errorMessage(err, 'common.networkError'));

    const load = useCallback(async () => {
        try {
            const view = await clubsApi.get(id);
            setClub(view);
            if (view.is_coach) setProgress(await clubsApi.progress(id));
            else setFacts(await fetchCourseFacts());
        } catch (err) {
            setError(errorMessage(err, 'common.networkError'));
        }
    }, [id]);

    useEffect(() => {
        void load();
    }, [load]);

    const act = async (action: () => Promise<unknown>) => {
        setError(null);
        try {
            await action();
            await load();
        } catch (err) {
            fail(err);
        }
    };

    const assign = async (draft: AssignmentDraft) => {
        setError(null);
        try {
            await clubsApi.assign(id, draft);
            await load();
            return true;
        } catch (err) {
            fail(err);
            return false;
        }
    };

    const copy = (link: string) => {
        void navigator.clipboard?.writeText(link).then(() => setCopied(true), () => undefined);
    };

    const leave = async () => {
        try {
            await clubsApi.leave(id);
            navigate('/clubs');
        } catch (err) {
            fail(err);
        }
    };

    const disband = async () => {
        if (!window.confirm(t('clubs.disbandConfirm'))) return;
        try {
            await clubsApi.disband(id);
            navigate('/clubs');
        } catch (err) {
            fail(err);
        }
    };

    const back = (
        <Link to="/clubs" className="inline-flex items-center gap-1 text-sm text-amber-300 hover:underline">
            <ArrowLeft size={14}/>{t('clubs.back')}
        </Link>
    );

    if (!club) {
        return (
            <Page width="narrow" testId="club-page">
                {back}
                {error ? <p role="alert" className="text-rose-300 text-sm">{renderUiMessage(error, t)}</p>
                    : <p className="text-sm text-boxwood/75">{t('clubs.loading')}</p>}
            </Page>
        );
    }

    return (
        <Page width="wide" testId="club-page">
            {back}
            <PageHeader icon={<School size={22}/>} title={club.name}
                        description={club.about || t('clubs.coachLine', {coach: club.coach ?? '?'})}/>
            {error && <p role="alert" className="text-rose-300 text-sm mb-3">{renderUiMessage(error, t)}</p>}
            {club.is_coach && club.invite_code && (
                <Section title={t('clubs.invite')} aside={t('clubs.studentsOf', {count: club.students, max: club.max_students})}>
                    <p className="text-sm text-boxwood/80">{t('clubs.inviteHint')}</p>
                    <div className="flex flex-wrap items-center gap-2 text-sm">
                        <code className="px-2 py-1 rounded bg-black/40 tracking-widest text-amber-200" data-testid="club-invite-code">
                            {club.invite_code}
                        </code>
                        <Button size="sm" icon={<Copy size={13}/>} onClick={() => copy(inviteLink(club.invite_code!))}>
                            {t(copied ? 'clubs.copied' : 'clubs.copyLink')}
                        </Button>
                        <Button size="sm" variant="ghost" icon={<RefreshCw size={13}/>} data-testid="club-new-code"
                                onClick={() => void act(() => clubsApi.newCode(id))}>
                            {t('clubs.newCode')}
                        </Button>
                    </div>
                </Section>
            )}
            {club.is_coach && progress && (
                <Section title={t('clubs.progress')}>
                    <ProgressTable progress={progress} assignments={club.assignments}/>
                </Section>
            )}
            {club.is_coach && (
                <Section title={t('clubs.newHomework')}>
                    <AssignmentForm maxItems={club.max_items} onSubmit={assign}/>
                </Section>
            )}
            <Section title={t('clubs.homework')}>
                <HomeworkList assignments={club.assignments} facts={club.is_coach ? null : facts}
                              onDelete={club.is_coach ? (aid) => void act(() => clubsApi.unassign(id, aid)) : undefined}/>
            </Section>
            <Section title={t('clubs.members')}>
                {club.members.length === 0 ? <p className="text-sm text-boxwood/75">{t('clubs.noStudents')}</p> : (
                    <ul className="flex flex-wrap gap-2 text-sm" data-testid="club-members">
                        {club.members.map((name) => (
                            <li key={name} className="flex items-center gap-1 rounded bg-black/30 px-2 py-1">
                                <Link to={`/profile/${name}`} className="text-amber-200 hover:underline">{name}</Link>
                                {club.is_coach && (
                                    <Button size="sm" variant="ghost" icon={<UserMinus size={13}/>}
                                            aria-label={t('clubs.removeStudent', {name})}
                                            onClick={() => void act(() => clubsApi.remove(id, name))}/>
                                )}
                            </li>
                        ))}
                    </ul>
                )}
            </Section>
            {club.is_coach ? (
                <Section title={t('clubs.settings')}>
                    <ClubSettings club={club} onDisband={() => void disband()}
                                  onSaved={(name, about) => void act(() => clubsApi.update(id, name, about))}/>
                </Section>
            ) : (
                <Button variant="ghost" className="self-start" onClick={() => void leave()} data-testid="club-leave">
                    {t('clubs.leave')}
                </Button>
            )}
        </Page>
    );
}
