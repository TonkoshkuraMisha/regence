// --- FILE: frontend/src/components/trainers/MatingTechnique.tsx ---
// The mating-technique trainer (task 48.26, owner request 19.12.2026): /train/mating lists the endgame classes by
// section (content/matingTechnique.ts) - basic mates, the queen and the rook against pieces, wins longer than 50 moves,
// holding a draw; /train/mating/:classId plays one of them. Each class is a position card (owner request of 24.12.2026,
// task 48.31): one of its setups as the preview - a fresh pick of its pool, not among the player's latest ones, chosen
// once per visit of the list - with its task, and a link that opens that very setup (the "setup" URL parameter, the
// number the class page shows). A class page opened without it, and each "New setup", gives another position of the
// pool (pickPosition, the latest ones remembered in the browser). The game is EndgamePlay against the endgame
// tablebases with the computer level the player picks (club until one is picked) and the 50-move rule left out: its
// counter is shown, and a note where a game could be claimed drawn, so the wins longer than 50 moves can be played to
// the end. A solved class is the lesson "endgame-mating-<class>" (progressId), like the Learn trainer's exercises; each
// section's bar counts its solved classes. The list is a menu page (Trainers, navGroups.ts); a class page goes back to
// it through the shared back link (BackLink in the board's left column, as the main board hides the bar).
// Layout: the exercise is played on the main board (EndgamePlay, board/MainBoardLayout.tsx, task 48.40).

import {useEffect, useState} from 'react';
import {Link, useParams, useSearchParams} from 'react-router-dom';
import {ArrowLeft, Check, Shuffle} from 'lucide-react';
import {useI18n} from '../../i18n';
import {getToken} from '../../services/authToken';
import {fetchLessonProgress, saveLessonProgress} from '../../services/lessonProgress';
import {readStored, writeStored} from '../../services/storage';
import {showFailure} from '../../services/failures';
import {EndgamePlay, progressId, taskText} from '../learn/EndgameTrainer';
import {exerciseOf, MATING_CLASS_NAMES, MATING_CLASSES, MATING_GROUPS, pickPosition, remember} from '../../content/matingTechnique';
import type {MatingClass} from '../../content/matingTechnique';
import {Badge, buttonClasses, CardGrid, Glyph, Page, PageHeader, PositionCard, ProgressBar, Section} from '../ui';
import {BackLink} from '../nav/BackBar';

/** Where the trainer remembers the chosen computer level. */
const LEVEL_KEY = 'regence.mating.level';
/** Where the latest positions of a class are remembered (a JSON list of pool indexes). */
const recentKey = (cls: MatingClass) => `regence.mating.recent.${cls.id}`;
/** The URL parameter that names the setup a class page opens with: its number as the page shows it (1 is the first). */
const SETUP_PARAM = 'setup';
/** A whole number written in digits only: "1e1", "1.5" or " 2" name no setup. */
const SETUP_NUMBER = /^\d+$/;

/** The progress lesson of a class: "endgame-mating-<class>". */
export function classProgressId(cls: MatingClass): string {
    return progressId(`mating_${cls.id}`);
}

/** The class's latest positions from the browser; an unreadable record is no history. */
function readRecent(cls: MatingClass): number[] {
    try {
        const saved: unknown = JSON.parse(readStored(recentKey(cls)) ?? '[]');
        return Array.isArray(saved) ? saved.filter((value): value is number => Number.isInteger(value)) : [];
    } catch {
        return [];   // a damaged record: start the history again
    }
}

/** The setup the address asks for, as a pool index; anything but a setup number of the class is no request. */
export function requestedSetup(cls: MatingClass, raw: string | null): number | null {
    if (raw === null || !SETUP_NUMBER.test(raw)) return null;
    const number = Number(raw);
    return number >= 1 && number <= cls.positions.length ? number - 1 : null;
}

/** Deals the class's next position - the one the address asks for, else a fresh pick - and remembers it. */
function nextPosition(cls: MatingClass, requested: number | null = null): number {
    const recent = readRecent(cls);
    const index = requested ?? pickPosition(cls, recent);
    writeStored(recentKey(cls), JSON.stringify(remember(recent, index)));
    return index;
}

/**
 * A class's card: one of its setups as the preview (a fresh pick, chosen once while the list is shown), the setup's
 * number and task, "Completed" once the class is solved, and a link that opens this very setup.
 */
function ClassCard({cls, done}: { cls: MatingClass; done: boolean }) {
    const {t, language} = useI18n();
    const [setup] = useState(() => pickPosition(cls, readRecent(cls)));
    const exercise = exerciseOf(cls, setup);
    return (
        <PositionCard fen={exercise.fen} orientation={cls.side} to={`/train/mating/${cls.id}?${SETUP_PARAM}=${setup + 1}`}
                      testId={`mating-${cls.id}`} title={MATING_CLASS_NAMES[cls.id][language]}
                      caption={t('mating.setup', {n: setup + 1, total: cls.positions.length})} description={taskText(t, exercise)}
                      badge={done ? <Badge tone="success" icon={<Check size={12}/>}>{t('learn.completed')}</Badge> : undefined}
                      action={t(done ? 'learn.review' : 'learn.start')}/>
    );
}

/** The section list: every class as a card, by section, each section with a bar of its solved classes (signed-in players). */
export function MatingTechniquePage() {
    const {t} = useI18n();
    const [done, setDone] = useState<Set<string>>(new Set());
    useEffect(() => {
        const token = getToken();
        if (!token) return;
        fetchLessonProgress(token)
            .then((items) => setDone(new Set(items.filter((p) => p.completed).map((p) => p.lesson_id))))
            .catch(showFailure('learn.progressNotLoaded'));
    }, []);
    return (
        <Page testId="mating-page">
            <Link to="/train" className="text-sm text-amber-400 hover:underline flex items-center gap-1 self-start"><ArrowLeft size={14}/> {t('trainers.title')}</Link>
            <PageHeader title={t('mating.title')} icon={<Glyph name="finish" size={28}/>} description={t('mating.intro')}/>
            {MATING_GROUPS.map((group) => {
                const classes = MATING_CLASSES.filter((cls) => cls.group === group);
                const solved = classes.filter((cls) => done.has(classProgressId(cls))).length;
                return (
                    <Section key={group} title={t(`mating.groups.${group}`)} testId={`mating-group-${group}`}
                             beside={<div className="w-40"><ProgressBar value={solved} max={classes.length} label={t(`mating.groups.${group}`)} showNumbers/></div>}>
                        {(group === 'beyondFifty' || group === 'hold') && (
                            <p className="text-sm text-boxwood/80">{t(`mating.groupIntros.${group}`)}</p>
                        )}
                        <CardGrid>
                            {classes.map((cls) => <ClassCard key={cls.id} cls={cls} done={done.has(classProgressId(cls))}/>)}
                        </CardGrid>
                    </Section>
                );
            })}
        </Page>
    );
}

/** One class: a fresh position of its pool on EndgamePlay; "New setup" deals another. */
export function MatingTrainerPage() {
    const {t, language} = useI18n();
    const {classId = ''} = useParams<{ classId: string }>();
    const [searchParams, setSearchParams] = useSearchParams();
    const cls = MATING_CLASSES.find((c) => c.id === classId);
    const requested = cls ? requestedSetup(cls, searchParams.get(SETUP_PARAM)) : null;
    const [index, setIndex] = useState<number | null>(() => (cls ? nextPosition(cls, requested) : null));
    // A different class in the same page (a link between classes): deal its own first position.
    const [shownClass, setShownClass] = useState(classId);
    if (cls && shownClass !== classId) {
        setShownClass(classId);
        setIndex(nextPosition(cls, requested));
    }
    if (!cls || index === null) return <p className="p-4 text-rose-300">{t('learn.notFound')}</p>;
    const exercise = exerciseOf(cls, index);
    const solved = () => {
        const token = getToken();
        if (token) saveLessonProgress(token, classProgressId(cls), {step: 0, steps_total: 1, completed: true}).catch(showFailure('learn.progressNotSaved'));
    };
    const newSetup = () => {
        setIndex(nextPosition(cls));
        // The address named the setup the page opened with: it must not name a setup no longer shown.
        if (searchParams.has(SETUP_PARAM)) {
            setSearchParams((params) => {
                params.delete(SETUP_PARAM);
                return params;
            }, {replace: true});
        }
    };
    return (
        <div className="contents" data-testid="mating-trainer">
            <EndgamePlay key={`${cls.id}-${index}`} exercise={exercise} ignoreFifty levelKey={LEVEL_KEY} defaultLevel="club" onSolved={solved}
                         column={(
                             <div className="flex flex-col gap-1 text-boxwood-light">
                                 <BackLink/>
                                 <h1 className="text-2xl font-bold text-amber-200">{MATING_CLASS_NAMES[cls.id][language]}</h1>
                                 <p className="text-boxwood/85" data-testid="endgame-goal">{taskText(t, exercise)}</p>
                                 <p className="text-xs text-boxwood/70" data-testid="mating-setup">{t('mating.setup', {n: index + 1, total: cls.positions.length})}</p>
                             </div>
                         )}
                         actions={(
                             <button type="button" onClick={newSetup} data-testid="mating-new-setup"
                                     className={buttonClasses('secondary', 'md', 'self-start')}>
                                 <Shuffle size={14}/> {t('mating.newSetup')}
                             </button>
                         )}/>
        </div>
    );
}
