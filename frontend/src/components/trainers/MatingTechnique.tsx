// --- FILE: frontend/src/components/trainers/MatingTechnique.tsx ---
// The mating-technique trainer (task 48.26, owner request 19.12.2026): /train/mating lists the endgame classes by
// section (content/matingTechnique.ts) - basic mates, the queen and the rook against pieces, wins longer than 50 moves,
// holding a draw; /train/mating/:classId plays one of them. Each opening and each "New setup" gives another position of
// the class's pool (pickPosition, the latest ones remembered in the browser). The game is EndgamePlay against the
// endgame tablebases with the computer level the player picks (club until one is picked) and the 50-move rule left out:
// its counter is shown, and a note where a game could be claimed drawn, so the wins longer than 50 moves can be played
// to the end. A solved class is the lesson "endgame-mating-<class>" (progressId), like the Learn trainer's exercises.
// The list is a menu page (Trainers, navGroups.ts); a class page goes back to it through the shared back bar (BackBar).

import {useEffect, useState} from 'react';
import {Link, useParams} from 'react-router-dom';
import {ArrowLeft, Check, Shuffle} from 'lucide-react';
import {useI18n} from '../../i18n';
import {getToken} from '../../services/authToken';
import {fetchLessonProgress, saveLessonProgress} from '../../services/lessonProgress';
import {readStored, writeStored} from '../../services/storage';
import {showFailure} from '../../services/failures';
import {EndgamePlay, progressId} from '../learn/EndgameTrainer';
import {exerciseOf, MATING_CLASS_NAMES, MATING_CLASSES, MATING_GROUPS, pickPosition, remember} from '../../content/matingTechnique';
import type {MatingClass} from '../../content/matingTechnique';
import {buttonClasses} from '../ui/Button';

/** Where the trainer remembers the chosen computer level. */
const LEVEL_KEY = 'regence.mating.level';
/** Where the latest positions of a class are remembered (a JSON list of pool indexes). */
const recentKey = (cls: MatingClass) => `regence.mating.recent.${cls.id}`;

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

/** Picks the next position of the class and remembers it. */
function nextPosition(cls: MatingClass): number {
    const recent = readRecent(cls);
    const index = pickPosition(cls, recent);
    writeStored(recentKey(cls), JSON.stringify(remember(recent, index)));
    return index;
}

/** The section list: every class with its pool size and a check when solved (signed-in players). */
export function MatingTechniquePage() {
    const {t, language} = useI18n();
    const [done, setDone] = useState<Set<string>>(new Set());
    useEffect(() => {
        const token = getToken();
        if (!token) return;
        fetchLessonProgress(token)
            .then((items) => setDone(new Set(items.filter((p) => p.completed).map((p) => p.lesson_id))))
            .catch(showFailure('learn.progressNotLoaded'));
    }, []);
    return (
        <div className="w-full max-w-4xl xl:max-w-7xl mx-auto p-3 flex flex-col gap-4 text-boxwood-light" data-testid="mating-page">
            <Link to="/train" className="text-sm text-amber-400 hover:underline flex items-center gap-1"><ArrowLeft size={14}/> {t('trainers.title')}</Link>
            <h1 className="text-2xl font-bold text-amber-200">{t('mating.title')}</h1>
            <p className="text-boxwood/85">{t('mating.intro')}</p>
            {MATING_GROUPS.map((group) => (
                <section key={group} className="flex flex-col gap-2" data-testid={`mating-group-${group}`}>
                    <h2 className="font-bold text-amber-200">{t(`mating.groups.${group}`)}</h2>
                    {(group === 'beyondFifty' || group === 'hold') && (
                        <p className="text-sm text-boxwood/80">{t(`mating.groupIntros.${group}`)}</p>
                    )}
                    <div className="grid sm:grid-cols-2 xl:grid-cols-3 gap-2">
                        {MATING_CLASSES.filter((cls) => cls.group === group).map((cls) => (
                            <Link key={cls.id} to={`/train/mating/${cls.id}`} data-testid={`mating-${cls.id}`}
                                  className="flex items-center justify-between gap-2 bg-acacia px-3 py-2 rounded border border-acacia-light/70 hover:border-amber-500">
                                <span>{MATING_CLASS_NAMES[cls.id][language]}</span>
                                <span className="flex shrink-0 items-center gap-2 whitespace-nowrap text-xs text-boxwood/70">
                                    {t('mating.setups', {count: cls.positions.length})}
                                    {done.has(classProgressId(cls)) && <Check size={16} className="text-emerald-400"/>}
                                </span>
                            </Link>
                        ))}
                    </div>
                </section>
            ))}
        </div>
    );
}

/** One class: a fresh position of its pool on EndgamePlay; "New setup" deals another. */
export function MatingTrainerPage() {
    const {t, language} = useI18n();
    const {classId = ''} = useParams<{ classId: string }>();
    const cls = MATING_CLASSES.find((c) => c.id === classId);
    const [index, setIndex] = useState<number | null>(() => (cls ? nextPosition(cls) : null));
    // A different class in the same page (a link between classes): deal its own first position.
    const [shownClass, setShownClass] = useState(classId);
    if (cls && shownClass !== classId) {
        setShownClass(classId);
        setIndex(nextPosition(cls));
    }
    if (!cls || index === null) return <p className="p-4 text-rose-300">{t('learn.notFound')}</p>;
    const exercise = exerciseOf(cls, index);
    const solved = () => {
        const token = getToken();
        if (token) saveLessonProgress(token, classProgressId(cls), {step: 0, steps_total: 1, completed: true}).catch(showFailure('learn.progressNotSaved'));
    };
    return (
        <div className="w-full max-w-5xl mx-auto p-3 flex flex-col gap-4 text-boxwood-light" data-testid="mating-trainer">
            <div>
                <h1 className="text-2xl font-bold text-amber-200">{MATING_CLASS_NAMES[cls.id][language]}</h1>
                <p className="text-boxwood/85" data-testid="endgame-goal">
                    {t(`endgames.goals.${exercise.goal}.task`, {limit: exercise.limit, side: t(exercise.side === 'white' ? 'endgames.white' : 'endgames.black')})}
                </p>
                <p className="text-xs text-boxwood/70" data-testid="mating-setup">{t('mating.setup', {n: index + 1, total: cls.positions.length})}</p>
            </div>
            <EndgamePlay key={`${cls.id}-${index}`} exercise={exercise} ignoreFifty levelKey={LEVEL_KEY} defaultLevel="club" onSolved={solved}
                         actions={(
                             <button type="button" onClick={() => setIndex(nextPosition(cls))} data-testid="mating-new-setup"
                                     className={buttonClasses('secondary', 'md', 'self-start')}>
                                 <Shuffle size={14}/> {t('mating.newSetup')}
                             </button>
                         )}/>
        </div>
    );
}
