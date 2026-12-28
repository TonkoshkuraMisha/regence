// --- FILE: frontend/src/components/learn/EndgameTrainer.tsx ---
// Endgame trainer (task 14.4): /learn/endgames is the catalogue of the exercises of content/endgames.json - a position card
// (ui/PositionCard.tsx: the diagram from the player's side, the task, a labelled button) per exercise in three subsections:
// the must-know positions by stage and the studies (content/mustKnow.ts, task 27.9) and the other exercises by goal (owner
// request of 24.12.2026). /learn/endgames/:id is a game against
// the endgame tablebases (POST /analysis/tablebase): perfect defence until the player picks a weaker computer level (task 48.26,
// EndgamePlay - shared with the mating-technique trainer, components/trainers/MatingTechnique.tsx). Goals: mate (a move counter against the tablebase optimum),
// promote a pawn or convert an advantage without losing the win, hold a draw for a given number of moves. After every move
// of the player the tablebases check whether the result was lost (trainerVerdict in services/tablebase.ts). If the tablebase server is unavailable,
// an engine evaluation answers (source: 'engine'): the trainer keeps working and shows a mark about it. A refusal by the
// request limit is waited out and asked again (probeTablebasePatiently, task 48.44): the player's move stays on the board
// and a note says when the opponent answers. A position may have
// the computer side to move (a defence where the attacker starts, task 53.1): the computer then plays the first move.
// Every catalogue exercise carries its result for the player's side, read from the tablebases by scripts/build_endgames.py.
// Progress is the lesson "endgame-<id>", or the exercise's own identifier from the catalogue where that one is a school
// lesson's (task 39.175) - progressId; services/courseProgress.ts also counts auto-credit by it and the server's skill map
// counts the same identifiers (src/services/client_content.py). The pages are wired in App.tsx.
// A signed-in player's finished attempt, solved or not, goes to the review schedule the server keeps (task 53.2,
// services/endgameReviews.ts): the exercise page then says when the position comes back, and the catalogue's Review
// subsection lists the exercises due now. The must-know minimum (MINIMUM in content/mustKnow.ts) is marked "Essential".
// A solved exercise with a pair (content/endgamePairs.ts) offers the same ending from the other side.
// Layout: an exercise is played on the main board (board/MainBoardLayout.tsx, task 48.40, EndgamePlay).

import {useEffect, useEffectEvent, useRef, useState} from 'react';
import type {ReactNode} from 'react';
import {Link, useParams} from 'react-router-dom';
import {Chess} from 'chess.js';
import {ArrowLeft, Check, RotateCcw} from 'lucide-react';
import {renderUiMessage, uiMessage, useI18n} from '../../i18n';
import type {MessageKey, UiMessage} from '../../i18n';
import {errorMessage} from '../../services/apiErrors';
import {getToken} from '../../services/authToken';
import {fetchLessonProgress, saveLessonProgress} from '../../services/lessonProgress';
import {fetchEndgameReviews, recordEndgameAttempt} from '../../services/endgameReviews';
import type {EndgameReviewSchedule} from '../../services/endgameReviews';
import {OPPONENT_LEVELS, probeTablebasePatiently, trainerVerdict} from '../../services/tablebase';
import type {OpponentLevel, TablebaseProbe} from '../../services/tablebase';
import {readStored, writeStored} from '../../services/storage';
import exercisesData from '../../content/endgames.json';
import {MINIMUM, MUST_KNOW, STUDIES} from '../../content/mustKnow';
import {otherSide} from '../../content/endgamePairs';
import {PuzzleBoard} from '../puzzles/PuzzleBoard';
import {MainBoardLayout} from '../board/MainBoardLayout';
import {quietFailure, showFailure} from '../../services/failures';
import {Badge, buttonClasses, CardGrid, Glyph, Page, PageHeader, PositionCard, ProgressBar, Section} from '../ui';
import {uciMove, uciSquares} from '../../services/uci';

/**
 * Exercise goal: mate means deliver mate; promote means advance a pawn to promotion; convert means convert an advantage (the opponent is left with only a
 * king); draw means hold a draw.
 */
export type EndgameGoal = 'mate' | 'promote' | 'convert' | 'draw';

/**
 * Exercise: starting position, goal and the player's side; limit is how many player moves are allowed, optimum is the tablebase
 * optimum (null means not set). The player's side need not be the side to move: then the computer moves first.
 */
export interface EndgameExercise {
    id: string;
    fen: string;
    goal: EndgameGoal;
    limit: number;
    optimum: number | null;
    side: 'white' | 'black';
}

/** An exercise of the trainer's catalogue (content/endgames.json): result is the outcome for the player's side with best
 * play on both sides, read from the endgame tablebases when the exercise was added (task 53.1); the data test holds the goal to it. */
export interface CatalogueExercise extends EndgameExercise {
    result: 'win' | 'draw';
    /** The exercise's own lesson-progress identifier where the default one is a school lesson's (task 39.175). */
    progress?: string;
}

/** Where the Learn trainer remembers the chosen computer level ("perfect" until one is chosen - the former behaviour). */
const LEARN_LEVEL_KEY = 'regence.endgames.level';

/** Catalogue of exercises from content/endgames.json. */
export const EXERCISES = exercisesData as CatalogueExercise[];
/** Order of the goal groups in the catalogue's "More exercises" subsection. */
const GOALS: EndgameGoal[] = ['mate', 'promote', 'convert', 'draw'];

/** Exercises with their own lesson-progress identifier ("progress" in content/endgames.json, task 39.175). */
const OWN_PROGRESS_IDS = new Map(EXERCISES.flatMap((e) => (e.progress ? [[e.id, e.progress] as const] : [])));

/**
 * Lesson identifier for exercise progress: "endgame-<id>", underscores replaced with hyphens, or the exercise's own where
 * that would be a school lesson's id (task 39.175: a passed lesson marked the exercise passed, and a course module with
 * both counted them as one). Also the mating trainer's classes ("mating-<class>"), which have no own identifiers.
 */
export function progressId(id: string): string {
    return OWN_PROGRESS_IDS.get(id) ?? `endgame-${id.replace(/_/g, '-')}`;
}

/** Whether side color has only a king left. */
function loneKing(game: Chess, color: 'w' | 'b'): boolean {
    return game.board().flat().filter((p) => p && p.color === color).length === 1;
}

/** The exercises below the must-know stages: neither a must-know position nor a study (each exercise is in one group only). */
const IN_OTHER_GROUPS = new Set<string>([...MUST_KNOW.flat(), ...STUDIES]);
export const MORE_EXERCISES = EXERCISES.filter((e) => !IN_OTHER_GROUPS.has(e.id));

/** The exercises of a list of ids, in its order (an id the catalogue lacks is skipped). */
function exercisesOf(ids: readonly string[]): EndgameExercise[] {
    return ids.flatMap((id) => EXERCISES.find((e) => e.id === id) ?? []);
}

/** The task line of an exercise: its goal, the player's side and the move limit (the cards and the exercise pages, here and in the mating trainer). */
export function taskText(t: ReturnType<typeof useI18n>['t'], exercise: EndgameExercise): string {
    return t(`endgames.goals.${exercise.goal}.task`, {limit: exercise.limit, side: t(exercise.side === 'white' ? 'endgames.white' : 'endgames.black')});
}

/**
 * One exercise as a position card: the diagram from the player's side, the task, "Essential" on the must-know minimum
 * (MINIMUM), "Completed" once solved. testId - another one where the exercise is shown twice (the review cards);
 * headingLevel - 3 where the card stands under a second-level heading.
 */
function ExerciseCard({exercise, done, testId = `endgame-${exercise.id}`, headingLevel = 4}: {
    exercise: EndgameExercise; done: boolean; testId?: string; headingLevel?: 3 | 4;
}) {
    const {t} = useI18n();
    const essential = MINIMUM.includes(exercise.id);
    const badges = essential || done ? (
        <>
            {essential && <Badge tone="accent">{t('endgames.minimum.badge')}</Badge>}
            {done && <Badge tone="success" icon={<Check size={12}/>}>{t('learn.completed')}</Badge>}
        </>
    ) : undefined;
    return (
        <PositionCard fen={exercise.fen} orientation={exercise.side} to={`/learn/endgames/${exercise.id}`} testId={testId}
                      title={t(`endgames.items.${exercise.id}` as MessageKey)} description={taskText(t, exercise)}
                      badge={badges}
                      action={t(done ? 'learn.review' : 'learn.start')} headingLevel={headingLevel}/>
    );
}

/** A subsection: its heading, a progress bar of the solved exercises (with the numbers unless the heading has them) and the cards. */
function ExerciseGroup({title, exercises, done, numbers, testId}: {
    title: string; exercises: EndgameExercise[]; done: Set<string>; numbers: boolean; testId: string;
}) {
    const solved = exercises.filter((e) => done.has(progressId(e.id))).length;
    return (
        <div className="flex flex-col gap-2" data-testid={testId}>
            <div className="flex flex-wrap items-center gap-x-4 gap-y-1">
                <h3 className="font-bold text-amber-300">{title}</h3>
                <div className="w-40"><ProgressBar value={solved} max={exercises.length} label={title} showNumbers={numbers}/></div>
            </div>
            <CardGrid>
                {exercises.map((e) => <ExerciseCard key={e.id} exercise={e} done={done.has(progressId(e.id))}/>)}
            </CardGrid>
        </div>
    );
}

/**
 * The review subsection (task 53.2): the exercises the server says are due now, as cards, or the day the next one comes
 * back. Shown to a signed-in player with anything on the schedule; an exercise the catalogue no longer has is skipped.
 */
function ReviewSection({schedule, done}: { schedule: EndgameReviewSchedule; done: Set<string> }) {
    const {t, date} = useI18n();
    const due = exercisesOf(schedule.items.filter((item) => item.due).map((item) => item.exercise_id));
    return (
        <Section title={t('endgames.review.title')} testId="endgames-review">
            <p className="text-sm text-boxwood/80">{t('endgames.review.intro')}</p>
            {due.length > 0 ? (
                <div className="flex flex-col gap-2">
                    <h3 className="font-bold text-amber-300">{t('endgames.review.dueNow', {count: due.length})}</h3>
                    <CardGrid>
                        {due.map((e) => <ExerciseCard key={e.id} exercise={e} done={done.has(progressId(e.id))} testId={`review-${e.id}`}/>)}
                    </CardGrid>
                </div>
            ) : schedule.next_due_at ? (
                <p className="text-sm" data-testid="endgames-review-next">{t('endgames.review.none', {date: date(schedule.next_due_at, 'date')})}</p>
            ) : null}
        </Section>
    );
}

/** The two kinds of composed study, as the genre divides them: a study to win and a study to draw (its exercise's goal). */
const STUDY_KINDS = [
    {kind: 'win', exercises: exercisesOf(STUDIES).filter((e) => e.goal !== 'draw')},
    {kind: 'draw', exercises: exercisesOf(STUDIES).filter((e) => e.goal === 'draw')},
] as const;

/**
 * The trainer's catalogue (owner request of 24.12: a card with a diagram and a labelled button for each exercise, in clear
 * subsections): the must-know positions in their three stages (MUST_KNOW), the other exercises by goal, and the studies
 * (STUDIES) to win and to draw. Each exercise appears once there. A signed-in player's solved exercises are marked
 * "Completed", and the exercises due for review (task 53.2) come first, in their own subsection.
 */
export function EndgamesPage() {
    const {t} = useI18n();
    const [done, setDone] = useState<Set<string>>(new Set());
    const [schedule, setSchedule] = useState<EndgameReviewSchedule | null>(null);
    useEffect(() => {
        const token = getToken();
        if (!token) return;
        fetchLessonProgress(token)
            .then((items) => setDone(new Set(items.filter((p) => p.completed).map((p) => p.lesson_id))))
            .catch(showFailure('learn.progressNotLoaded'));
        fetchEndgameReviews(token).then(setSchedule).catch(quietFailure('endgame review schedule'));
    }, []);
    return (
        <Page testId="endgames-page">
            <Link to="/learn" className="text-sm text-amber-400 hover:underline flex items-center gap-1 self-start"><ArrowLeft size={14}/> {t('learn.title')}</Link>
            <PageHeader title={t('endgames.title')} icon={<Glyph name="finish" size={28}/>} description={t('endgames.intro')}/>
            {schedule && schedule.items.length > 0 && <ReviewSection schedule={schedule} done={done}/>}
            <Section title={t('endgames.mustKnow.title')} testId="must-know">
                <p className="text-sm text-boxwood/80">{t('endgames.mustKnow.intro')}</p>
                {MUST_KNOW.map((ids, stage) => {
                    const exercises = exercisesOf(ids);
                    const solved = exercises.filter((e) => done.has(progressId(e.id))).length;
                    return (
                        <ExerciseGroup key={stage} title={t('endgames.mustKnow.stage', {n: stage + 1, done: solved, total: exercises.length})}
                                       exercises={exercises} done={done} numbers={false} testId={`must-know-${stage + 1}`}/>
                    );
                })}
            </Section>
            <Section title={t('endgames.more.title')} testId="endgames-more">
                <p className="text-sm text-boxwood/80">{t('endgames.more.intro')}</p>
                {GOALS.map((goal) => {
                    const exercises = MORE_EXERCISES.filter((e) => e.goal === goal);
                    return exercises.length === 0 ? null : (
                        <ExerciseGroup key={goal} title={t(`endgames.goals.${goal}.section`)} exercises={exercises} done={done} numbers
                                       testId={`endgames-more-${goal}`}/>
                    );
                })}
            </Section>
            <Section title={t('endgames.studies.title')} testId="endgames-studies">
                <p className="text-sm text-boxwood/80">{t('endgames.studies.intro')}</p>
                {STUDY_KINDS.map(({kind, exercises}) => (
                    <ExerciseGroup key={kind} title={t(`endgames.studies.${kind}`)} exercises={exercises} done={done} numbers
                                   testId={`endgames-studies-${kind}`}/>
                ))}
            </Section>
        </Page>
    );
}

/**
 * Attempt status: playing is the player's move; thinking means waiting for the tablebase answer; success / failed is the outcome;
 * stalled - the computer's first move could not be had, the board waits for "Start again".
 */
type Status = 'playing' | 'thinking' | 'success' | 'failed' | 'stalled';

/** The side to move in a FEN. */
function turnOf(fen: string): 'w' | 'b' {
    return fen.split(' ')[1] === 'b' ? 'b' : 'w';
}

/** The 50-move rule in plies: past this many half-moves without a capture or a pawn move a game could be claimed drawn. */
const FIFTY_MOVE_PLIES = 100;

/** The half-move clock of a FEN: plies since the last capture or pawn move. */
function halfmoveClock(fen: string): number {
    return Number(fen.split(' ')[4] ?? 0) || 0;
}

/** A draw on the board; with the 50-move rule left out only stalemate, bare material and repetition end the game. */
function boardDraw(game: Chess, ignoreFifty: boolean): boolean {
    if (!ignoreFifty) return game.isDraw();
    return game.isStalemate() || game.isInsufficientMaterial() || game.isThreefoldRepetition();
}

/** The remembered computer level of a trainer (storage key), or the default when none is saved or it is unknown. */
function storedLevel(key: string, fallback: OpponentLevel): OpponentLevel {
    const saved = readStored(key);
    return (OPPONENT_LEVELS as readonly string[]).includes(saved ?? '') ? saved as OpponentLevel : fallback;
}

/** What EndgamePlay needs: the exercise, how the computer side plays and what happens on success. */
export interface EndgamePlayProps {
    exercise: EndgameExercise;
    /** Leave the 50-move rule out: a counter is shown, and past it a note, but the exercise goes on (task 48.26). */
    ignoreFifty?: boolean;
    /** Storage key of the chosen computer level and the level used before one is chosen. */
    levelKey: string;
    defaultLevel: OpponentLevel;
    /** Called once when the goal is reached (the page saves progress). */
    onSolved: () => void;
    /** Called once when an attempt ends, solved or not (the Learn trainer records it in the review schedule, task 53.2). */
    onFinished?: (solved: boolean) => void;
    /** A line under the attempt's result while it is shown (the Learn trainer's next review date). */
    note?: ReactNode;
    /** More buttons next to "Start again" (the mating trainer's "New setup"). */
    actions?: ReactNode;
    /** The page's left column: the way back, the exercise's title and goal (task 48.40). */
    column?: ReactNode;
}

/**
 * One exercise on the board: after the player's move the tablebases evaluate the position (trainerVerdict) and answer
 * with the computer side's reply at the chosen level (OPPONENT_LEVELS; "perfect" - the tablebase's best move). When the
 * position has the computer side to move (task 53.1), its first move is asked the same way before the player may touch a
 * piece, again on every "Start again"; if it cannot be had, the board stays still until "Start again". A network error
 * after the player's move rolls that move back; busy guards against a second move during a request, and an answer that
 * comes after "Start again" belongs to the old attempt and is dropped. Remount it (key) for a new position.
 */
export function EndgamePlay({exercise, ignoreFifty = false, levelKey, defaultLevel, onSolved, onFinished, note, actions, column}: EndgamePlayProps) {
    const {t} = useI18n();
    const them: 'w' | 'b' = exercise.side === 'white' ? 'b' : 'w';
    const computerStarts = turnOf(exercise.fen) === them;
    const [fen, setFen] = useState(exercise.fen);
    const [moves, setMoves] = useState(0);
    const [status, setStatus] = useState<Status>(computerStarts ? 'thinking' : 'playing');
    const [result, setResult] = useState<MessageKey | null>(null);
    const [error, setError] = useState<UiMessage | null>(null);
    const [lastMove, setLastMove] = useState<{ from: string; to: string } | null>(null);
    const [engineFallback, setEngineFallback] = useState(false);
    // Seconds until the tablebases are asked again after a refusal by the request limit; null - no such pause.
    const [limitWait, setLimitWait] = useState<number | null>(null);
    const [level, setLevel] = useState<OpponentLevel>(() => storedLevel(levelKey, defaultLevel));
    // The attempt's number: "Start again" begins the next one (round starts the computer's first move again, attempt tells
    // a request still on its way that the board it answers is gone).
    const [round, setRound] = useState(0);
    const attempt = useRef(0);
    const busy = useRef(false);
    // Whether the board is still on the page: a pause for the request limit does not ask again for a closed one.
    const mounted = useRef(true);
    useEffect(() => {
        mounted.current = true;
        return () => { mounted.current = false; };
    }, []);

    const winning = exercise.goal !== 'draw';
    const clock = halfmoveClock(fen);

    function reset() {
        attempt.current += 1;
        busy.current = false;
        setFen(exercise.fen);
        setMoves(0);
        setStatus(computerStarts ? 'thinking' : 'playing');
        setResult(null);
        setError(null);
        setLastMove(null);
        setEngineFallback(false);
        setLimitWait(null);
        setRound(attempt.current);
    }

    const chooseLevel = (next: OpponentLevel) => {
        setLevel(next);
        writeStored(levelKey, next);
    };

    const finish = (ok: boolean, key: MessageKey) => {
        setStatus(ok ? 'success' : 'failed');
        setResult(key);
        if (ok) onSolved();
        onFinished?.(ok);
    };

    /** The computer side's move on the board: a mate or a board draw it brings ends the attempt, and so does the player's
     * last allowed move (made - the player's moves so far; none before the computer's first move). */
    const reply = (game: Chess, uci: string, made: number) => {
        game.move(uciMove(uci));
        setFen(game.fen());
        setLastMove(uciSquares(uci));
        if (game.isCheckmate()) return finish(false, 'endgames.result.mated');
        if (boardDraw(game, ignoreFifty)) return finish(!winning, winning ? 'endgames.result.drawnWin' : 'endgames.result.held');
        if (made >= exercise.limit) return finish(!winning, winning ? 'endgames.result.outOfMoves' : 'endgames.result.held');
        setStatus('playing');
    };

    // The computer's first move when the position has it to move: asked at the start of every attempt at the level chosen
    // then. The answer of an attempt started again, or of an effect run React repeats in development, is dropped.
    // The tablebase query of the current attempt: a pause for the request limit is shown only while that attempt lasts.
    const ask = (position: string) => {
        const started = attempt.current;
        const current = () => mounted.current && attempt.current === started;
        return probeTablebasePatiently(position, {level, ignoreFifty}, (ms) => {
            if (current()) setLimitWait(Math.ceil(ms / 1000));
        }, current).finally(() => {
            if (attempt.current === started) setLimitWait(null);
        });
    };
    const askFirstMove = useEffectEvent(() => ask(exercise.fen));
    const playFirstMove = useEffectEvent((probe: TablebaseProbe) => {
        setEngineFallback(probe.source === 'engine');
        if (probe.best) return reply(new Chess(exercise.fen), probe.best.uci, 0);
        setError(uiMessage('endgames.firstMoveMissing'));
        setStatus('stalled');
    });
    const firstMoveFailed = useEffectEvent((err: unknown) => {
        setError(errorMessage(err, 'common.networkError'));
        setStatus('stalled');
    });
    useEffect(() => {
        if (!computerStarts) return;
        let current = true;
        askFirstMove().then(
            (probe) => { if (current) playFirstMove(probe); },
            (err: unknown) => { if (current) firstMoveFailed(err); },
        );
        return () => { current = false; };
    }, [computerStarts, round]); // eslint-disable-line react-hooks/exhaustive-deps -- effect events (useEffectEvent) are not dependencies; round starts the next attempt

    const onMove = async (uci: string) => {
        if (status !== 'playing' || busy.current) return;
        const game = new Chess(fen);
        try {
            game.move(uciMove(uci, 'q'));
        } catch {
            return;
        }
        const made = moves + 1;
        const started = attempt.current;
        setFen(game.fen());
        setMoves(made);
        setLastMove(uciSquares(uci));
        if (game.isCheckmate()) return finish(true, exercise.goal === 'mate' && exercise.optimum && made <= exercise.optimum
            ? 'endgames.result.perfectMate' : 'endgames.result.mate');
        if (boardDraw(game, ignoreFifty)) return finish(!winning, winning ? 'endgames.result.drawnWin' : 'endgames.result.held');

        busy.current = true;
        setStatus('thinking');
        try {
            const probe = await ask(game.fen());
            if (attempt.current !== started) return;
            setEngineFallback(probe.source === 'engine');
            // The evaluation is for the opponent (who is to move): for a win, the opponent must have a loss; for a draw, not a win.
            const verdict = trainerVerdict(probe, winning);
            if (verdict !== 'continue') return finish(false, `endgames.result.${verdict}`);
            const promoted = uci.length === 5 || (game.history({verbose: true}).at(-1)?.promotion ?? null) !== null;
            if (exercise.goal === 'promote' && promoted) return finish(true, 'endgames.result.promoted');
            if (exercise.goal === 'convert' && loneKing(game, them)) return finish(true, 'endgames.result.converted');
            if (!probe.best) return finish(!winning, 'endgames.result.held');
            reply(game, probe.best.uci, made);
        } catch (err) {
            if (attempt.current !== started) return;
            setError(errorMessage(err, 'common.networkError'));
            setFen(new Chess(fen).fen());
            setMoves(moves);
            setStatus('playing');
        } finally {
            if (attempt.current === started) busy.current = false;
        }
    };

    // The exercise is played on the main board, as a game is (task 48.40): the page's column on the left, the computer's
    // level, the count of moves, the result and the buttons on the right between the player bars.
    return (
        <MainBoardLayout
            testId="endgame-play"
            orientation={exercise.side}
            board={(sidePx) => (
                <div className="w-full h-full" data-testid="endgame-board">
                    <PuzzleBoard sidePx={sidePx} fen={fen} orientation={exercise.side} interactive={status === 'playing'}
                                 onMove={(uci) => void onMove(uci)} lastMove={lastMove}/>
                </div>
            )}
            left={column}
            right={(
            <div className="flex flex-col gap-2 text-sm min-w-0 text-boxwood-light">
                <div className="flex flex-col gap-1" role="group" aria-label={t('endgames.level.label')} data-testid="endgame-level">
                    <span className="text-boxwood/80">{t('endgames.level.label')}</span>
                    <div className="flex flex-wrap gap-1">
                        {OPPONENT_LEVELS.map((option) => (
                            <button key={option} type="button" aria-pressed={option === level} onClick={() => chooseLevel(option)}
                                    data-testid={`endgame-level-${option}`}
                                    className={`text-xs px-2 py-1 rounded border ${option === level ? 'border-amber-400 bg-amber-900/40 text-amber-100' : 'border-acacia-light/70 hover:border-amber-500'}`}>
                                {t(`endgames.level.${option}`)}
                            </button>
                        ))}
                    </div>
                    <span className="text-xs text-boxwood/70">{t(`endgames.level.${level}Info`)}</span>
                </div>
                <p data-testid="endgame-moves">
                    {exercise.optimum ? t('endgames.movesOptimum', {moves, optimum: exercise.optimum, limit: exercise.limit})
                        : t('endgames.moves', {moves, limit: exercise.limit})}
                </p>
                {ignoreFifty && (
                    <p data-testid="endgame-fifty" className={clock >= FIFTY_MOVE_PLIES ? 'text-amber-300' : 'text-boxwood/80'}>
                        {t('endgames.fifty.counter', {moves: Math.floor(clock / 2)})}
                    </p>
                )}
                {ignoreFifty && clock >= FIFTY_MOVE_PLIES && (
                    <p data-testid="endgame-fifty-note" className="text-amber-300/90 text-xs">{t('endgames.fifty.note')}</p>
                )}
                {status === 'thinking' && <p className="text-boxwood/70 animate-pulse">{t('endgames.thinking')}</p>}
                {engineFallback && <p className="text-amber-300/90 text-xs" data-testid="endgame-engine-fallback">{t('endgames.engineFallback')}</p>}
                {limitWait !== null && (
                    <p role="status" className="text-amber-300/90 text-xs" data-testid="endgame-limit-wait">
                        {t('endgames.limitWait', {seconds: limitWait})}
                    </p>
                )}
                {result && (
                    <p data-testid="endgame-result" className={status === 'success' ? 'text-emerald-300' : 'text-rose-300'}>
                        {t(result, {moves, optimum: exercise.optimum ?? 0})}
                    </p>
                )}
                {result && note}
                {error && <p role="alert" className="text-rose-300">{renderUiMessage(error, t)}</p>}
                <div className="flex flex-wrap gap-2">
                    <button type="button" onClick={reset} data-testid="endgame-reset"
                            className={buttonClasses('secondary', 'md', 'self-start')}>
                        <RotateCcw size={14}/> {t('endgames.again')}
                    </button>
                    {actions}
                </div>
            </div>
            )}
        />
    );
}

/**
 * The offer under a solved exercise that has a pair (task 53.2, content/endgamePairs.ts): the same ending from the
 * other side - hold the draw with the weaker side after a win, win with the stronger side after a held draw.
 */
function OtherSide({exercise}: { exercise: EndgameExercise }) {
    const {t} = useI18n();
    return (
        <div className="flex flex-col gap-2 pt-2" data-testid="endgame-other-side">
            <h2 className="font-bold text-amber-300">{t(exercise.goal === 'draw' ? 'endgames.otherSide.toDraw' : 'endgames.otherSide.toWin')}</h2>
            <ExerciseCard exercise={exercise} done={false} testId={`other-side-${exercise.id}`} headingLevel={3}/>
        </div>
    );
}

/**
 * One exercise of the Learn trainer: its title and goal over EndgamePlay; a solved one is saved to progress, and every
 * finished attempt of a signed-in player goes to the review schedule (task 53.2), whose answer - the day the position
 * comes back - is shown under the result. Only the answer of the latest attempt is shown: an earlier one arriving late
 * is dropped, and an answer about another exercise (the page stays mounted when the player moves to the next one) is
 * never shown. A solved exercise with a pair offers it under the result, signed in or not.
 */
export function EndgameTrainerPage() {
    const {t, date} = useI18n();
    const {exerciseId = ''} = useParams<{ exerciseId: string }>();
    const [nextReview, setNextReview] = useState<{ exerciseId: string; dueAt: string } | null>(null);
    const recorded = useRef(0);
    const [solvedId, setSolvedId] = useState<string | null>(null);
    const exercise = EXERCISES.find((e) => e.id === exerciseId);
    if (!exercise) return <p className="p-4 text-rose-300">{t('learn.notFound')}</p>;
    const solved = () => {
        const token = getToken();
        if (token) saveLessonProgress(token, progressId(exercise.id), {step: 0, steps_total: 1, completed: true}).catch(showFailure('learn.progressNotSaved'));
    };
    const finished = (ok: boolean) => {
        setSolvedId(ok ? exercise.id : null);
        const token = getToken();
        if (!token) return;
        const ticket = ++recorded.current;
        setNextReview(null);
        recordEndgameAttempt(token, exercise.id, ok)
            .then((review) => { if (recorded.current === ticket) setNextReview({exerciseId: exercise.id, dueAt: review.due_at}); })
            .catch(showFailure('learn.progressNotSaved'));
    };
    const pair = solvedId === exercise.id ? EXERCISES.find((e) => e.id === otherSide(exercise.id)) : undefined;
    const note = (
        <>
            {nextReview?.exerciseId === exercise.id && (
                <p className="text-boxwood/85" data-testid="endgame-next-review">{t('endgames.review.next', {date: date(nextReview.dueAt, 'date')})}</p>
            )}
            {pair && <OtherSide exercise={pair}/>}
        </>
    );
    return (
        <div className="contents" data-testid="endgame-trainer">
            <EndgamePlay key={exercise.id} exercise={exercise} levelKey={LEARN_LEVEL_KEY} defaultLevel="perfect" onSolved={solved}
                         onFinished={finished} note={note} column={(
                             <div className="flex flex-col gap-4 text-boxwood-light">
                                 <Link to="/learn/endgames" className="text-sm text-amber-400 hover:underline flex items-center gap-1"><ArrowLeft size={14}/> {t('endgames.title')}</Link>
                                 <div>
                                     <h1 className="text-2xl font-bold text-amber-200">{t(`endgames.items.${exercise.id}` as MessageKey)}</h1>
                                     <p className="text-boxwood/85" data-testid="endgame-goal">{taskText(t, exercise)}</p>
                                 </div>
                             </div>
                         )}/>
        </div>
    );
}
