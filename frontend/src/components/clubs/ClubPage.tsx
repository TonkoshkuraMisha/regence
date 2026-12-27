// A coaching club page (task 25.3), route /clubs/:id. The coach sees the invite link (copy, replace the code), the
// homework form and list, the progress table of the students, the student list with a remove button and the club
// settings (rename, disband). A coach in kid mode (turned on after the club was opened) gets a short note instead of the
// homework form and of the name, description and listing fields (task 39.171): the server refuses those to a child
// (club_kid_mode); replacing the code, removing a student and disbanding stay. A student sees the homework with checks on
// what is done (their own course facts), the
// classmates (a child the server hid from this viewer as "Hidden player", task 39.91) and a leave button. Anyone else - a guest too - sees the public page of a listed club (task 26.2): the
// description, the coach, the number of students and the join button. Data: services/clubs.ts and
// services/courseProgress.ts.
// Each member the viewer may see carries the status dot (PresenceDot, task 44.1).

import {useCallback, useEffect, useState} from 'react';
import type {FormEvent} from 'react';
import {useNavigate, useParams} from 'react-router-dom';
import {Copy, RefreshCw, School, UserMinus} from 'lucide-react';
import {renderUiMessage, useI18n} from '../../i18n';
import type {UiMessage} from '../../i18n';
import {errorMessage} from '../../services/apiErrors';
import {clubsApi, inviteLink, isPending} from '../../services/clubs';
import type {AssignmentDraft, ClubPending, ClubProgress, ClubPublicView, ClubView} from '../../services/clubs';
import {getToken} from '../../services/authToken';
import {fetchCourseFacts} from '../../services/courseProgress';
import type {CourseFacts} from '../../services/courseProgress';
import {GuestNotice} from '../GuestNotice';
import {Button, Page, PageHeader, Section} from '../ui';
import {useKidMode} from '../../services/kidMode';
import {AssignmentForm} from './AssignmentForm';
import {HomeworkList} from './HomeworkList';
import {TextReportButton} from '../social/Civility';
import {ProgressTable} from './ProgressTable';
import {ClubTableSection} from './ClubTableSection';
import {PlayerNameLink} from '../PlayerNameLink';
import {PresenceDot} from '../PresenceDot';
import {confirmAction} from '../../services/confirm';
import {coachName} from './coachName';

const FIELD = 'field';

function ClubSettings({club, onSaved, onDisband}: {
    club: ClubView; onSaved: (name: string, about: string, listed: boolean) => void; onDisband: () => void;
}) {
    const {t} = useI18n();
    const kidMode = useKidMode();
    const [name, setName] = useState(club.name);
    const [about, setAbout] = useState(club.about);
    const [listed, setListed] = useState(club.listed);
    const save = (event: FormEvent) => {
        event.preventDefault();
        onSaved(name, about, listed);
    };
    const disband = <Button variant="danger" onClick={onDisband} data-testid="club-disband">{t('clubs.disband')}</Button>;
    if (kidMode) {
        return (
            <div className="flex flex-col gap-2 text-sm" data-testid="club-settings">
                <p className="text-sm text-boxwood/80" data-testid="club-settings-kid-mode">{t('clubs.kidSettingsNote')}</p>
                <div>{disband}</div>
            </div>
        );
    }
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
            <label className="flex items-start gap-2">
                <input type="checkbox" checked={listed} onChange={(e) => setListed(e.target.checked)} className="mt-1"
                       data-testid="club-listed"/>
                <span><span className="text-boxwood-light">{t('clubs.listed')}</span>
                    <span className="block text-boxwood/75">{t('clubs.listedHint')}</span></span>
            </label>
            <div className="flex flex-wrap gap-2">
                <Button type="submit">{t('clubs.save')}</Button>
                {disband}
            </div>
        </form>
    );
}

/** The public page of a listed club: the description, the coach, the students count and joining. */
function PublicClub({club, onJoin}: { club: ClubPublicView; onJoin: () => void }) {
    const {t, tp} = useI18n();
    return (
        <Section title={tp('clubs.studentsCount', club.students)} testId="club-public">
            {club.about && <p className="text-sm text-boxwood-light whitespace-pre-line">{club.about}</p>}
            {getToken() ? (
                <>
                    <p className="text-sm text-boxwood/80">{t('clubs.consent')}</p>
                    <Button variant="primary" className="self-start" onClick={onJoin} data-testid="club-join-listed">
                        {t('clubs.join')}
                    </Button>
                </>
            ) : <GuestNotice text="clubs.guestJoin"/>}
        </Section>
    );
}

export function ClubPage() {
    const {t} = useI18n();
    const kidMode = useKidMode();
    const navigate = useNavigate();
    const id = Number(useParams().id);
    const [club, setClub] = useState<ClubView | ClubPublicView | null>(null);
    // A child's join of a listed club waits for the guardian (task 36.2b): the letter went to this masked address.
    const [guardianSent, setGuardianSent] = useState<ClubPending | null>(null);
    const [progress, setProgress] = useState<ClubProgress | null>(null);
    const [facts, setFacts] = useState<CourseFacts | null>(null);
    const [copied, setCopied] = useState(false);
    const [error, setError] = useState<UiMessage | null>(null);

    const fail = (err: unknown) => setError(errorMessage(err, 'common.networkError'));

    const load = useCallback(async () => {
        try {
            const view = await clubsApi.get(id);
            setClub(view);
            if (view.public) return;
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
        if (!(await confirmAction(t('clubs.disbandConfirm')))) return;
        try {
            await clubsApi.disband(id);
            navigate('/clubs');
        } catch (err) {
            fail(err);
        }
    };

    if (!club) {
        return (
            <Page width="narrow" testId="club-page">
                {error ? <p role="alert" className="text-rose-300 text-sm">{renderUiMessage(error, t)}</p>
                    : <p className="text-sm text-boxwood/75">{t('clubs.loading')}</p>}
            </Page>
        );
    }

    if (club.public === true) {
        return (
            <Page width="narrow" testId="club-page">
                <PageHeader icon={<School size={22}/>} title={club.name} description={t('clubs.coachLine', {coach: coachName(club, t)})}/>
                {getToken() && <p className="-mt-2 mb-3 text-right"><TextReportButton subject={`club:${id}`}/></p>}
                {error && <p role="alert" className="text-rose-300 text-sm mb-3">{renderUiMessage(error, t)}</p>}
                {guardianSent && (
                    <p role="status" className="text-sm text-emerald-200 mb-3" data-testid="club-guardian-sent">
                        {t('clubs.guardianSent', {email: guardianSent.email, club: guardianSent.club})}
                    </p>
                )}
                <PublicClub club={club} onJoin={() => void act(async () => {
                    const answer = await clubsApi.joinListed(id);
                    if (isPending(answer)) setGuardianSent(answer);
                })}/>
            </Page>
        );
    }

    // Inside the club from here on: the coach's or a student's page.
    const view: ClubView = club;

    return (
        <Page width="wide" testId="club-page">
            <PageHeader icon={<School size={22}/>} title={view.name}
                        description={view.about || t('clubs.coachLine', {coach: coachName(view, t)})}/>
            {!view.is_coach && <p className="-mt-2 mb-3 text-right"><TextReportButton subject={`club:${id}`}/></p>}
            {error && <p role="alert" className="text-rose-300 text-sm mb-3">{renderUiMessage(error, t)}</p>}
            {view.is_coach && view.invite_code && (
                <Section title={t('clubs.invite')} aside={t('clubs.studentsOf', {count: view.students, max: view.max_students})}>
                    <p className="text-sm text-boxwood/80">{t('clubs.inviteHint')}</p>
                    <div className="flex flex-wrap items-center gap-2 text-sm">
                        <code className="px-2 py-1 rounded bg-black/40 text-amber-200" data-testid="club-invite-code">
                            {view.invite_code}
                        </code>
                        <Button size="sm" icon={<Copy size={13}/>} onClick={() => copy(inviteLink(view.invite_code!))}>
                            {t(copied ? 'clubs.copied' : 'clubs.copyLink')}
                        </Button>
                        <Button size="sm" variant="ghost" icon={<RefreshCw size={13}/>} data-testid="club-new-code"
                                onClick={() => void act(() => clubsApi.newCode(id))}>
                            {t('clubs.newCode')}
                        </Button>
                    </div>
                </Section>
            )}
            {view.is_coach && progress && (
                <Section title={t('clubs.progress')}>
                    <ProgressTable progress={progress} assignments={view.assignments}/>
                </Section>
            )}
            {view.is_coach && (
                <Section title={t('clubs.table.title')}>
                    <ClubTableSection clubId={id}/>
                </Section>
            )}
            {view.is_coach && (
                <Section title={t('clubs.newHomework')}>
                    {kidMode ? <p className="text-sm text-boxwood/80" data-testid="homework-kid-mode">{t('clubs.kidHomeworkNote')}</p>
                        : <AssignmentForm maxItems={view.max_items} onSubmit={assign}/>}
                </Section>
            )}
            <Section title={t('clubs.homework')}>
                <HomeworkList assignments={view.assignments} facts={view.is_coach ? null : facts}
                              onDelete={view.is_coach ? (aid) => void confirmAction(t('clubs.unassignConfirm'))
                                  .then((yes) => yes && act(() => clubsApi.unassign(id, aid))) : undefined}
                              canReport={!view.is_coach}/>
            </Section>
            <Section title={t('clubs.members')}>
                {view.members.length === 0 ? <p className="text-sm text-boxwood/75">{t('clubs.noStudents')}</p> : (
                    <ul className="flex flex-wrap gap-2 text-sm" data-testid="club-members">
                        {view.members.map((name, index) => (
                            <li key={name ?? `hidden-${index}`} className="flex items-center gap-1 rounded bg-black/30 px-2 py-1">
                                <PresenceDot username={name} shape="dot" className="mr-0.5"/>
                                <PlayerNameLink name={name} className="text-amber-200 hover:underline"/>
                                {view.is_coach && name && (
                                    <Button size="sm" variant="ghost" icon={<UserMinus size={13}/>}
                                            aria-label={t('clubs.removeStudent', {name})}
                                            onClick={() => void confirmAction(t('clubs.removeStudentConfirm', {name}))
                                                .then((yes) => yes && act(() => clubsApi.remove(id, name)))}/>
                                )}
                            </li>
                        ))}
                    </ul>
                )}
            </Section>
            {view.is_coach ? (
                <Section title={t('clubs.settings')}>
                    <ClubSettings club={view} onDisband={() => void disband()}
                                  onSaved={(name, about, listed) => void act(() => clubsApi.update(id, name, about, listed))}/>
                </Section>
            ) : (
                <Button variant="ghost" className="self-start" onClick={() => void leave()} data-testid="club-leave">
                    {t('clubs.leave')}
                </Button>
            )}
        </Page>
    );
}
