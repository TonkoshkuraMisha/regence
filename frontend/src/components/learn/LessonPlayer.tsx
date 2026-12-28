// --- FILE: frontend/src/components/learn/LessonPlayer.tsx ---
// School lesson player (task 14.1): lesson steps (an explanation, a demonstration, "find the move", a multiple-choice question), then
// an exam of control questions. A question counts in the exam if it was answered on the first attempt.
// The player does not go to the network: the lesson (Lesson, content/lessons/format.ts) comes from LearnPage.tsx, progress is reported by onStep and onFinish.
// Under a step stand the glossary terms the lesson teaches (LessonTerms.tsx, content/glossary.ts), each opening in place; not in
// the exam.
// Layout: the lesson is played on the main board (board/MainBoardLayout.tsx, task 48.40): its text on the left, the
// task and buttons on the right.

import {useCallback, useEffect, useRef, useState} from 'react';
import {Chess} from 'chess.js';
import {useI18n} from '../../i18n';
import {PuzzleBoard} from '../puzzles/PuzzleBoard';
import {MainBoardLayout} from '../board/MainBoardLayout';
import type {BoardArrow} from '../puzzles/PuzzleBoard';
import {localized} from '../../content/lessons';
import type {ChoiceStep, DemoAction, FindMoveStep, Lesson, QuestionStep, Step} from '../../content/lessons/format';
import {buttonClasses} from '../ui/Button';
import {uciMove, uciSquares} from '../../services/uci';
import {LessonTerms} from './LessonTerms';
import {AnswerMark} from '../ui/AnswerMark';

/** Pause (ms) after a move in a "demonstration": the move can be seen before the next action goes. */
export const DEMO_MOVE_MS = 600;
/** Pause (ms) before the opponent's reply move in a "find the move" step. */
export const REPLY_DELAY_MS = 600;

/** Exam result: how many questions were solved on the first attempt and how many in total. */
export interface LessonResult {
    examScore: number;
    examTotal: number;
}

export interface LessonPlayerProps {
    lesson: Lesson;
    /** Which step to start from (resuming a lesson). */
    initialStep?: number;
    /** The player reached step step (a zero-based number). */
    onStep?: (step: number) => void;
    /** The lesson and the exam are completed. */
    onFinish?: (result: LessonResult) => void;
    /** Buttons under the lesson result (next lesson, all courses). */
    finishActions?: React.ReactNode;
    /** The page's own line (the way back to the courses, a save error): above the lesson in the left column, above the exam's intro and result. */
    before?: React.ReactNode;
}

/** Lesson phase: steps -> exam intro -> exam -> result. */
type Phase = 'steps' | 'examIntro' | 'exam' | 'done';

/** What is drawn on the board now: position, arrows, highlight, the piece "ghost" and the last move. */
interface BoardState {
    fen: string;
    arrows: BoardArrow[];
    highlights: string[];
    ghost: { square: string; piece: string } | null;
    lastMove: { from: string; to: string } | null;
}

/** Initial board state of a step; without a position in the step, the starting setup. */
function boardOf(step: Step | QuestionStep): BoardState {
    return {
        fen: ('fen' in step && step.fen) || new Chess().fen(),
        arrows: step.arrows ?? [],
        highlights: step.highlights ?? [],
        ghost: step.ghost ?? null,
        lastMove: null,
    };
}

/**
 * Side at the bottom: the one set by the step; for "find the move", the side to move in the step's STARTING position;
 * otherwise White. The current position is deliberately not used: after the player's move it is the opponent's turn,
 * and the board would turn over for the reply and back again.
 */
function orientationOf(step: Step): 'white' | 'black' {
    if (step.orientation) return step.orientation;
    if (step.type === 'find_move') return boardOf(step).fen.split(' ')[1] === 'b' ? 'black' : 'white';
    return 'white';
}

/** Performs the move uci (with promotion if given) and returns the new position and the move squares. */
function apply(fen: string, uci: string): { fen: string; from: string; to: string } {
    const game = new Chess(fen);
    game.move(uciMove(uci));
    return {fen: game.fen(), from: uci.slice(0, 2), to: uci.slice(2, 4)};
}

/**
 * Player: steps in turn, then the exam. A hint or a wrong move deprives a question of credit (firstTry); all the timers
 * of the demonstration and the answer live in timers and are reset on a step change and on unmount.
 */
export function LessonPlayer({lesson, initialStep = 0, onStep, onFinish, finishActions, before}: LessonPlayerProps) {
    const {t, tp, language} = useI18n();
    const [phase, setPhase] = useState<Phase>('steps');
    const [index, setIndex] = useState(() => Math.min(initialStep, lesson.steps.length - 1));
    const [examScore, setExamScore] = useState(0);

    const step: Step | null = phase === 'steps' ? lesson.steps[index] : phase === 'exam' ? lesson.exam[index] : null;

    // --- state of the current step -------------------------------------------------------------------
    const [board, setBoard] = useState<BoardState>(() => boardOf(lesson.steps[Math.min(initialStep, lesson.steps.length - 1)]));
    const [taskIndex, setTaskIndex] = useState(0);
    const [feedback, setFeedback] = useState<{ text: string; ok: boolean } | null>(null);
    const [solved, setSolved] = useState(false);
    const [waiting, setWaiting] = useState(false);
    const [hint, setHint] = useState<{ from: string; to: string | null } | null>(null);
    const [chosen, setChosen] = useState<number | null>(null);
    const [firstTry, setFirstTry] = useState(true);
    const [demoRun, setDemoRun] = useState(0);
    const [demoDone, setDemoDone] = useState(false);
    const timers = useRef<ReturnType<typeof setTimeout>[]>([]);

    const clearTimers = () => {
        timers.current.forEach(clearTimeout);
        timers.current = [];
    };
    const later = (fn: () => void, ms: number) => {
        timers.current.push(setTimeout(fn, ms));
    };

    // A new step means a new board and the answer reset.
    useEffect(() => {
        clearTimers();
        if (!step) return;
        setBoard(boardOf(step));
        setTaskIndex(0);
        setFeedback(null);
        setSolved(step.type === 'text');
        setWaiting(false);
        setHint(null);
        setChosen(null);
        setFirstTry(true);
        setDemoDone(step.type !== 'demo');
        return clearTimers;
    }, [phase, index]); // eslint-disable-line react-hooks/exhaustive-deps -- resets the step state once per step

    // Report of the furthest step.
    useEffect(() => {
        if (phase === 'steps') onStep?.(index);
    }, [phase, index]); // eslint-disable-line react-hooks/exhaustive-deps -- reports each step once

    // Demonstration: actions in turn.
    useEffect(() => {
        if (!step || step.type !== 'demo') return;
        clearTimers();
        setBoard(boardOf(step));
        setDemoDone(false);
        let fen = step.fen;
        let delay = 300;
        const schedule = (action: DemoAction) => {
            switch (action.do) {
                case 'move': {
                    const moved = apply(fen, action.uci);
                    fen = moved.fen;
                    // A move clears the highlight: it showed which piece would move.
                    later(() => setBoard((b) => ({...b, fen: moved.fen, lastMove: {from: moved.from, to: moved.to}, highlights: []})), delay);
                    delay += DEMO_MOVE_MS;
                    break;
                }
                case 'arrow':
                    later(() => setBoard((b) => ({...b, arrows: [...b.arrows, {from: action.from, to: action.to, color: action.color}]})), delay);
                    delay += 250;
                    break;
                case 'highlight':
                    later(() => setBoard((b) => ({...b, highlights: action.squares})), delay);
                    break;
                case 'ghost':
                    later(() => setBoard((b) => ({...b, ghost: {square: action.square, piece: action.piece}})), delay);
                    break;
                case 'place': {
                    const game = new Chess(fen);
                    game.put({color: action.piece[0] as 'w' | 'b', type: action.piece[1].toLowerCase() as 'p'}, action.square as never);
                    const placed = game.fen();
                    fen = placed;
                    later(() => setBoard((b) => ({...b, fen: placed, ghost: null})), delay);
                    delay += 300;
                    break;
                }
                case 'clear':
                    later(() => setBoard((b) => ({...b, arrows: [], highlights: [], ghost: null})), delay);
                    break;
                case 'pause':
                    delay += action.ms;
                    break;
            }
        };
        step.actions.forEach(schedule);
        later(() => setDemoDone(true), delay);
        return clearTimers;
    }, [step, demoRun]); // eslint-disable-line react-hooks/exhaustive-deps -- plays a demo once per step or replay

    // --- answers -------------------------------------------------------------------------------------
    const onMove = useCallback((uci: string) => {
        if (!step || step.type !== 'find_move' || solved || waiting) return;
        const task = step.line[taskIndex];
        const isCorrect = task.answers.includes(uci) || task.answers.includes(uci.slice(0, 4));
        if (!isCorrect) {
            setFirstTry(false);
            const special = task.wrong?.[uci] ?? task.wrong?.[uci.slice(0, 4)];
            setFeedback({text: special ? localized(special, language) : t('learn.wrongMove'), ok: false});
            return;
        }
        const moved = apply(board.fen, uci);
        setHint(null);
        setBoard((b) => ({...b, fen: moved.fen, lastMove: {from: moved.from, to: moved.to}, arrows: [], highlights: []}));
        setFeedback({text: task.correct ? localized(task.correct, language) : t('learn.correct'), ok: true});
        const last = taskIndex === step.line.length - 1;
        if (task.reply) {
            setWaiting(true);
            const reply = apply(moved.fen, task.reply);
            later(() => {
                setBoard((b) => ({...b, fen: reply.fen, lastMove: {from: reply.from, to: reply.to}}));
                setWaiting(false);
                if (last) setSolved(true);
                else setTaskIndex((i) => i + 1);
            }, REPLY_DELAY_MS);
        } else if (last) {
            setSolved(true);
        } else {
            setTaskIndex((i) => i + 1);
        }
    }, [step, solved, waiting, taskIndex, board.fen, language, t]);

    const choose = (option: number) => {
        if (!step || step.type !== 'choice' || solved) return;
        const picked = step.options[option];
        setChosen(option);
        if (!picked.correct) setFirstTry(false);
        else setSolved(true);
        const fallback = picked.correct ? t('learn.correct') : t('learn.wrongMove');
        setFeedback({text: picked.feedback ? localized(picked.feedback, language) : fallback, ok: Boolean(picked.correct)});
    };

    const showHint = () => {
        if (!step || step.type !== 'find_move') return;
        const answer = step.line[taskIndex].answers[0];
        setFirstTry(false);
        setHint((current) => current ? uciSquares(answer) : {from: answer.slice(0, 2), to: null});
    };

    // --- transitions ---------------------------------------------------------------------------------
    const next = () => {
        if (phase === 'steps') {
            if (index < lesson.steps.length - 1) setIndex(index + 1);
            else setPhase('examIntro');
        } else if (phase === 'exam') {
            const score = examScore + (firstTry ? 1 : 0);
            setExamScore(score);
            if (index < lesson.exam.length - 1) {
                setIndex(index + 1);
            } else {
                setPhase('done');
                onFinish?.({examScore: score, examTotal: lesson.exam.length});
            }
        }
    };

    const startExam = () => {
        setExamScore(0);
        setIndex(0);
        setPhase('exam');
    };

    const restart = () => {
        setExamScore(0);
        setIndex(0);
        setPhase('steps');
    };

    const title = localized(lesson.title, language);

    if (phase === 'examIntro' || phase === 'done') {
        // The page's part (the way back, the save error) stands above these screens too: the save of a finished lesson
        // is the one whose failure matters most.
        return (
            <div className="max-w-xl mx-auto flex flex-col gap-3">
            {before}
            <div className="bg-acacia p-5 rounded-lg border border-acacia-light/70 text-boxwood-light flex flex-col gap-3"
                 data-testid={phase === 'done' ? 'lesson-done' : 'lesson-exam-intro'}>
                <h1 className="text-xl font-bold text-amber-200">{title}</h1>
                {phase === 'examIntro' ? (
                    <>
                        <h2 className="font-bold">{t('learn.examTitle')}</h2>
                        <p>{tp('learn.examIntro', lesson.exam.length)}</p>
                        <button type="button" onClick={startExam}
                                className={buttonClasses('primary', 'lg', 'self-start')}>
                            {t('learn.startExam')}
                        </button>
                    </>
                ) : (
                    <>
                        <p className="text-lg" data-testid="lesson-exam-result">
                            {t('learn.examResult', {score: examScore, total: lesson.exam.length})}
                        </p>
                        <div className="flex flex-wrap gap-2">
                            {finishActions}
                            <button type="button" onClick={restart}
                                    className={buttonClasses('secondary', 'lg')}>
                                {t('learn.review')}
                            </button>
                        </div>
                    </>
                )}
            </div>
            </div>
        );
    }

    if (!step) return null;
    const total = phase === 'steps' ? lesson.steps.length : lesson.exam.length;
    const counter = phase === 'steps'
        ? t('learn.stepOf', {current: index + 1, total})
        : t('learn.examQuestion', {current: index + 1, total});
    const canGoNext = phase === 'steps' ? (step.type === 'text' || step.type === 'demo' || solved) : solved;
    const isLastStep = phase === 'steps' && index === lesson.steps.length - 1;
    const interactive = step.type === 'find_move' && !solved && !waiting;

    // A lesson is played on the main board, as a game is (task 48.40): the lesson's text on the left, the task, the
    // answers and the step buttons on the right between the player bars.
    return (
        <MainBoardLayout
            testId="lesson-player"
            orientation={orientationOf(step)}
            board={(sidePx) => (
                <PuzzleBoard
                    sidePx={sidePx}
                    fen={board.fen}
                    orientation={orientationOf(step)}
                    interactive={interactive}
                    lastMove={board.lastMove}
                    hint={hint}
                    arrows={board.arrows}
                    highlights={board.highlights}
                    ghost={board.ghost}
                    onMove={onMove}
                />
            )}
            left={(
                <div className="flex flex-col gap-3 text-boxwood-light">
                    {before}
                    <div className="flex items-baseline justify-between gap-2">
                        <h1 className="text-lg font-bold text-amber-200">{phase === 'exam' ? `${title} · ${t('learn.examTitle')}` : title}</h1>
                        <span className="text-xs font-mono text-boxwood/70" data-testid="lesson-counter">{counter}</span>
                    </div>
                    <p className="leading-relaxed" data-testid="lesson-text">{localized(step.text, language)}</p>
                    {phase === 'steps' && <LessonTerms lessonId={lesson.id}/>}
                </div>
            )}
            right={(
                <div className="flex flex-col gap-3 text-boxwood-light">
                    {step.type === 'find_move' && !solved && (
                        <p className="text-amber-300 text-sm">
                            {waiting ? t('learn.opponentReplies') : taskIndex > 0 ? t('learn.playOn') : t('learn.yourMove')}
                        </p>
                    )}
                    {step.type === 'choice' && (
                        <ChoiceOptions step={step} chosen={chosen} solved={solved} onChoose={choose}/>
                    )}
                    {feedback && (
                        <p role="status" data-testid="lesson-feedback"
                           className={`text-sm p-2 rounded border ${feedback.ok ? 'border-emerald-600/60 bg-emerald-950/40 text-emerald-200' : 'border-rose-600/60 bg-rose-950/40 text-rose-200'}`}>
                            <AnswerMark verdict={feedback.ok ? 'right' : 'wrong'}/>{feedback.text}
                        </p>
                    )}
                    {step.type === 'find_move' && hint && (step as FindMoveStep).hint && (
                        <span className="text-xs text-sky-200">{localized((step as FindMoveStep).hint, language)}</span>
                    )}
                    <div className="flex flex-wrap gap-2 pt-2">
                        {phase === 'steps' && index > 0 && (
                            <button type="button" onClick={() => setIndex(index - 1)}
                                    className={buttonClasses('secondary', 'md')}>
                                {t('learn.back')}
                            </button>
                        )}
                        {step.type === 'demo' && (
                            <button type="button" onClick={() => setDemoRun((n) => n + 1)} disabled={!demoDone}
                                    className={buttonClasses('secondary', 'md')}>
                                {t('learn.replay')}
                            </button>
                        )}
                        {step.type === 'find_move' && !solved && (step as FindMoveStep).hint !== undefined && (
                            <button type="button" onClick={showHint}
                                    className="px-3 py-1.5 rounded-md bg-black/40 border border-sky-700/60 hover:bg-black/60 cursor-pointer">
                                {t('learn.hint')}
                            </button>
                        )}
                        <button type="button" onClick={next} disabled={!canGoNext}
                                className={buttonClasses('primary', 'lg', 'ml-auto')}>
                            {isLastStep ? t('learn.finish') : t('learn.next')}
                        </button>
                    </div>
                </div>
            )}
        />
    );
}

/** Answer options of a question: the chosen one is coloured correct or incorrect, after a correct choice the buttons are locked. */
function ChoiceOptions({step, chosen, solved, onChoose}: {
    step: ChoiceStep;
    chosen: number | null;
    solved: boolean;
    onChoose: (i: number) => void;
}) {
    const {language} = useI18n();
    const options = step.options;
    return (
        <div className="flex flex-col gap-1.5" role="group">
            {options.map((option, i) => {
                const picked = chosen === i;
                const tone = picked ? (option.correct ? 'border-emerald-500 bg-emerald-900/40' : 'border-rose-500 bg-rose-900/40')
                    : 'border-amber-800/50 bg-black/30 hover:bg-black/50';
                return (
                    <button key={i} type="button" disabled={solved} onClick={() => onChoose(i)}
                            className={`text-left px-3 py-2 rounded-md border ${tone} disabled:cursor-default cursor-pointer`}>
                        <AnswerMark verdict={picked ? (option.correct ? 'right' : 'wrong') : null}/>
                        {localized(option.text, language)}
                    </button>
                );
            })}
        </div>
    );
}
