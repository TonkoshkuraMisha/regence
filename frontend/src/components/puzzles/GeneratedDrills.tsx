// --- FILE: frontend/src/components/puzzles/GeneratedDrills.tsx ---
// Generator exercises (task 13.7): a "kind x piece" matrix and levels 1-3. Each time a new position with the only
// correct move; mate in 2: after the first move the opponent replies. "One minute" mode: the score is kept by the server, three mistakes end
// it, the best score is a personal record for the "kind.piece.level" combination.
// After the answer (except a timed run) the board is free: the position can be played out for both sides (usePositionExplorer).
// Data is services/puzzles.ts (puzzlesApi.drills*, /api/v1/puzzles/drills/*; generation and records are the server,
// src/services/generated_drills.py). Connected from PuzzlesPage in the "drills" mode; the header is passed by the parent.
// Layout: a drill is played on the main board (board/MainBoardLayout.tsx, task 48.40).

import {useCallback, useEffect, useRef, useState} from 'react';
import type {ReactNode} from 'react';
import {Chess} from 'chess.js';
import {ArrowRight, Timer} from 'lucide-react';
import {renderUiMessage, useI18n} from '../../i18n';
import type {UiMessage} from '../../i18n';
import {errorMessage} from '../../services/apiErrors';
import {DRILL_KINDS, DRILL_PIECES, drillSupported, puzzlesApi} from '../../services/puzzles';
import type {DrillKind, DrillPiece, DrillRun, DrillRunResult, DrillView} from '../../services/puzzles';
import {useReleaseHold} from '../../services/releaseCheck';
import {isStale, useRequestEpoch} from '../../services/staleGuard';
import {PuzzleBoard} from './PuzzleBoard';
import {MainBoardLayout} from '../board/MainBoardLayout';
import {ExplorerControls, usePositionExplorer} from './usePositionExplorer';
import {solutionSan} from './puzzleNotation';
import {uciMove} from '../../services/uci';
import {SolutionReplay} from './SolutionReplay';
import type {ReplayView} from './SolutionReplay';
import {quietFailure} from '../../services/failures';
import {COUNTDOWN_TICK_MS, countdownNow, secondsUntil} from '../../services/countdown';
import {buttonClasses} from '../ui/Button';

/** Exercise stage: idle -> loading -> solving -> waiting (waiting for the server or the opponent's reply) -> done. */
type Phase = 'idle' | 'loading' | 'solving' | 'waiting' | 'done';

/** Pause before the opponent's reply to the first move ("mate in 2"), ms. */
const REPLY_DELAY_MS = 400;
/** Pause before the next exercise of a run after the answer, ms. */
const NEXT_DELAY_MS = 700;
/** Piece symbol by the code in the server response (for the exercise label); "x" means any of them. */
const FIGURINES: Record<string, string> = {q: '♕', r: '♖', b: '♗', n: '♘', x: '?'};

interface Props {
    header: ReactNode;
    initialKind?: DrillKind;
    /** "Review with the coach": the exercise position on the free board. */
    onAnalyze?: (fen: string) => void;
}

/** Client error to an interface message: a server code or a generic network error. */
/** Generator exercises: choice of kind, piece and level, single positions and a "one minute" run. */
export function GeneratedDrills({header, initialKind = 'capture', onAnalyze}: Props) {
    const {t} = useI18n();
    const [kind, setKind] = useState<DrillKind>(initialKind);
    const [piece, setPiece] = useState<DrillPiece>('q');
    const [level, setLevel] = useState(1);
    const [drill, setDrill] = useState<DrillView | null>(null);
    const [fen, setFen] = useState(new Chess().fen());
    const [line, setLine] = useState<string[]>([]);
    const [phase, setPhase] = useState<Phase>('idle');
    const [lastMove, setLastMove] = useState<{ from: string; to: string } | null>(null);
    const [mark, setMark] = useState<{ square: string; ok: boolean } | null>(null);
    const [correct, setCorrect] = useState<boolean | null>(null);
    const [solution, setSolution] = useState<string | null>(null);
    // Solution as moves (UCI) for a step-by-step display on the board (task B.3).
    const [solutionLine, setSolutionLine] = useState<string[]>([]);
    const [replay, setReplay] = useState<ReplayView | null>(null);
    const [run, setRun] = useState<DrillRun | null>(null);
    const [secondsLeft, setSecondsLeft] = useState(0);
    const [runResult, setRunResult] = useState<DrillRunResult | null>(null);
    const [records, setRecords] = useState<Record<string, number>>({});
    // A one-minute run in progress is not lost to a new release's reload (task 45.9).
    useReleaseHold(run !== null && runResult === null);
    const [error, setError] = useState<UiMessage | null>(null);
    const timers = useRef<ReturnType<typeof setTimeout>[]>([]);
    // Which exercise the answers belong to (task 45.10): load() advances it, a late answer for the previous one is dropped.
    const epoch = useRequestEpoch();
    const supported = drillSupported(kind, piece);
    const combo = `${kind}.${piece}.${level}`;

    const later = (fn: () => void, ms: number) => {
        timers.current.push(setTimeout(fn, ms));
    };
    useEffect(() => () => timers.current.forEach(clearTimeout), []);
    useEffect(() => {
        puzzlesApi.drillsRecords().then((body) => setRecords(body.records)).catch(quietFailure('drill records'));
    }, []);

    // Free board after the answer (owner's decision 18.11): the player's first move after the answer starts a review from
    // the position on the board; a new exercise resets it. In a timed run
    // there is no review board: the next exercise comes by itself.
    const explorer = usePositionExplorer();
    const exploring = explorer.active && !replay;

    // Stable (only state setters and the explorer's stable stop), so load can name it as a dependency (task 44.10).
    const stopExploring = explorer.stop;
    const present = useCallback((view: DrillView) => {
        setDrill(view);
        setFen(view.fen);
        setLine([]);
        setLastMove(null);
        setMark(null);
        setCorrect(null);
        setSolution(null);
        setSolutionLine([]);
        setReplay(null);
        stopExploring();
        setPhase('solving');
    }, [stopExploring]);

    const load = useCallback(async (inRun = false) => {
        // A new exercise: answers still in flight for the previous one are dropped, its timers stop (task 45.10).
        const mine = epoch.advance();
        timers.current.forEach(clearTimeout);
        timers.current = [];
        setError(null);
        setPhase('loading');
        try {
            if (inRun) {
                const view = epoch.keep(mine, await puzzlesApi.drillsRunNext());
                setRun(view.run);
                present(view);
            } else {
                present(epoch.keep(mine, await puzzlesApi.drillsNext(kind, piece, level)));
            }
        } catch (err) {
            if (isStale(err)) return;                     // a newer load owns the board now
            setError(errorMessage(err, 'common.networkError'));
            setPhase('idle');
        }
    }, [kind, piece, level, epoch, present]);

    const finishRun = useCallback(async () => {
        try {
            const result = await puzzlesApi.drillsRunFinish();
            setRunResult(result);
            setRecords((current) => ({...current, [result.combo]: result.best}));
        } catch (err) {
            setError(errorMessage(err, 'common.networkError'));
        }
        setRun(null);
        setPhase('idle');
    }, []);

    useEffect(() => {
        if (!run) return;
        setSecondsLeft(run.seconds_left);
        // Counted from the deadline, not by ticks (task 45.19): a hidden tab slows its timers down, and a count of
        // ticks then showed more time than the server's clock gives.
        const deadline = countdownNow() + run.seconds_left * 1000;
        const interval = setInterval(() => setSecondsLeft(secondsUntil(deadline)), COUNTDOWN_TICK_MS);
        return () => clearInterval(interval);
    }, [run?.combo, run === null]); // eslint-disable-line react-hooks/exhaustive-deps -- one countdown per run, from its deadline

    useEffect(() => {
        if (run && secondsLeft === 0 && phase !== 'loading') void finishRun();
    }, [secondsLeft]); // eslint-disable-line react-hooks/exhaustive-deps -- finishes once, when the time reaches zero

    const startRun = async () => {
        setError(null);
        setRunResult(null);
        try {
            setRun(await puzzlesApi.drillsRunStart(kind, piece, level));
            await load(true);
        } catch (err) {
            setError(errorMessage(err, 'common.networkError'));
        }
    };

    const play = async (uci: string) => {
        if (phase === 'done' && !run) {
            if (explorer.active) explorer.play(uci);
            else explorer.start(fen, [uci]);
            return;
        }
        if (!drill || phase !== 'solving') return;
        const game = new Chess(fen);
        const move = game.move(uciMove(uci));
        setFen(game.fen());
        setLastMove({from: move.from, to: move.to});
        const moves = [...line, uci];
        const mine = epoch.current();
        setPhase('waiting');
        try {
            const answer = epoch.keep(mine, await puzzlesApi.drillsAnswer(drill.key, moves, run !== null));
            setMark({square: uci.slice(2, 4), ok: answer.correct});
            if (!answer.done && answer.reply) {
                const reply = answer.reply;
                later(() => {
                    const replied = game.move(uciMove(reply));
                    setFen(game.fen());
                    setLastMove({from: replied.from, to: replied.to});
                    setLine([...moves, reply]);
                    setMark(null);
                    setPhase('solving');
                }, REPLY_DELAY_MS);
                return;
            }
            setCorrect(answer.correct);
            setPhase('done');
            if (answer.solution) {
                setSolution(solutionSan(drill.fen, answer.solution));
                setSolutionLine(answer.solution);
            }
            if (answer.run) {
                setRun(answer.run);
                if (answer.run.over) later(() => void finishRun(), NEXT_DELAY_MS);
                else later(() => void load(true), NEXT_DELAY_MS);
            }
        } catch (err) {
            if (isStale(err)) return;                     // the player went on to the next exercise
            setFen(fen);
            setError(errorMessage(err, 'common.networkError'));
            setPhase('solving');
        }
    };

    const status = () => {
        if (!drill) return null;
        if (phase === 'done') {
            return (
                <span className={correct ? 'text-emerald-400' : 'text-rose-400'} data-testid="drill-outcome">
                    {t(correct ? 'puzzles.drills.right' : 'puzzles.drills.wrong')}
                </span>
            );
        }
        if (line.length > 0) return t('puzzles.drills.mateNext');
        return t(`puzzles.drills.tasks.${drill.kind}`);
    };

    // A drill is played on the main board, as a game is (task 48.40): its kind, piece and level on the left, the drill's
    // state, the run and the controls on the right between the player bars.
    return (
        <MainBoardLayout
            testId="generated-drills"
            orientation={drill?.color ?? 'white'}
            board={(sidePx) => (
                <PuzzleBoard sidePx={sidePx} fen={replay?.fen ?? (exploring ? explorer.fen : null) ?? fen} orientation={drill?.color ?? 'white'}
                    interactive={phase === 'solving' || (phase === 'done' && !run && !replay)}
                    lastMove={replay ? replay.lastMove : exploring ? explorer.lastMove : lastMove}
                    mark={replay || exploring ? null : mark}
                    arrows={replay?.arrows} onMove={(uci) => void play(uci)}/>
            )}
            left={(
                <section className="bg-acacia-dark p-3 rounded-md border border-amber-700/40 flex flex-col gap-2 text-sm text-boxwood-light">
                    {header}
                    <p className="text-boxwood/80">{t('puzzles.drills.intro')}</p>

                    <span className="text-xs">{t('puzzles.drills.kind')}</span>
                    <div className="grid grid-cols-2 sm:grid-cols-4 gap-1 text-xs" role="tablist">
                        {DRILL_KINDS.map((k) => (
                            <button key={k} type="button" role="tab" aria-selected={kind === k} data-testid={`drill-kind-${k}`}
                                    disabled={run !== null} onClick={() => setKind(k)}
                                    className={`py-1 rounded border font-bold cursor-pointer disabled:opacity-50 ${kind === k
                                        ? 'bg-amber-800 text-white border-amber-400' : 'bg-black/35 border-amber-900/40'}`}>
                                {t(`puzzles.drills.kinds.${k}`)}
                            </button>
                        ))}
                    </div>
                    <div className="flex flex-wrap items-center gap-1 text-xs">
                        <span>{t('puzzles.drills.piece')}</span>
                        {DRILL_PIECES.map((p) => (
                            <button key={p} type="button" aria-pressed={piece === p} data-testid={`drill-piece-${p}`}
                                    disabled={run !== null} onClick={() => setPiece(p)} title={t(`puzzles.drills.pieces.${p}`)}
                                    className={`w-8 h-8 rounded border text-lg cursor-pointer disabled:opacity-50 ${piece === p
                                        ? 'bg-amber-800 text-white border-amber-400' : 'bg-black/35 border-amber-900/40'}`}>
                                {FIGURINES[p]}
                            </button>
                        ))}
                        <span className="ml-2">{t('puzzles.drills.level')}</span>
                        {[1, 2, 3].map((lv) => (
                            <button key={lv} type="button" aria-pressed={level === lv} data-testid={`drill-level-${lv}`}
                                    disabled={run !== null} onClick={() => setLevel(lv)}
                                    title={t(`puzzles.drills.levels.l${lv as 1 | 2 | 3}`)}
                                    className={`w-8 h-8 rounded border font-bold cursor-pointer disabled:opacity-50 ${level === lv
                                        ? 'bg-amber-800 text-white border-amber-400' : 'bg-black/35 border-amber-900/40'}`}>
                                {lv}
                            </button>
                        ))}
                    </div>
                    {!supported && <p className="text-amber-200 text-xs" data-testid="drill-unsupported">{t('puzzles.drills.unsupported')}</p>}
                </section>
            )}
            right={(
                <div className="flex flex-col gap-2 text-sm text-boxwood-light">
                <div className="text-sm font-bold text-amber-300" role="status" data-testid="drill-status">
                    {status()}
                    {drill?.piece_type && phase === 'solving' && line.length === 0 && (
                        <span className="block text-xs font-normal text-boxwood/80" data-testid="drill-piece-hint">
                            {t('puzzles.drills.withPiece', {piece: `${FIGURINES[drill.piece_type]} ${t(`puzzles.drills.pieces.${drill.piece_type as DrillPiece}`)}`})}
                        </span>
                    )}
                </div>
                    <ExplorerControls explorer={explorer}/>
                    {run ? (
                        <div className="flex items-center justify-between font-mono" data-testid="drill-run">
                            <span>{t('puzzles.timeLeft', {time: `${Math.floor(secondsLeft / 60)}:${String(secondsLeft % 60).padStart(2, '0')}`})}</span>
                            <span>{t('puzzles.score', {score: run.solved})}</span>
                            <span>{'✗'.repeat(run.mistakes)}{'·'.repeat(Math.max(0, 3 - run.mistakes))}</span>
                        </div>
                    ) : (
                        <div className="flex flex-wrap gap-2">
                            <button type="button" onClick={() => void load()} data-testid="drill-next"
                                    disabled={!supported || phase === 'loading' || phase === 'waiting'}
                                    className={buttonClasses('primary', 'md', 'flex gap-1')}>
                                <ArrowRight size={15}/> {t('puzzles.drills.train')}
                            </button>
                            <button type="button" onClick={() => void startRun()} data-testid="drill-timed"
                                    disabled={!supported} title={t('puzzles.drills.timedRules')}
                                    className={buttonClasses('secondary', 'md')}>
                                <Timer size={15}/> {t('puzzles.drills.timed')}
                                <span className="text-[11px]" data-testid="drill-record">{t('puzzles.drills.record', {best: records[combo] ?? 0})}</span>
                            </button>
                        </div>
                    )}
                    {runResult && (
                        <p className="font-bold text-amber-200" data-testid="drill-run-result">
                            {t('puzzles.drills.runOver', {score: runResult.score, best: runResult.best})}
                            {runResult.new_record && ` ${t('puzzles.newRecord')}`}
                        </p>
                    )}
                    {solution && (
                        <p className="text-xs text-boxwood/80" data-testid="drill-solution">{t('puzzles.solution', {moves: solution})}</p>
                    )}
                    {phase === 'done' && drill && !run && (
                        <SolutionReplay key={drill.key} startFen={drill.fen} onShow={setReplay} onAnalyze={onAnalyze}
                                        lines={solutionLine.length > 0
                                            ? [{id: 'solution', label: t('puzzles.review.solution'), moves: solutionLine, color: 'green'}]
                                            : []}/>
                    )}
                    {error && <p className="text-rose-300" role="alert">{renderUiMessage(error, t)}</p>}
                </div>
            )}
        />
    );
}
