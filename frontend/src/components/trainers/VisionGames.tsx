// --- FILE: frontend/src/components/trainers/VisionGames.tsx ---
// Board-vision trainer games (task 16.5). Each reports the attempt result via onFinish(score, mistakes).
// * PathGame - "Quiet Path" and "Knight Route": ROUNDS positions in a row, move the piece to the target without stepping under attack.
// * ForkGame - "Double Strike": within FORK_SECONDS find as many knight-fork squares as possible (by clicking a square).
// * TailGame - "Tail": the piece collects pawns and a tail grows behind it; score is 10 per pawn eaten, rules are in trainers/tail.ts.
// Rules and tasks are in trainers/vision.ts; a move is validated the same way as in the primer (starsMove from content/basics/rules.ts). Launched from TrainersPage.tsx.
// Layout: each game is played on the main board (board/MainBoardLayout.tsx, task 48.40).

import {useEffect, useMemo, useRef, useState} from 'react';
import {useI18n} from '../../i18n';
import type {MessageKey} from '../../i18n';
import {starsMove} from '../../content/basics/rules';
import {forkCount, forkLevel, isSafe, knightTargets, pathLevel, pathScore} from '../../trainers/vision';
import {boardFen, legalMoves, newGame, step} from '../../trainers/tail';
import {PuzzleBoard} from '../puzzles/PuzzleBoard';
import {MainBoardLayout} from '../board/MainBoardLayout';
import type {TrainerGameProps} from './trainerGame';

/** Positions in a single PathGame attempt. */
export const ROUNDS = 5;
/** Duration of a ForkGame attempt, in seconds. */
export const FORK_SECONDS = 60;

/** Pause before the next position in "Path" (ms): shows that the target was captured. */
const NEXT_ROUND_MS = 400;

/**
 * Score per position is pathScore(moves, par); in "Knight Route" exceeding par gives 0 points and a mistake. A wrong move is a mistake and
 * the position does not change. The next position opens NEXT_ROUND_MS after the target is captured.
 */
export function PathGame({kind, level, seed, onFinish}: TrainerGameProps & { kind: 'quiet' | 'knight' }) {
    const {t} = useI18n();
    const [round, setRound] = useState(0);
    const puzzle = useMemo(() => pathLevel(kind, level, seed + round), [kind, level, seed, round]);
    const [fen, setFen] = useState(puzzle.fen);
    const [hero, setHero] = useState(puzzle.hero);
    const [moves, setMoves] = useState(0);
    const [total, setTotal] = useState(0);
    const [mistakes, setMistakes] = useState(0);
    const [feedback, setFeedback] = useState<MessageKey | null>(null);
    const [last, setLast] = useState<{ from: string; to: string } | null>(null);

    useEffect(() => {
        setFen(puzzle.fen);
        setHero(puzzle.hero);
        setMoves(0);
        setLast(null);
    }, [puzzle]);

    const onMove = (uci: string) => {
        const verdict = starsMove(fen, hero, uci, new Set([puzzle.target]));
        if ('reason' in verdict) {
            setMistakes((m) => m + 1);
            setFeedback(`basics.feedback.${verdict.reason}`);
            return;
        }
        setFeedback(null);
        const made = moves + 1;
        setFen(verdict.fen);
        setHero(verdict.to);
        setLast({from: uci.slice(0, 2), to: verdict.to});
        setMoves(made);
        if (verdict.to !== puzzle.target) return;
        const points = kind === 'knight' && made > puzzle.par ? 0 : pathScore(made, puzzle.par);
        const sum = total + points;
        setTotal(sum);
        if (kind === 'knight' && made > puzzle.par) setMistakes((m) => m + 1);
        if (round + 1 >= ROUNDS) onFinish(sum, mistakes + (kind === 'knight' && made > puzzle.par ? 1 : 0));
        else window.setTimeout(() => setRound((r) => r + 1), NEXT_ROUND_MS);
    };

    return (
        <MainBoardLayout
            testId={`path-game-${kind}`}
            orientation="white"
            board={(sidePx) => (
                <PuzzleBoard sidePx={sidePx} fen={fen} orientation="white" interactive onMove={onMove} lastMove={last} stars={[puzzle.target]}/>
            )}
            left={null}
            right={(
                <div className="min-w-0 text-boxwood-light flex flex-col gap-2 text-sm">
                    <p className="text-amber-200">{t(kind === 'knight' ? 'trainers.knight_route.task' : 'trainers.quiet_path.task')}</p>
                    <p data-testid="path-progress">{t('trainers.round', {n: round + 1, total: ROUNDS})} · {t('trainers.moves', {moves, par: puzzle.par})}</p>
                    <p className="text-xs text-boxwood/70">{t('trainers.score', {score: total})} · {t('trainers.mistakes', {n: mistakes})}</p>
                    {feedback && <p role="status" className="text-rose-300" data-testid="path-feedback">{t(feedback)}</p>}
                </div>
            )}
        />
    );
}

/** Fork squares within FORK_SECONDS: 10 points per square found; the miss type (not a knight move, no fork, square under attack) determines the hint. */
export function ForkGame({level, seed, onFinish}: TrainerGameProps) {
    const {t} = useI18n();
    const [round, setRound] = useState(0);
    const puzzle = useMemo(() => forkLevel(level, seed + round), [level, seed, round]);
    const [solved, setSolved] = useState(0);
    const [mistakes, setMistakes] = useState(0);
    const [left, setLeft] = useState(FORK_SECONDS);
    const [feedback, setFeedback] = useState<MessageKey | null>(null);
    const finished = useRef(false);

    useEffect(() => {
        const started = Date.now();
        const id = window.setInterval(() => setLeft(Math.max(0, FORK_SECONDS - Math.floor((Date.now() - started) / 1000))), 250);
        return () => window.clearInterval(id);
    }, []);

    useEffect(() => {
        if (left > 0 || finished.current) return;
        finished.current = true;
        onFinish(solved * 10, mistakes);
    }, [left]); // eslint-disable-line react-hooks/exhaustive-deps -- reports the result once, when the time is up

    const onSquare = (square: string) => {
        if (left === 0) return;
        if (puzzle.answers.includes(square)) {
            setSolved((n) => n + 1);
            setFeedback(null);
            setRound((r) => r + 1);
            return;
        }
        setMistakes((n) => n + 1);
        const reachable = knightTargets(puzzle.knight).includes(square);
        setFeedback(!reachable ? 'trainers.double_strike.notKnightMove'
            : forkCount(puzzle.fen, square) < 2 ? 'trainers.double_strike.notFork'
                : !isSafe(puzzle.fen, square) ? 'trainers.double_strike.unsafe' : 'trainers.double_strike.notFork');
    };

    return (
        <MainBoardLayout
            testId="fork-game"
            orientation="white"
            board={(sidePx) => (
                <PuzzleBoard sidePx={sidePx} fen={puzzle.fen} orientation="white" interactive={left > 0} onMove={() => undefined} onSquare={onSquare}
                             highlights={[puzzle.knight]}/>
            )}
            left={null}
            right={(
                <div className="min-w-0 text-boxwood-light flex flex-col gap-2 text-sm">
                    <p className="text-amber-200">{t(puzzle.safeOnly ? 'trainers.double_strike.taskSafe' : 'trainers.double_strike.task')}</p>
                    <p className="font-mono text-2xl text-amber-300" data-testid="fork-clock">{left}</p>
                    <p data-testid="fork-solved">{t('trainers.double_strike.solved', {n: solved})} · {t('trainers.mistakes', {n: mistakes})}</p>
                    {feedback && <p role="status" className="text-rose-300" data-testid="fork-feedback">{t(feedback)}</p>}
                </div>
            )}
        />
    );
}

/** "Tail": score is 10 per pawn eaten; the attempt can be ended early (stop). */
export function TailGame({level, seed, onFinish}: TrainerGameProps) {
    const {t} = useI18n();
    const [state, setState] = useState(() => newGame(level, seed));
    const [mistakes, setMistakes] = useState(0);
    const finished = useRef(false);

    useEffect(() => {
        if (!state.over || finished.current) return;
        finished.current = true;
        onFinish(state.eaten * 10, mistakes);
    }, [state.over]); // eslint-disable-line react-hooks/exhaustive-deps -- reports the result once, when the game is over

    const onSquare = (square: string) => {
        if (state.over) return;
        const next = step(state, square);
        if (next) setState(next);
        else setMistakes((n) => n + 1);
    };

    const stop = () => {
        if (finished.current) return;
        finished.current = true;
        onFinish(state.eaten * 10, mistakes);
    };

    return (
        <MainBoardLayout
            testId="tail-game"
            orientation="white"
            board={(sidePx) => (
                <PuzzleBoard sidePx={sidePx} fen={boardFen(state)} orientation="white" interactive={!state.over} onMove={() => undefined}
                             onSquare={onSquare} highlights={[state.head]}/>
            )}
            left={null}
            right={(
                <div className="min-w-0 text-boxwood-light flex flex-col gap-2 text-sm">
                    <p className="text-amber-200">{t('trainers.tail.task')}</p>
                    <p data-testid="tail-score">{t('trainers.tail.eaten', {n: state.eaten})} · {t('trainers.tail.length', {n: state.tail.length})}</p>
                    <p className="text-xs text-boxwood/70">{t('trainers.tail.movesLeft', {n: legalMoves(state).length})} · {t('trainers.mistakes', {n: mistakes})}</p>
                    {state.over && <p className="text-rose-300" data-testid="tail-over">{t('trainers.tail.over')}</p>}
                    {!state.over && (
                        <button type="button" onClick={stop} className="self-start text-amber-400 hover:underline">{t('trainers.tail.stop')}</button>
                    )}
                </div>
            )}
        />
    );
}
