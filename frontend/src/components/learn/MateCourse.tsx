// --- FILE: frontend/src/components/learn/MateCourse.tsx ---
// Mating patterns course (task 14.6): /learn/mates has 20 patterns in order and a final check. The list (owner request of
// 24.12.2026, task 48.31) has two sections: the patterns, with a bar of the completed ones, and the final check. Each pattern
// is a card with a diagram of the mate of its first demonstration (the overview's preview, computed by the server), its
// short description and a labelled button; a pattern without puzzles yet is a muted "soon" card.
// /learn/mates/:theme is an explanation (catalog text), two demonstrations, 10 puzzles from easy to hard;
// /learn/mates/exam is a mixed timed check. Puzzles are solved by the server (/puzzles/{id}/move) without a rating.
// After a puzzle the board is free: the position can be played out (usePositionExplorer).
// Progress is like school lessons: "mates-<pattern>" and "mates-exam" (the check result).
// In the check, a correctly solved puzzle changes by itself after SOLVED_PAUSE_MS, and after a mistake it stays with a review until
// the "Next puzzle" button (owner's feedback 18.11).
// Data: services/puzzles.ts (puzzlesApi: mateCourse is GET /course/mates, mateTask is /course/mates/{theme}/{number}, mateExam is /course/mates/exam,
// demo, move, giveUp); the server is src/api/puzzles.py and src/services/mate_course.py (also TASKS, EXAM_SIZE and EXAM_MINUTES).
// For signed-in users only (NeedLogin). The pages are wired in App.tsx.
// Layout: a task and the final check are played on the main board (board/MainBoardLayout.tsx, task 48.40,
// CoursePuzzle); the puzzle books (puzzles/PuzzleBooks.tsx, task 48.45) solve their puzzles with the same CoursePuzzle.

import {useEffect, useMemo, useRef, useState} from 'react';
import type {ReactNode} from 'react';
import {Link, useParams} from 'react-router-dom';
import {Chess} from 'chess.js';
import {ArrowLeft, ArrowRight, Check, Timer, X} from 'lucide-react';
import {renderUiMessage, useI18n} from '../../i18n';
import type {UiMessage} from '../../i18n';
import {errorMessage} from '../../services/apiErrors';
import {getToken} from '../../services/authToken';
import {fetchLessonProgress, saveLessonProgress} from '../../services/lessonProgress';
import type {LessonProgress} from '../../services/lessonProgress';
import {puzzlesApi} from '../../services/puzzles';
import type {DemoExample, MateConstruction, MateCourseOverview, PuzzleView} from '../../services/puzzles';
import {themeText} from '../../services/themes';
import {DemoViewer} from '../puzzles/TrainingPanel';
import {PuzzleBoard} from '../puzzles/PuzzleBoard';
import {MainBoardLayout} from '../board/MainBoardLayout';
import {ExplorerControls, usePositionExplorer} from '../puzzles/usePositionExplorer';
import {SolutionReplay} from '../puzzles/SolutionReplay';
import type {ReplayView} from '../puzzles/SolutionReplay';
import {sanMoves} from '../puzzles/puzzleNotation';
import {showFailure} from '../../services/failures';
import {buttonClasses} from '../ui/Button';
import {Badge, Card, CardGrid, Glyph, Page, PageHeader, PositionCard, ProgressBar, Section} from '../ui';
import {GuestNotice} from '../GuestNotice';
import {uciMove, uciSquares} from '../../services/uci';

/** Lesson identifier with the final check result; a new attempt updates the record on the server. */
export const EXAM_PROGRESS_ID = 'mates-exam';

/** Pattern lesson identifier: "mates-<code>", underscores replaced with hyphens; services/courseProgress.ts also counts auto-credit by it. */
export function mateProgressId(code: string): string {
    return `mates-${code.replace(/_/g, '-')}`;
}

/** Lesson progress of a signed-in user by lesson_id (marks in the pattern list). */
function useLessonProgress(): Record<string, LessonProgress> {
    const [progress, setProgress] = useState<Record<string, LessonProgress>>({});
    useEffect(() => {
        const token = getToken();
        if (!token) return;
        let alive = true;
        fetchLessonProgress(token)
            .then((items) => alive && setProgress(Object.fromEntries(items.map((p) => [p.lesson_id, p]))))
            .catch(showFailure('learn.progressNotLoaded'));
        return () => {
            alive = false;
        };
    }, []);
    return progress;
}

/** Saves progress for a signed-in user; a write failure is tolerated: the next save will overwrite. */
function saveProgress(id: string, update: Parameters<typeof saveLessonProgress>[2]) {
    const token = getToken();
    if (token) saveLessonProgress(token, id, update).catch(showFailure('learn.progressNotSaved'));
}

/** Hint for a guest: the mates course is available only to signed-in users (the endpoints are closed by authorization). */
function NeedLogin() {
    return <GuestNotice text="mateCourse.loginRequired" testId="mates-login"/>;
}

/** Pause before the next check puzzle after a correct solution: time to see the mate on the board. */
const SOLVED_PAUSE_MS = 800;

/** A single kind of "back" link on all course pages. */
function BackLink({to, label}: { to: string; label: string }) {
    return <Link to={to} className="text-sm text-amber-400 hover:underline flex items-center gap-1"><ArrowLeft size={14}/> {label}</Link>;
}

/**
 * Course puzzle: the opponent's first move is already made, the server checks moves. After a mistake or "Show solution" there is
 * a review (SolutionReplay): the whole solution and, if the mistake was in the starting position, the refutation of the played move,
 * step by step on the board, so that it is clear what the mistake is (owner's feedback 18.11).
 */
export function CoursePuzzle({puzzle, onDone, column, children, task, solvedText}: {
    puzzle: PuzzleView;
    onDone: (solved: boolean) => void;
    /** The task line over the board; by default "White (Black) to play and mate" of the mate course. */
    task?: string;
    /** The line after a solved puzzle; by default the mate course's "Checkmate! Puzzle solved." */
    solvedText?: string;
    /** The page's left column: the way back, the heading and the count of tasks (task 48.40). */
    column: ReactNode;
    /** Actions under the puzzle in the right column (the construction's way on, the final check's "Next puzzle"). */
    children?: ReactNode;
}) {
    const {t} = useI18n();
    const start = useMemo(() => {
        const game = new Chess(puzzle.fen);
        const move = game.move(uciMove(puzzle.first_move));
        return {fen: game.fen(), last: {from: move.from, to: move.to}};
    }, [puzzle]);
    const [fen, setFen] = useState(start.fen);
    const [lastMove, setLastMove] = useState<{ from: string; to: string } | null>(start.last);
    const [outcome, setOutcome] = useState<boolean | null>(null);
    const [mark, setMark] = useState<{ square: string; ok: boolean } | null>(null);
    const [solution, setSolution] = useState<string[] | null>(null);
    // A wrong move made in the starting position of the puzzle is the "refutation" line in the review.
    const [played, setPlayed] = useState<string | null>(null);
    const [replay, setReplay] = useState<ReplayView | null>(null);
    const [error, setError] = useState<UiMessage | null>(null);
    const busy = useRef(false);
    const explorer = usePositionExplorer();

    const apply = (position: string, uci: string) => {
        const game = new Chess(position);
        game.move(uciMove(uci));
        return game.fen();
    };

    const finish = (solved: boolean) => {
        setOutcome(solved);
        onDone(solved);
    };

    const onMove = async (uci: string) => {
        // The puzzle is solved or not solved: the board is free, the player's move starts analysis from the current position (the solution
        // arrow can be played by oneself).
        if (outcome !== null) {
            if (explorer.active) explorer.play(uci);
            else explorer.start(fen, [uci]);
            return;
        }
        if (busy.current) return;
        busy.current = true;
        try {
            const res = await puzzlesApi.move(puzzle.id, uci);
            if (!res.correct) {
                setMark({square: uci.slice(2, 4), ok: false});
                setSolution(res.solution?.length ? res.solution : null);
                if (fen === start.fen) setPlayed(uci);
                finish(false);
                return;
            }
            let next = apply(fen, uci);
            setMark({square: uci.slice(2, 4), ok: true});
            setLastMove(uciSquares(uci));
            if (res.reply) {
                next = apply(next, res.reply);
                setLastMove(uciSquares(res.reply));
            }
            setFen(next);
            if (res.done) finish(true);
        } catch (err) {
            setError(errorMessage(err, 'common.networkError'));
        } finally {
            busy.current = false;
        }
    };

    const giveUp = async () => {
        if (outcome !== null) return;
        try {
            const res = await puzzlesApi.giveUp(puzzle.id);
            setSolution(res.solution.length ? res.solution : null);
            finish(false);
        } catch (err) {
            setError(errorMessage(err, 'common.networkError'));
        }
    };

    // The puzzle is solved on the main board, as a game is played (task 48.40): the page's column on the left, the task,
    // the outcome, the review and the page's actions on the right between the player bars.
    return (
        <MainBoardLayout
            testId="course-puzzle"
            orientation={puzzle.color}
            board={(sidePx) => (
                <PuzzleBoard sidePx={sidePx} fen={replay?.fen ?? explorer.fen ?? fen} orientation={puzzle.color} interactive={!replay}
                             onMove={(uci) => void onMove(uci)}
                             lastMove={replay ? replay.lastMove : explorer.active ? explorer.lastMove : lastMove}
                             mark={replay || explorer.active ? null : mark}
                             arrows={replay ? replay.arrows : solution && !explorer.active
                                 ? [{...uciSquares(solution[0]), color: 'green'}] : []}/>
            )}
            left={column}
            right={(
            <div className="flex flex-col gap-2 min-w-0 text-boxwood-light">
                <ExplorerControls explorer={explorer}/>
                <p className="text-amber-200" data-testid="course-task">{task ?? t(puzzle.color === 'white' ? 'mateCourse.whiteMates' : 'mateCourse.blackMates')}</p>
                {outcome === true && <p className="text-emerald-300 flex items-center gap-1" data-testid="course-solved"><Check size={16}/> {solvedText ?? t('mateCourse.solved')}</p>}
                {outcome === false && <p className="text-rose-300 flex items-center gap-1" data-testid="course-failed"><X size={16}/> {t('mateCourse.failed')}</p>}
                {outcome === null && (
                    <button type="button" onClick={() => void giveUp()} className="self-start text-sm text-amber-400 hover:underline">
                        {t('mateCourse.showSolution')}
                    </button>
                )}
                {outcome === false && solution && (
                    <SolutionReplay startFen={start.fen} onShow={setReplay} lines={[
                        ...(played ? [{
                            id: 'played', moves: [played], color: 'red' as const,
                            label: t('puzzles.review.refutation', {move: sanMoves(start.fen, [played])[0]}),
                        }] : []),
                        {id: 'solution', moves: solution, color: 'green' as const, label: t('puzzles.review.solution')},
                    ]}/>
                )}
                {children}
                {error && <p role="alert" className="text-sm text-rose-300">{renderUiMessage(error, t)}</p>}
            </div>
            )}
        />
    );
}

/** Patterns in order: a "completed" mark, the number of available puzzles and a link to the final check with the best result. */
/** One pattern: a card with the mate of its first demonstration; a pattern without puzzles yet is a muted card. */
function PatternCard({construction, number, done}: { construction: MateConstruction; number: number; done: boolean }) {
    const {t} = useI18n();
    const {code, available, preview} = construction;
    const title = `${number}. ${themeText(code, 'name', t)}`;
    // No preview: no puzzles yet, or (for the seconds of a deploy) an API older than this client, which sends none.
    if (available === 0 || !preview) {
        return <Card variant="muted" testId={`mates-item-${code}`} title={title} description={themeText(code, 'short', t)}
                     badge={<Badge>{t('mateCourse.soon')}</Badge>}/>;
    }
    return (
        <PositionCard fen={preview.fen} orientation={preview.color} to={`/learn/mates/${code}`} testId={`mates-item-${code}`}
                      title={title} caption={t('mateCourse.puzzles', {count: available})} description={themeText(code, 'short', t)}
                      badge={done ? <Badge tone="success" icon={<Check size={12}/>}>{t('learn.completed')}</Badge> : undefined}
                      action={t(done ? 'learn.review' : 'learn.start')}/>
    );
}

export function MateCoursePage() {
    const {t} = useI18n();
    const progress = useLessonProgress();
    const [overview, setOverview] = useState<MateCourseOverview | null>(null);
    const [error, setError] = useState<UiMessage | null>(null);
    const loggedIn = Boolean(getToken());
    useEffect(() => {
        if (!loggedIn) return;
        puzzlesApi.mateCourse().then(setOverview).catch((err) => setError(errorMessage(err, 'common.networkError')));
    }, [loggedIn]);
    const exam = progress[EXAM_PROGRESS_ID];
    const completed = (code: string) => Boolean(progress[mateProgressId(code)]?.completed);
    return (
        <Page testId="mates-page">
            <BackLink to="/learn" label={t('learn.title')}/>
            <PageHeader title={t('mateCourse.title')} icon={<Glyph name="mate" size={28}/>} description={t('mateCourse.intro')}/>
            {!loggedIn && <NeedLogin/>}
            {error && <p role="alert" className="text-sm text-rose-300">{renderUiMessage(error, t)}</p>}
            {overview && (
                <>
                    <Section title={t('mateCourse.patterns')} testId="mates-patterns"
                             beside={<div className="w-40"><ProgressBar value={overview.constructions.filter((c) => completed(c.code)).length}
                                                                        max={overview.constructions.length} label={t('mateCourse.patterns')} showNumbers/></div>}>
                        <CardGrid>
                            {overview.constructions.map((c, i) => (
                                <PatternCard key={c.code} construction={c} number={i + 1} done={completed(c.code)}/>
                            ))}
                        </CardGrid>
                    </Section>
                    <Section title={t('mateCourse.examHeading')} testId="mates-exam-section">
                        <p className="text-sm text-boxwood/80">{t('mateCourse.examIntro')}</p>
                        <Link to="/learn/mates/exam" data-testid="mates-exam-link"
                              className={buttonClasses('primary', 'lg', 'self-start flex gap-2')}>
                            <Timer size={16}/> {t('mateCourse.examTitle', {minutes: overview.exam_minutes})}
                        </Link>
                        {exam?.exam_score != null && (
                            <p className="text-sm">{t('mateCourse.examBest', {score: exam.exam_score, total: exam.exam_total ?? overview.exam_size})}</p>
                        )}
                    </Section>
                </>
            )}
        </Page>
    );
}

/**
 * Pattern: demonstration examples, then a set of puzzles in order. The result of each puzzle is written to progress; the last puzzle
 * of the set closes the pattern, the number of puzzles is taken from the course overview (available).
 */
export function MateConstructionPage() {
    const {t} = useI18n();
    const {theme = ''} = useParams<{ theme: string }>();
    const [examples, setExamples] = useState<DemoExample[]>([]);
    const [total, setTotal] = useState<number | null>(null);
    const [index, setIndex] = useState<number | null>(null);
    const [puzzle, setPuzzle] = useState<PuzzleView | null>(null);
    const [results, setResults] = useState<boolean[]>([]);
    const [error, setError] = useState<UiMessage | null>(null);
    const loggedIn = Boolean(getToken());

    useEffect(() => {
        if (!loggedIn) return;
        // A failure is said, as for the course itself (task 48.12), not shown as "no examples".
        puzzlesApi.demo(theme).then((r) => setExamples(r.examples)).catch((err) => setError(errorMessage(err, 'common.networkError')));
        puzzlesApi.mateCourse()
            .then((o) => setTotal(o.constructions.find((c) => c.code === theme)?.available ?? 0))
            .catch((err) => setError(errorMessage(err, 'common.networkError')));
    }, [theme, loggedIn]);

    const open = (next: number) => {
        setIndex(next);
        // The previous task stays on screen until the next one arrives: dropping the board while it loads would make it vanish
        // and reappear (and the page jump) on every "next task".
        puzzlesApi.mateTask(theme, next).then(setPuzzle).catch((err) => setError(errorMessage(err, 'common.networkError')));
    };

    const done = (solved: boolean) => {
        if (index === null || total === null) return;
        setResults((list) => [...list, solved]);
        const last = index === total - 1;
        saveProgress(mateProgressId(theme), {step: last ? total - 1 : index + 1, steps_total: total, completed: last});
    };

    const solvedCount = results.filter(Boolean).length;
    const finished = index !== null && total !== null && index === total - 1 && results.length === total;

    // A task of the pattern is played on the main board (task 48.40); the explanation and the demos before it stay a page.
    if (index !== null && total !== null && puzzle) {
        return (
            <div className="contents" data-testid="mates-construction">
                <CoursePuzzle key={puzzle.id} puzzle={puzzle} onDone={done} column={(
                    <div className="flex flex-col gap-3 text-boxwood-light">
                        <BackLink to="/learn/mates" label={t('mateCourse.title')}/>
                        <h1 className="text-2xl font-bold text-amber-200">{themeText(theme, 'name', t)}</h1>
                        <p className="text-sm text-boxwood/80" data-testid="mates-task-of">
                            {t('mateCourse.taskOf', {index: index + 1, total})} · {t('mateCourse.solvedCount', {solved: solvedCount, done: results.length})}
                        </p>
                    </div>
                )}>
                    {results.length === index + 1 && !finished && (
                        <button type="button" onClick={() => open(index + 1)} data-testid="mates-next"
                                className={buttonClasses('primary', 'lg', 'self-start flex gap-2')}>
                            {t('mateCourse.nextTask')} <ArrowRight size={16}/>
                        </button>
                    )}
                    {finished && (
                        <div className="bg-black/40 rounded p-3 flex flex-wrap items-center gap-3" data-testid="mates-finished">
                            <span>{t('mateCourse.constructionDone', {solved: solvedCount, total})}</span>
                            <Link to="/learn/mates" className={buttonClasses('primary', 'md')}>{t('mateCourse.backToCourse')}</Link>
                        </div>
                    )}
                    {/* The page's own error (the next task did not load); the task's errors are CoursePuzzle's. */}
                    {error && <p role="alert" className="text-sm text-rose-300">{renderUiMessage(error, t)}</p>}
                </CoursePuzzle>
            </div>
        );
    }

    return (
        <div className="w-full max-w-5xl mx-auto p-3 flex flex-col gap-4 text-boxwood-light" data-testid="mates-construction">
            <BackLink to="/learn/mates" label={t('mateCourse.title')}/>
            <h1 className="text-2xl font-bold text-amber-200">{themeText(theme, 'name', t)}</h1>
            {!loggedIn && <NeedLogin/>}
            {/* While a task is on screen the page is the main board, which shows the error in its own column. */}
            {index === null && error && <p role="alert" className="text-sm text-rose-300">{renderUiMessage(error, t)}</p>}
            {loggedIn && index === null && (
                <>
                    <p className="text-boxwood/90" data-testid="mates-explain">{themeText(theme, 'explain', t)}</p>
                    {examples.length > 0 && (
                        <section className="flex flex-col gap-2 max-w-[520px]">
                            <h2 className="font-bold text-amber-200">{t('mateCourse.demos')}</h2>
                            <DemoViewer examples={examples}/>
                        </section>
                    )}
                    {total !== null && total > 0 && (
                        <button type="button" onClick={() => open(0)} data-testid="mates-start"
                                className={buttonClasses('primary', 'lg', 'self-start flex gap-2')}>
                            {t('mateCourse.startTasks', {total})} <ArrowRight size={16}/>
                        </button>
                    )}
                </>
            )}
            {index !== null && total !== null && (
                <>
                    <p className="text-sm text-boxwood/80" data-testid="mates-task-of">
                        {t('mateCourse.taskOf', {index: index + 1, total})} · {t('mateCourse.solvedCount', {solved: solvedCount, done: results.length})}
                    </p>
                    {error && <p role="alert" className="text-sm text-rose-300">{renderUiMessage(error, t)}</p>}
                    {results.length === index + 1 && !finished && (
                        <button type="button" onClick={() => open(index + 1)} data-testid="mates-next"
                                className={buttonClasses('primary', 'lg', 'self-start flex gap-2')}>
                            {t('mateCourse.nextTask')} <ArrowRight size={16}/>
                        </button>
                    )}
                    {finished && (
                        <div className="bg-black/40 rounded p-3 flex flex-wrap items-center gap-3" data-testid="mates-finished">
                            <span>{t('mateCourse.constructionDone', {solved: solvedCount, total})}</span>
                            <Link to="/learn/mates" className={buttonClasses('primary', 'md')}>{t('mateCourse.backToCourse')}</Link>
                        </div>
                    )}
                </>
            )}
        </div>
    );
}

/**
 * Final check: the puzzle plan and minutes come from the server, the countdown is kept by the client (deadline). The check ends on time or
 * after the last puzzle; the result is saved once (saved).
 */
export function MateExamPage() {
    const {t} = useI18n();
    const [plan, setPlan] = useState<{ theme: string; index: number }[] | null>(null);
    const [deadline, setDeadline] = useState<number | null>(null);
    const [now, setNow] = useState(() => Date.now());
    const [current, setCurrent] = useState(0);
    const [puzzle, setPuzzle] = useState<PuzzleView | null>(null);
    const [results, setResults] = useState<boolean[]>([]);
    const [error, setError] = useState<UiMessage | null>(null);
    // After a mistake the puzzle stays on screen with the solution review until the player presses "Next puzzle".
    const [reviewing, setReviewing] = useState(false);
    const saved = useRef(false);
    const loggedIn = Boolean(getToken());

    const secondsLeft = deadline === null ? 0 : Math.max(0, Math.ceil((deadline - now) / 1000));
    const over = plan !== null && deadline !== null && (secondsLeft === 0 || (results.length >= plan.length && !reviewing));
    const score = results.filter(Boolean).length;

    useEffect(() => {
        if (deadline === null || over) return;
        const id = window.setInterval(() => setNow(Date.now()), 500);
        return () => window.clearInterval(id);
    }, [deadline, over]);

    useEffect(() => {
        if (!over || saved.current || !plan) return;
        saved.current = true;
        saveProgress(EXAM_PROGRESS_ID, {step: 0, steps_total: 1, completed: true, exam_score: score, exam_total: plan.length});
    }, [over, plan, score]);

    const load = (tasks: { theme: string; index: number }[], i: number) => {
        // The previous task stays until the next arrives - see open() above.
        puzzlesApi.mateTask(tasks[i].theme, tasks[i].index).then(setPuzzle).catch((err) => setError(errorMessage(err, 'common.networkError')));
    };

    const start = async () => {
        try {
            const exam = await puzzlesApi.mateExam();
            saved.current = false;
            setPlan(exam.tasks);
            setResults([]);
            setReviewing(false);
            setCurrent(0);
            // The countdown and the deadline are from a single moment: two clock calls could land in different milliseconds, and rounding
            // up showed an extra second at the start (10:01 instead of 10:00).
            const startedAt = Date.now();
            setNow(startedAt);
            setDeadline(startedAt + exam.minutes * 60_000);
            if (exam.tasks.length) load(exam.tasks, 0);
        } catch (err) {
            setError(errorMessage(err, 'common.networkError'));
        }
    };

    const advance = () => {
        if (plan && current + 1 < plan.length) {
            setCurrent(current + 1);
            load(plan, current + 1);
        }
    };

    const done = (solved: boolean) => {
        setResults((list) => [...list, solved]);
        if (solved) window.setTimeout(advance, SOLVED_PAUSE_MS);
        else setReviewing(true);
    };

    const next = () => {
        setReviewing(false);
        advance();
    };

    const clock = `${Math.floor(secondsLeft / 60)}:${String(secondsLeft % 60).padStart(2, '0')}`;

    // A check's task is played on the main board with the clock and the count in the left column (task 48.40).
    if (plan && !over && puzzle) {
        return (
            <div className="contents" data-testid="mates-exam">
                <CoursePuzzle key={puzzle.id} puzzle={puzzle} onDone={done} column={(
                    <div className="flex flex-col gap-3 text-boxwood-light">
                        <BackLink to="/learn/mates" label={t('mateCourse.title')}/>
                        <h1 className="text-2xl font-bold text-amber-200">{t('mateCourse.examHeading')}</h1>
                        <p className="text-sm flex items-center gap-3" data-testid="mates-exam-status">
                            <span className="font-mono text-amber-300 text-lg">{clock}</span>
                            <span>{t('mateCourse.taskOf', {index: current + 1, total: plan.length})}</span>
                            <span>{t('mateCourse.solvedCount', {solved: score, done: results.length})}</span>
                        </p>
                    </div>
                )}>
                    {reviewing && (
                        <button type="button" onClick={next} data-testid="mates-exam-next"
                                className={buttonClasses('primary', 'lg', 'self-start flex gap-2')}>
                            {t(current + 1 < plan.length ? 'mateCourse.nextTask' : 'mateCourse.examFinish')}
                            <ArrowRight size={16}/>
                        </button>
                    )}
                    {error && <p role="alert" className="text-sm text-rose-300">{renderUiMessage(error, t)}</p>}
                </CoursePuzzle>
            </div>
        );
    }

    return (
        <div className="w-full max-w-5xl mx-auto p-3 flex flex-col gap-4 text-boxwood-light" data-testid="mates-exam">
            <BackLink to="/learn/mates" label={t('mateCourse.title')}/>
            <h1 className="text-2xl font-bold text-amber-200">{t('mateCourse.examHeading')}</h1>
            {!loggedIn && <NeedLogin/>}
            {(!plan || over) && error && <p role="alert" className="text-sm text-rose-300">{renderUiMessage(error, t)}</p>}
            {loggedIn && (plan === null || over) && (
                <>
                    {over && plan && (
                        <p className="text-lg text-amber-200" data-testid="mates-exam-result">
                            {t('mateCourse.examResult', {score, total: plan.length})}
                        </p>
                    )}
                    {!over && <p className="text-boxwood/85">{t('mateCourse.examIntro')}</p>}
                    <button type="button" onClick={() => void start()} data-testid="mates-exam-start"
                            className={buttonClasses('primary', 'lg', 'self-start flex gap-2')}>
                        <Timer size={16}/> {t(over ? 'mateCourse.examAgain' : 'mateCourse.examStart')}
                    </button>
                </>
            )}
            {plan && !over && (
                <>
                    <p className="text-sm flex items-center gap-3" data-testid="mates-exam-status">
                        <span className="font-mono text-amber-300 text-lg">{clock}</span>
                        <span>{t('mateCourse.taskOf', {index: current + 1, total: plan.length})}</span>
                        <span>{t('mateCourse.solvedCount', {solved: score, done: results.length})}</span>
                    </p>
                    {error && <p role="alert" className="text-sm text-rose-300">{renderUiMessage(error, t)}</p>}
                </>
            )}
        </div>
    );
}
