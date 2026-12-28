// --- FILE: frontend/src/components/puzzles/DefenseTrainer.tsx ---
// Defence exercises (task 13.6), section I of the theme catalog:
// * "What is threatened?": first show the opponent's threat (its piece that attacks, or the attacked square), then defend;
// * "Don't blunder": of three natural moves choose the only one that does not lose;
// * "Only defence": database puzzles with a defence tag, driven by the theme training (onDefensiveMove).
// The threat and the correct moves come from the server only after the answer.
// After the answer the board is free (owner's decision 18.11): the position can be played out for both sides (usePositionExplorer).
// Data is services/puzzles.ts (puzzlesApi.defense*, /api/v1/puzzles/defense/*; rules are src/services/defense_drills.py).
// Connected from PuzzlesPage in the "defense" mode; the page header and the jump to a theme are passed by the parent.
// Layout: a drill is played on the main board (board/MainBoardLayout.tsx, task 48.40).

import {useCallback, useState} from 'react';
import type {ReactNode} from 'react';
import {Chess} from 'chess.js';
import {ArrowRight, Eye, ShieldAlert, ShieldCheck} from 'lucide-react';
import {renderUiMessage, useI18n} from '../../i18n';
import type {UiMessage} from '../../i18n';
import {errorMessage} from '../../services/apiErrors';
import {puzzlesApi} from '../../services/puzzles';
import type {DefenseAnswer, DefenseDrillView, DefenseKind, DefenseThreatResponse} from '../../services/puzzles';
import {themeText} from '../../services/themes';
import {PuzzleBoard} from './PuzzleBoard';
import {MainBoardLayout} from '../board/MainBoardLayout';
import {ExplorerControls, usePositionExplorer} from './usePositionExplorer';
import {sanMoves} from './puzzleNotation';
import {SolutionReplay} from './SolutionReplay';
import type {ReplayLine, ReplayView} from './SolutionReplay';
import {buttonClasses} from '../ui/Button';
import {uciMove, uciSquares} from '../../services/uci';
import {AnswerMark} from '../ui/AnswerMark';

/** Exercise stage: idle -> loading -> threat (only "What is threatened?") -> move -> waiting (waiting for the server) -> done. */
type Phase = 'idle' | 'loading' | 'threat' | 'move' | 'waiting' | 'done';

interface Props {
    /** Puzzle page header (heading, profile, mode switcher). */
    header: ReactNode;
    initialKind?: DefenseKind;
    /** "Only defence": theme training with the defensive_move theme. */
    onDefensiveMove: () => void;
    /** "Review with the coach": the exercise position on the free board. */
    onAnalyze?: (fen: string) => void;
}

/** Client error to an interface message: a server code or a generic network error. */
/** Defence exercises: "What is threatened?", "Don't blunder", "Only defence"; the correct moves come after the answer. */
export function DefenseTrainer({header, initialKind = 'threat', onDefensiveMove, onAnalyze}: Props) {
    const {t} = useI18n();
    const [kind, setKind] = useState<DefenseKind>(initialKind);
    const [drill, setDrill] = useState<DefenseDrillView | null>(null);
    const [fen, setFen] = useState(new Chess().fen());
    const [phase, setPhase] = useState<Phase>('idle');
    const [threat, setThreat] = useState<DefenseThreatResponse | null>(null);
    const [answer, setAnswer] = useState<DefenseAnswer | null>(null);
    const [played, setPlayed] = useState<{ from: string; to: string } | null>(null);
    const [mark, setMark] = useState<{ square: string; ok: boolean } | null>(null);
    const [error, setError] = useState<UiMessage | null>(null);
    // Review after the answer (task B.3): a line on the board instead of the exercise position.
    const [replay, setReplay] = useState<ReplayView | null>(null);
    // Free board after the answer (owner's decision 18.11): the player's first move after the answer starts a review from
    // the position on the board; a new exercise resets it.
    const explorer = usePositionExplorer();
    const exploring = explorer.active && !replay;
    const stopExplorer = explorer.stop;

    const load = useCallback(async (nextKind: DefenseKind) => {
        setError(null);
        setPhase('loading');
        try {
            const view = await puzzlesApi.defenseNext(nextKind);
            setDrill(view);
            setFen(view.fen);
            setThreat(null);
            setAnswer(null);
            setPlayed(null);
            setMark(null);
            setReplay(null);
            stopExplorer();
            setPhase(view.kind === 'threat' ? 'threat' : 'move');
        } catch (err) {
            setError(errorMessage(err, 'common.networkError'));
            setPhase('idle');
        }
    }, [stopExplorer]);

    const chooseKind = (next: DefenseKind) => {
        setKind(next);
        void load(next);
    };

    const pickThreat = async (square: string) => {
        if (!drill || phase !== 'threat') return;
        setPhase('waiting');
        try {
            const body = await puzzlesApi.defenseThreat(drill.id, square);
            setThreat(body);
            setMark({square, ok: body.correct});
            setPhase('move');
        } catch (err) {
            setError(errorMessage(err, 'common.networkError'));
            setPhase('threat');
        }
    };

    const play = async (uci: string) => {
        if (phase === 'done') {
            if (explorer.active) explorer.play(uci);
            else explorer.start(fen, [uci]);
            return;
        }
        if (!drill || phase !== 'move') return;
        const game = new Chess(drill.fen);
        const move = game.move(uciMove(uci));
        setFen(game.fen());
        setPlayed({from: move.from, to: move.to});
        setPhase('waiting');
        try {
            const body = await puzzlesApi.defenseAnswer(drill.id, uci);
            setAnswer(body);
            setMark({square: uci.slice(2, 4), ok: body.correct});
            setPhase('done');
        } catch (err) {
            setFen(drill.fen);
            setPlayed(null);
            setError(errorMessage(err, 'common.networkError'));
            setPhase('move');
        }
    };

    const threatSan = drill && threat ? sanMoves(nullMoveFen(drill.fen), [threat.threat])[0] : '';
    const threatSquares = threat ? uciSquares(threat.threat) : null;
    const motifs = (answer?.motifs ?? threat?.motifs ?? []).filter((code) => code !== 'defensive_move');
    const training = answer?.training ?? null;
    const goodSan = drill && answer ? answer.good.map((uci) => sanMoves(drill.fen, [uci])[0]).join(', ') : '';
    const replayLines: ReplayLine[] = drill && answer ? [
        ...Object.entries(answer.refutations).map(([move, reply]): ReplayLine => ({
            id: `refutation-${move}`, label: t('puzzles.review.refutation', {move: sanMoves(drill.fen, [move])[0]}),
            moves: [move, reply], color: 'red',
        })),
        ...answer.good.slice(0, 1).map((move): ReplayLine => ({
            id: 'good', label: t('puzzles.review.good', {move: sanMoves(drill.fen, [move])[0]}), moves: [move], color: 'green',
        })),
    ] : [];

    // A drill is played on the main board, as a game is (task 48.40): the kind and its rules on the left, the drill's
    // state, answers and controls on the right between the player bars.
    return (
        <MainBoardLayout
            testId="defense-trainer"
            orientation={drill?.color ?? 'white'}
            board={(sidePx) => (
                <PuzzleBoard sidePx={sidePx} fen={replay?.fen ?? (exploring ? explorer.fen : null) ?? fen} orientation={drill?.color ?? 'white'}
                    interactive={phase === 'threat' || (phase === 'move' && drill?.kind === 'threat') || (phase === 'done' && !replay)}
                    lastMove={replay ? replay.lastMove : exploring ? explorer.lastMove : played}
                    hint={replay || exploring ? null : threatSquares}
                    mark={replay || exploring ? null : mark} arrows={replay?.arrows}
                    onMove={(uci) => void play(uci)}
                    onSquare={phase === 'threat' ? (square) => void pickThreat(square) : undefined}/>
            )}
            left={(
                <section className="bg-acacia-dark p-3 rounded-md border border-amber-700/40 flex flex-col gap-2 text-sm text-boxwood-light">
                    {header}
                    <p className="text-boxwood/80">{t('puzzles.defense.intro')}</p>
                    <div className="grid grid-cols-1 sm:grid-cols-3 gap-1.5 text-xs" role="tablist">
                        {(['threat', 'blunder'] as const).map((k) => (
                            <button key={k} type="button" role="tab" aria-selected={kind === k}
                                    data-testid={`defense-kind-${k}`} title={t(`puzzles.defense.kindHints.${k}`)}
                                    onClick={() => chooseKind(k)}
                                    className={`py-1.5 px-2 rounded border font-bold cursor-pointer flex items-center justify-center gap-1 ${kind === k
                                        ? 'bg-amber-800 text-white border-amber-400' : 'bg-black/35 border-amber-900/40'}`}>
                                {k === 'threat' ? <Eye size={13}/> : <ShieldAlert size={13}/>}
                                {t(`puzzles.defense.kinds.${k}`)}
                            </button>
                        ))}
                        <button type="button" data-testid="defense-kind-defensive" onClick={onDefensiveMove}
                                title={t('puzzles.defense.kindHints.defensive')}
                                className={buttonClasses('secondary', 'sm')}>
                            <ShieldCheck size={13}/> {t('puzzles.defense.kinds.defensive')}
                        </button>
                    </div>
                    <p className="text-xs text-boxwood/70">{t(`puzzles.defense.kindHints.${kind}`)}</p>
                </section>
            )}
            right={(
                <div className="flex flex-col gap-2 text-sm text-boxwood-light">
                <div className="text-sm font-bold text-amber-300" role="status" data-testid="defense-status">
                    {phase === 'threat' && t('puzzles.defense.findThreat')}
                    {phase === 'move' && drill?.kind === 'threat' && t('puzzles.defense.defendNow')}
                    {phase === 'move' && drill?.kind === 'blunder' && t('puzzles.defense.chooseMove')}
                    {phase === 'done' && answer && (
                        <span className={answer.correct ? 'text-emerald-400' : 'text-rose-400'} data-testid="defense-outcome">
                            {t(answer.correct ? 'puzzles.defense.right'
                                : drill?.kind === 'threat' ? 'puzzles.defense.wrongDefense' : 'puzzles.defense.wrong')}
                        </span>
                    )}
                </div>
                    <ExplorerControls explorer={explorer}/>
                    {drill?.kind === 'blunder' && (phase === 'move' || phase === 'waiting' || phase === 'done') && (
                        <div className="flex flex-col gap-1.5" data-testid="defense-choices">
                            {drill.choices.map((uci) => {
                                const isGood = answer?.good.includes(uci);
                                const chosen = played && uci.startsWith(`${played.from}${played.to}`);
                                return (
                                    <button key={uci} type="button" data-testid={`defense-choice-${uci}`}
                                            disabled={phase !== 'move'} onClick={() => void play(uci)}
                                            className={`py-2 rounded border font-bold text-base cursor-pointer disabled:cursor-default ${
                                                answer
                                                    ? isGood ? 'bg-emerald-900/70 border-emerald-400' : chosen ? 'bg-rose-900/70 border-rose-400' : 'bg-black/30 border-amber-900/40 opacity-70'
                                                    : 'bg-black/40 border-amber-900/50 hover:border-amber-400'}`}>
                                        <AnswerMark verdict={answer ? (isGood ? 'right' : chosen ? 'wrong' : null) : null}/>
                                        {sanMoves(drill.fen, [uci])[0]}
                                    </button>
                                );
                            })}
                        </div>
                    )}

                    {threat && (
                        <p className={threat.correct ? 'text-emerald-300' : 'text-rose-300'} data-testid="defense-threat-result">
                            {t(threat.correct ? 'puzzles.defense.threatRight' : 'puzzles.defense.threatWrong', {move: threatSan})}
                        </p>
                    )}
                    {answer && !answer.correct && goodSan && (
                        <p className="text-emerald-200" data-testid="defense-good">{t('puzzles.defense.goodMoves', {moves: goodSan})}</p>
                    )}
                    {answer && drill && Object.entries(answer.refutations).map(([move, reply]) => {
                        const [moveSan, replySan] = sanMoves(drill.fen, [move, reply]);
                        return (
                            <p key={move} className="text-xs text-boxwood/80" data-testid={`defense-refutation-${move}`}>
                                {t('puzzles.defense.refutation', {move: moveSan, reply: replySan})}
                            </p>
                        );
                    })}
                    {phase === 'done' && drill && (
                        <SolutionReplay key={drill.id} startFen={drill.fen} lines={replayLines} onShow={setReplay}
                                        onAnalyze={onAnalyze}/>
                    )}
                    {(threat || answer) && motifs.length > 0 && (
                        <div className="flex flex-wrap items-center gap-1" data-testid="defense-motifs">
                            <span className="text-xs">{t('puzzles.defense.motifs')}</span>
                            {motifs.map((code) => (
                                <span key={code} title={themeText(code, 'short', t)}
                                      className="px-1.5 py-0.5 rounded bg-black/40 border border-amber-900/50 text-xs">
                                    {themeText(code, 'name', t)}
                                </span>
                            ))}
                        </div>
                    )}
                    {training && (
                        <p className="text-amber-200" data-testid="defense-progress">
                            {training.mastered && training.advanced
                                ? t('puzzles.training.justMastered')
                                : training.advanced
                                    ? t('puzzles.training.advanced', {stage: training.stage})
                                    : t('puzzles.training.progress', {
                                        stage: training.stage,
                                        clean: training.recent.split('').filter((c) => c === '1').length,
                                        window: training.window, pass: training.pass,
                                    })}
                        </p>
                    )}

                    <div className="flex flex-wrap gap-2">
                        <button type="button" onClick={() => void load(kind)} data-testid="defense-next"
                                disabled={phase === 'loading' || phase === 'waiting'}
                                className={buttonClasses('primary', 'md', 'flex gap-1')}>
                            <ArrowRight size={15}/> {t(drill ? 'puzzles.defense.next' : 'puzzles.defense.start')}
                        </button>
                    </div>
                    {drill && (
                        <p className="text-xs text-boxwood/70" data-testid="defense-info">
                            {themeText(drill.theme, 'name', t)} · {t('puzzles.training.stageBadge', {stage: drill.stage})}
                            {' · '}{t('puzzles.puzzleRating', {rating: drill.rating})}
                        </p>
                    )}
                    {error && <p className="text-rose-300" role="alert">{renderUiMessage(error, t)}</p>}
                </div>
            )}
        />
    );
}

/** Position with the opponent to move: to write down their threat in notation. */
function nullMoveFen(fen: string): string {
    const parts = fen.split(' ');
    parts[1] = parts[1] === 'w' ? 'b' : 'w';
    parts[3] = '-';
    return parts.join(' ');
}
