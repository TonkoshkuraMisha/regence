// --- FILE: frontend/src/components/learn/SupercoursePage.tsx ---
// Great Course (task 27.6): /learn/course has levels 0-5 by rank, modules by branch (tactics, mate, endgame,
// strategy, opening, calculation, games). Module steps lead to ready sections; a module without steps is a slot in the skeleton to be
// filled: not shown to the player, visible in the "course skeleton" mode. In the skeleton for the author, steps in progress (draft) are
// marked, and a coverage table shows how many modules are ready, in progress and empty by level and branch. A module closes by itself
// when all its verifiable steps are done (auto-credit is services/courseProgress.ts, norms on the server),
// a completed step is marked with a checkmark;
// a module of unverifiable steps (library, repertoire...) is marked by the player themselves: a course-<code> lesson record.
// The link ?level=N&module=CODE (the "Lesson on the mistake's theme" card in the game result) opens level N and highlights
// the module, scrolling to it.
// A module is a card (task 48.31, step 6; owner decision of 24.12.2026): the diagram of its first step that has a position
// on the left, and under its steps a button to the first step not done yet - Start, Continue, or Go through again for a done
// module (content/courseCards.ts). A module of steps without a position (an exam, the library, the repertoire) has no
// diagram. From a laptop width the cards stand two in a row, so the diagrams do not make a level's page longer; below it
// one card fills the row, since a module's list of steps needs the width.
// Data: content/supercourse.ts (COURSE, BRANCHES, level exam thresholds), content/programs.ts (step links); level exams (modules X<n>) are
// fetchExamSummary from ExamPage.tsx; topics without puzzles are puzzlesApi.training(). Wired in App.tsx.

import {useEffect, useMemo, useState} from 'react';
import {useNavigate, useSearchParams} from 'react-router-dom';
import {Check, CheckCircle2, Circle, Layers, Trophy} from 'lucide-react';
import {activityDone, fetchCourseFacts, moduleAutoDone, moduleCheckable} from '../../services/courseProgress';
import type {CourseFacts} from '../../services/courseProgress';
import {useI18n} from '../../i18n';
import {getToken} from '../../services/authToken';
import {fetchLessonProgress, saveLessonProgress} from '../../services/lessonProgress';
import {
    BRANCHES, COURSE, courseProgressId, coverage, LEVEL_COUNT, LEVEL_EXAM_TARGET, levelExamPassed, moduleStatus, moduleTitleKey,
} from '../../content/supercourse';
import {fetchExamSummary} from '../ExamPage';
import {puzzlesApi} from '../../services/puzzles';
import {activityLink} from '../../content/programs';
import {activityLabel} from '../ProgramsPage';
import {showFailure} from '../../services/failures';
import {buttonClasses} from '../ui/Button';
import {MiniDiagram, POSITION_CARD_DIAGRAM_PX} from '../ui';
import {modulePreview, nextModuleStep} from '../../content/courseCards';
import type {Activity} from '../../content/programs';

/**
 * Great Course: level tabs, modules by branch. The done set is composed of four sources: lesson records, auto-credit
 * by facts, passed level exams and a manual mark of unverifiable modules (markDone).
 */
export function SupercoursePage() {
    const {t, language} = useI18n();
    const navigate = useNavigate();
    const [params] = useSearchParams();
    const focusModule = params.get('module');
    const [level, setLevel] = useState(() => {
        const asked = Number(params.get('level'));
        return Number.isInteger(asked) && asked >= 0 && asked < LEVEL_COUNT ? asked : 0;
    });
    const [skeleton, setSkeleton] = useState(false);
    const [done, setDone] = useState<Set<string>>(new Set());
    const [examPassed, setExamPassed] = useState<Set<number>>(new Set());
    // Topics that have no puzzles yet: the step does not lead to an empty training but is marked "no puzzles yet".
    const [emptyThemes, setEmptyThemes] = useState<Set<string>>(new Set());
    // What the player has done by exercise kinds (auto-credit): a module closes by itself when all its verifiable steps are done.
    const [facts, setFacts] = useState<CourseFacts | null>(null);
    const logged = Boolean(getToken());

    useEffect(() => {
        const token = getToken();
        if (!token) return;
        fetchLessonProgress(token).then((rows) => {
            const ids = new Set(rows.filter((r) => r.completed).map((r) => r.lesson_id));
            setDone((prev) => new Set([...prev, ...COURSE.filter((m) => ids.has(courseProgressId(m.code))).map((m) => m.code)]));
        }).catch(showFailure('learn.progressNotLoaded'));
        puzzlesApi.training().then((overview) => {
            setEmptyThemes(new Set(overview.themes.filter((th) => th.available.every((n) => n === 0)).map((th) => th.code)));
        }).catch(showFailure('learn.progressNotLoaded'));
        fetchCourseFacts().then((next) => {
            if (!next) return;
            setFacts(next);
            setDone((prev) => new Set([...prev, ...COURSE.filter((m) => moduleAutoDone(m, next)).map((m) => m.code)]));
        }).catch(showFailure('learn.progressNotLoaded'));
        fetchExamSummary().then((summary) => {
            const passed = Array.from({length: LEVEL_COUNT}, (_, n) => n).filter((n) => levelExamPassed(n, summary.results));
            setExamPassed(new Set(passed));
            setDone((prev) => new Set([...prev, ...passed.map((n) => `X${n}`)]));
        }).catch(showFailure('learn.progressNotLoaded'));
    }, []);

    // The module from the link goes into the visible part of the page (scrollIntoView is not available everywhere, for example in test jsdom).
    useEffect(() => {
        if (focusModule) document.querySelector(`[data-testid="course-module-${focusModule}"]`)?.scrollIntoView?.({block: 'center'});
    }, [focusModule]);

    const filled = COURSE.filter((m) => m.steps.length > 0).length;
    const modules = useMemo(() => COURSE.filter((m) => m.level === level && (skeleton || m.steps.length > 0)), [level, skeleton]);
    const levelDone = (n: number) => COURSE.filter((m) => m.level === n && m.steps.length > 0 && done.has(m.code)).length;
    const levelTotal = (n: number) => COURSE.filter((m) => m.level === n && m.steps.length > 0).length;

    // A puzzle topic without puzzles yet opens nothing: its step is marked, and the module's button skips it.
    const opensNothing = (step: Activity): step is Extract<Activity, { kind: 'theme' | 'mates' }> =>
        (step.kind === 'theme' || step.kind === 'mates') && emptyThemes.has(step.id);
    const openStep = (step: Activity) => {
        const link = activityLink(step);
        navigate(link.to, {state: link.state});
    };

    const markDone = async (code: string) => {
        const token = getToken();
        if (!token) return;
        await saveLessonProgress(token, courseProgressId(code), {step: 0, steps_total: 1, completed: true});
        setDone((set) => new Set(set).add(code));
    };

    return (
        <div className="w-full max-w-5xl mx-auto p-3 flex flex-col gap-4 text-boxwood-light" data-testid="supercourse-page">
            <header className="flex items-center gap-2">
                <Layers className="text-amber-400"/>
                <h1 className="text-2xl font-bold text-amber-200">{t('supercourse.title')}</h1>
            </header>
            <p className="text-boxwood/85">{t('supercourse.intro')}</p>
            <div className="flex flex-wrap gap-1.5" role="tablist">
                {Array.from({length: LEVEL_COUNT}, (_, n) => (
                    <button key={n} type="button" role="tab" aria-selected={level === n} onClick={() => setLevel(n)} data-testid={`course-level-${n}`}
                            className={`px-3 py-1.5 rounded text-sm border ${level === n ? 'bg-amber-800 border-amber-400 text-white' : 'bg-black/30 border-amber-900/50 hover:border-amber-600'}`}>
                        {examPassed.has(n) && <Trophy size={13} className="inline mr-1 text-amber-300" aria-label={t('supercourse.levelPassed')}/>}
                        {t(`supercourse.levels.l${n}` as 'supercourse.levels.l0')} <span className="text-xs opacity-70">{levelDone(n)}/{levelTotal(n)}</span>
                    </button>
                ))}
            </div>
            <label className="flex items-center gap-2 text-sm text-boxwood/80 self-start cursor-pointer">
                <input type="checkbox" checked={skeleton} onChange={(e) => setSkeleton(e.target.checked)} className="accent-amber-600" data-testid="course-skeleton"/>
                {t('supercourse.skeleton', {filled, total: COURSE.length})}
            </label>
            {skeleton && <CoverageTable/>}
            {BRANCHES.map((branch) => {
                const items = modules.filter((m) => m.branch === branch);
                if (items.length === 0) return null;
                return (
                    <section key={branch} className="flex flex-col gap-1.5" data-testid={`course-branch-${branch}`}>
                        <h2 className="font-bold text-amber-200">{t(`supercourse.branches.${branch}`)}</h2>
                        <ul className="grid gap-1.5 lg:grid-cols-2">
                            {items.map((module) => (
                                <li key={module.code} data-testid={`course-module-${module.code}`}
                                    aria-current={focusModule === module.code ? 'true' : undefined}
                                    className={`rounded-lg p-2.5 flex gap-3 text-sm border ${module.steps.length ? 'bg-acacia border-acacia-dark' : 'bg-black/20 border-dashed border-amber-900/50 opacity-70'} ${focusModule === module.code ? 'ring-2 ring-amber-400' : ''}`}>
                                    <ModuleDiagram steps={module.steps} onOpen={openStep}/>
                                    <div className="flex-1 min-w-0 flex flex-col gap-1">
                                    <div className="flex flex-wrap items-center gap-2">
                                        {done.has(module.code) ? <CheckCircle2 size={16} className="text-emerald-400"/> : <Circle size={16} className="text-amber-700"/>}
                                        <span className="font-mono text-xs text-amber-300">{module.code}</span>
                                        <span className="font-bold text-amber-100 min-w-0 break-words">{t(moduleTitleKey(module.code) as 'supercourse.title')}</span>
                                        {moduleStatus(module) === 'empty' && <span className="text-xs text-boxwood/60">{t('supercourse.soon')}</span>}
                                        {module.code.startsWith('X') && (
                                            <span className="text-xs text-boxwood/70" data-testid={`course-exam-target-${module.level}`}>
                                                {t(examPassed.has(module.level) ? 'supercourse.levelPassed' : 'supercourse.examTarget', {rating: LEVEL_EXAM_TARGET[module.level]})}
                                            </span>
                                        )}
                                        {module.steps.length > 0 && logged && !done.has(module.code) && !moduleCheckable(module) && (
                                            <button type="button" onClick={() => void markDone(module.code)} data-testid={`course-done-${module.code}`}
                                                    className={buttonClasses('primary', 'sm', 'ml-auto')}>{t('supercourse.markDone')}</button>
                                        )}
                                    </div>
                                    {skeleton && module.draft && module.draft.length > 0 && (
                                        <div className="flex flex-wrap gap-x-3 gap-y-0.5 pl-6" data-testid={`course-draft-${module.code}`}>
                                            {module.draft.map((step, i) => (
                                                <span key={i} className="text-xs text-boxwood/60 italic">
                                                    {activityLabel(t as never, language, step)} · {t('supercourse.draftStep')}
                                                </span>
                                            ))}
                                        </div>
                                    )}
                                    {module.steps.length > 0 && (
                                        <div className="flex flex-wrap gap-x-3 gap-y-0.5 pl-6">
                                            {module.steps.map((step, i) => {
                                                const link = activityLink(step);
                                                if (opensNothing(step)) {
                                                    return (
                                                        <span key={i} className="text-xs text-boxwood/50" title={t('supercourse.noPuzzlesYet')}
                                                              data-testid={`course-step-empty-${step.id}`}>
                                                            {activityLabel(t as never, language, step)} · {t('supercourse.noPuzzlesYet')}
                                                        </span>
                                                    );
                                                }
                                                const stepDone = facts ? activityDone(step, facts) === true : false;
                                                return (
                                                    <button key={i} type="button" onClick={() => navigate(link.to, {state: link.state})}
                                                            data-testid={stepDone ? `course-step-done-${module.code}-${i}` : undefined}
                                                            className={`text-left text-xs hover:underline ${stepDone ? 'text-emerald-300' : 'text-amber-200'}`}>
                                                        {stepDone && <Check size={11} className="inline mr-0.5" aria-label={t('supercourse.stepDone')}/>}
                                                        {activityLabel(t as never, language, step)}
                                                    </button>
                                                );
                                            })}
                                        </div>
                                    )}
                                    <NextStepButton code={module.code} steps={module.steps} moduleDone={done.has(module.code)}
                                                    isDone={(step) => (facts ? activityDone(step, facts) === true : false)}
                                                    isOpen={(step) => !opensNothing(step)} onOpen={openStep}
                                                    stepLabel={(step) => activityLabel(t as never, language, step)}/>
                                    </div>
                                </li>
                            ))}
                        </ul>
                    </section>
                );
            })}
        </div>
    );
}

/**
 * The diagram of the module's first step with a position (content/courseCards.ts), the size of the learning sections'
 * position cards; nothing for a module without one. A click opens that step; it is out of the tab order and hidden from
 * screen readers, since the step's own link and the module's button already lead there.
 */
function ModuleDiagram({steps, onOpen}: { steps: Activity[]; onOpen: (step: Activity) => void }) {
    const preview = modulePreview({steps});
    if (!preview) return null;
    return (
        <button type="button" tabIndex={-1} aria-hidden="true" onClick={() => onOpen(preview.step)}
                className="shrink-0 self-start" data-testid="course-module-diagram">
            <MiniDiagram fen={preview.fen} orientation={preview.orientation} size={POSITION_CARD_DIAGRAM_PX}/>
        </button>
    );
}

/**
 * The module's button: to its first step not done yet - Start, Continue, or Go through again (content/courseCards.ts).
 * The step it opens is in its accessible name and its tooltip, since the page holds many buttons of the same word. The
 * name is an aria-label that starts with the visible word (label in name): a visually hidden span would be clipped text
 * to the layout check of e2e/layout.e2e.ts on every width.
 */
function NextStepButton({code, steps, moduleDone, isDone, isOpen, onOpen, stepLabel}: {
    code: string; steps: Activity[]; moduleDone: boolean; isDone: (step: Activity) => boolean;
    isOpen: (step: Activity) => boolean; onOpen: (step: Activity) => void; stepLabel: (step: Activity) => string;
}) {
    const {t} = useI18n();
    const next = steps.length > 0 ? nextModuleStep({steps}, moduleDone, isDone, isOpen) : undefined;
    if (!next) return null;
    const label = stepLabel(next.step);
    const word = t(next.label);
    return (
        <button type="button" onClick={() => onOpen(next.step)} data-testid={`course-next-${code}`} title={label}
                aria-label={`${word}: ${label}`} className={buttonClasses('secondary', 'sm', 'self-start mt-1')}>
            {word}
        </button>
    );
}

/**
 * Course coverage for the author ("skeleton" mode): rows are levels, columns are branches, a cell shows how many modules are ready, in
 * progress and empty (content/supercourse.ts, coverage). A cell without modules shows a dash.
 */
function CoverageTable() {
    const {t} = useI18n();
    const table = coverage(COURSE);
    return (
        <div className="overflow-x-auto" data-testid="course-coverage">
            <table className="text-xs border-collapse">
                <caption className="text-left font-bold text-amber-200 pb-1">{t('supercourse.coverage.title')}</caption>
                <thead>
                    <tr>
                        <th className="px-2 py-1 text-left">{t('supercourse.coverage.level')}</th>
                        {BRANCHES.map((branch) => <th key={branch} className="px-2 py-1 text-left">{t(`supercourse.branches.${branch}`)}</th>)}
                    </tr>
                </thead>
                <tbody>
                    {table.map((row, level) => (
                        <tr key={level} className="border-t border-amber-900/40">
                            <th className="px-2 py-1 text-left font-normal">{level}</th>
                            {row.map((cell, i) => (
                                <td key={BRANCHES[i]} className="px-2 py-1" data-testid={`coverage-${level}-${BRANCHES[i]}`}>
                                    {cell.ready + cell.draft + cell.empty === 0 ? '—' : t('supercourse.coverage.cell', cell)}
                                </td>
                            ))}
                        </tr>
                    ))}
                </tbody>
            </table>
        </div>
    );
}
